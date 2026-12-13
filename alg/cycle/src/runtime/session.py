"""实时重算：保留 Running 原子 Move，从任意物理状态直接续排。

未开始的旧 Move 在切点取消；Running Move 只投影自身完成效果。新的 Machine
从原请求时刻生成搬运意图，并按门、Robot、槽位和压力资源的实际释放时间自动
补充物理动作，不再把切点推到关门、空手的稳定状态。
残余路线、目标承诺与新任务合并由 reschedule 模块负责。
"""
from __future__ import annotations
from copy import deepcopy
from collections import Counter
from typing import Any, Dict, List, Mapping, Sequence, Tuple
from src.protocol import TIME_TOLERANCE, MachineDeadlockError, assign_move_dependencies
from src.twins.moves import expand_dual_moves
from src.model import RuntimeAvailability
from src.compiler.problem import compile_problem
from src.runtime.reschedule import build_recompute_problem
from src.twins.snapshot import project_dual_machine_state, retain_unreleased_pair_members
from src.runtime.replay import MoveStateReplay
from src.protocol import PREPARE_MOVE, PRE_TRANS_MOVE, PROCESS_MOVE, sort_key
from src.machine.state import LoadLockState, MachineState, SlotPhase


class RealtimeRescheduler:
    """维护一台设备的当前计划，并提供通知更新与新增任务重算接口。"""

    def __init__(self, tool_topo):
        self.tool_topo = tool_topo
        self.problem = None
        self._tracker = None
        self._past_move_ids: set[int] = set()
        self._seen_material_ids: set[Any] = set()
        self._next_move_id = 1

    def start_schedule(self, update_params: Mapping[str, Any]) -> None:
        """首次生成计划；后续回放通知、合入新增任务并续排。"""
        current_material_ids = {m["ID"] for m in update_params["Materials"]}
        if self._tracker is None:
            self.problem = compile_problem(self.tool_topo, update_params, partition_cascade_dummy=True)
            initial_state = MachineState.from_sources(self.problem, update_params)
            plan = self._schedule_segment(self.problem, initial_state, initial_state.CurrentTime)
            assign_move_dependencies(plan)
            self._next_move_id = max((int(move["MoveID"]) for move in plan), default=0) + 1
            self._tracker = MoveStateReplay(self.problem, plan, initial_state)
            self._seen_material_ids = set(current_material_ids)
            return

        self.apply_move_states(update_params.get("MoveStates") or [])
        released_material_ids = self._seen_material_ids - current_material_ids
        if released_material_ids:
            load_ports = {str(name) for name, station in self.tool_topo["Stations"].items()
                          if str(station.get("Type") or "").lower() == "loadport"}
            completed = self.release_completed_load_ports(load_ports)
            self.release_materials(released_material_ids - completed)
        new_material_ids = current_material_ids - self._seen_material_ids
        if not new_material_ids:
            raise ValueError("连续 update 必须包含至少一个首次出现的 Material")
        released_material_ids.update(self.release_reused_source_slots(update_params, new_material_ids))
        # 从全量快照提取新增任务，旧任务和现场状态由运行时保留。
        rebuilt_fields = {"Materials", "ProcessJobs", "ControlJobs", "MoveStates", "RemoveList"}
        incoming = {key: value for key, value in update_params.items() if key not in rebuilt_fields}
        # 保留 DummyPort 晶圆，供新增任务的清洁工步复用。
        dummy_ports = {str(name) for name, station in self.tool_topo["Stations"].items()
                       if str(station.get("Type") or "").lower() == "dummyport"}
        materials = update_params["Materials"]
        retained = new_material_ids | {
            m["ID"] for m in materials if str(m.get("SrcPortName") or "") in dummy_ports
        }
        incoming["Materials"] = [m for m in materials if m["ID"] in retained]

        # 筛选新增物料所属 PJob，同时统计每个作业的新增物料数。
        jobs = []
        counts = Counter()
        for raw in update_params.get("ProcessJobs") or []:
            selected = [mid for mid in raw.get("MatList") or [] if mid in new_material_ids]
            if selected:
                jobs.append({**raw, "MatList": selected})
                if raw.get("JobName"):
                    counts[str(raw["JobName"])] += len(selected)

        # 按筛选后的 PJob 构建 CJob，直接计算对应物料数。
        controls = []
        for raw in update_params.get("ControlJobs") or []:
            selected = [str(name) for name in raw.get("PJobNameList") or [] if str(name) in counts]
            if selected:
                controls.append({**raw, "PJobNameList": selected,
                                 "MaterialCount": sum(counts[name] for name in set(selected))})
        incoming.update(ProcessJobs=jobs, ControlJobs=controls, MoveStates=[], RemoveList=[])
        cutoff = float(update_params.get("CurrentTime") or 0)
        self._ensure_safe_cut(cutoff)

        # 已启动动作是不可取消的物理事实，但只承诺该原子 Move 本身。将它们
        # 投影到计划完成态，使门、Robot 持片和资源释放时间进入 Machine 初态；
        # 不执行任何尚未开始的关门、放片或压力转换后继。
        running_moves = [self._tracker._moves_by_id[mid] for mid in sorted(self._tracker.running_move_ids)]
        committed_destinations = _running_held_destination_commitments(self._tracker.state, running_moves)
        for move in running_moves:
            self._tracker.update_move_state({"MoveID": move["MoveID"], "MoveState": MoveStateReplay.DONE,
                                            "EndTime": float(move.get("EndTime") or cutoff)}, snapshot=False)
        # 企业全量 update 中已经消失的成品是权威卸载事实。运行 Move 投影
        # 可能把旧片重新落回 LoadPort，因此必须在投影之后再次清理。
        self.release_materials(released_material_ids)
        new_problem = compile_problem(self.tool_topo, incoming, partition_cascade_dummy=True)
        combined_problem, next_state = build_recompute_problem(
            self.problem,
            new_problem,
            self._tracker.state,
            committed_destinations=committed_destinations,
        )
        # 旧代取消的后续动作可能要求反向空抽/充；仅清除这条计划内标记。
        for station in next_state.stations.values():
            if isinstance(station, LoadLockState):
                station.last_environment_transition_was_empty = False
        # 资源日历必须与求解器使用同一逻辑投影。物理回放快照中的
        # LALB/LCLD 占位对象可能仍为默认 ATM，不能覆盖 LA/LB 的真实 VAC。

        logical = project_dual_machine_state(combined_problem, next_state)
        # 手槽、物料、压力和 Robot 释放时刻已经保存在现场。仅共享站点的
        # 最晚释放时间需要同时约束门、取放和压力服务。
        combined_problem.runtime_availability = RuntimeAvailability(station_ready={
            name: station.ready_at - cutoff for name, station in logical.stations.items()
            if station.ready_at - cutoff > TIME_TOLERANCE
        })

        completed = self._tracker.executed_moves
        combined_problem.initial_committed_process_moves = [
            *self.problem.initial_committed_process_moves,
            *(move for move in completed if move.get("MoveType") == PROCESS_MOVE),
        ]
        new_segment = self._schedule_segment(combined_problem, next_state, cutoff)
        new_segment = [dict(move, MoveID=i) for i, move in enumerate(sorted(new_segment, key=sort_key), self._next_move_id)]
        assign_move_dependencies(new_segment)
        tracker = MoveStateReplay(combined_problem, new_segment, next_state)
        self.problem, self._tracker = combined_problem, tracker
        self._past_move_ids.update(move["MoveID"] for move in completed)
        self._next_move_id += len(new_segment)
        self._tracker.state.CurrentTime = cutoff
        self._seen_material_ids.update(new_material_ids)

    @property
    def current_plan(self) -> List[dict]:
        """返回当前有效计划；调用方不应再执行此前被重算取消的 Move。"""
        return self._tracker.materialized_plan


    def standard_output(self) -> Dict[str, Any]:
        """导出企业标准结果，恢复 Dummy 单趟工步和物理物料身份。"""
        dual_view = getattr(self.problem, "dual_view", None) or {}
        pairs = dual_view.get("pair_members") or {}
        physical_jobs = dual_view.get("physical_pjobs") or {}
        jobs, material_process_modules = set(), {}
        for wafer in self.problem.wafers:
            chambers = dict.fromkeys(stage.chamber for stage in wafer.process_stages if stage.chamber)
            for member in pairs.get(str(wafer.mat_id), [wafer.mat_id]):
                if str(wafer.pjob_name):
                    jobs.add(physical_jobs.get(str(member), str(wafer.pjob_name)))
                material_process_modules[str(member)] = list(chambers)
        dummy_return_info = self.problem.dummy_return_info
        visits = {(str(mid), int(step)): (int(local), str(entry.get("PJobName") or ""))
                  for mid, entries in dummy_return_info.items() for entry in entries
                  for step, local in (entry.get("_StepIDMap") or {}).items()}
        standardized = []
        for raw in self.current_plan:
            move = dict(raw)
            for materials_key, steps_key in (("MatIDList", "StepIDList"), ("RecvMatList", "RecvMatStepIDList"),
                                             ("SendMatList", "SendMatStepIDList")):
                materials, steps = move.get(materials_key) or [], move.get(steps_key) or []
                if not materials or len(materials) != len(steps):
                    continue
                mapped = [visits.get((str(mid), int(step)), (int(step), "")) for mid, step in zip(materials, steps)]
                move[steps_key] = [step for step, _ in mapped]
                if materials_key == "MatIDList":
                    names = list(move.get("PJobName") or [])
                    names.extend([""] * (len(materials) - len(names)))
                    for i, (_, owner) in enumerate(mapped):
                        if owner:
                            names[i] = owner
                    move["PJobName"] = names
            standardized.append(move)
        output = {
            "MoveList": standardized,
            "Feedback": self.last_feedback,
            "JobList": [{"JobName": name} for name in sorted(jobs)],
            "DummyReturnInfo": {str(mid): [{k: v for k, v in entry.items() if not str(k).startswith("_")}
                                          for entry in entries] for mid, entries in dummy_return_info.items()},
            "MatIntoPM": material_process_modules,
        }
        if self.last_deadlock_diagnostic:
            output["DeadlockDiagnostic"] = self.last_deadlock_diagnostic
        return output

    def release_completed_load_ports(self, ports):
        """卸载已到达终点的产品，保留仍在源槽等待发片的物料。"""
        state = self._tracker.state
        released = set()
        for wafer in self.problem.wafers:
            material = state.Materials.get(wafer.mat_id)
            if material is None or material.CurrentModuleName not in ports or not wafer.stages:
                continue
            final = wafer.stages[-1]
            if (final.stage_type == "sink" and material.step_id == len(wafer.stages) - 1
                    and final.accepts(material.CurrentModuleName)):
                state.stations[material.CurrentModuleName].slots[material.SlotID].phase = SlotPhase.EMPTY
                state.place(material.CurrentModuleName, material.SlotID, None)
                released.add(wafer.mat_id)
        self.problem.wafers = [w for w in self.problem.wafers if w.mat_id not in released]
        return released

    def release_materials(self, material_ids: Sequence[Any]) -> None:
        """按企业全量快照卸载已从任务中移除的物料。

        标准接口的下一次 ``update`` 不再包含已经卸载的成品。该全量快照是
        外部设备事实来源，因此这里同步清理 Problem、站点槽位和机械手持片，
        使后续重算不会继续计算已结束批次的资源负载。

        参数:
            material_ids: 本轮全量 update 中已经消失的物料编号。

        返回:
            实际从当前调度会话中找到并清理的物料编号。
        """
        requested = set(material_ids)
        if not requested:
            return
        retain_unreleased_pair_members(self.problem, requested, self._tracker.state)
        state = self._tracker.state
        self.problem.wafers = [wafer for wafer in self.problem.wafers if wafer.mat_id not in requested]
        for mid in requested.intersection(state.Materials):
            material = state.Materials[mid]
            station = state.stations.get(material.CurrentModuleName)
            if station is not None:
                station.slots[material.SlotID].phase = SlotPhase.EMPTY
            elif material.CurrentModuleName not in state.robots:
                continue
            state.place(material.CurrentModuleName, material.SlotID, None)


    def release_reused_source_slots(self, payload, new_material_ids):
        """新片占用已分配的源槽时，从物理现场卸载此前的驻片。"""
        state = self._tracker.state
        released = set()
        for row in payload.get("Materials") or ():
            if not isinstance(row, Mapping) or row.get("ID") not in new_material_ids:
                continue
            name = str(row.get("CurrentModuleName") or "")
            if name and (slot := int(row.get("SlotID") or 0)) > 0 and name in state.stations:
                material = state.at(name, slot)
                if material is not None and material.material_id not in new_material_ids:
                    released.add(material.material_id)
        self.release_materials(released)
        return released


    def apply_move_states(
        self,
        notifications: Sequence[Mapping[str, Any]],
    ) -> None:
        """批量接收外部 Move 通知，只提交一次最终现场状态。

        企业重算 update 通常携带成百上千条通知；逐条调用
        ``update_move_state`` 会反复深拷贝整机状态。这里对跟踪器逐条回放、
        协议允许携带从首排开始的累计通知，已经
        进入历史或已在本段应用的同状态通知必须幂等跳过。
        """
        applicable: List[Mapping[str, Any]] = []
        for notification in notifications:
            if not isinstance(notification, Mapping):
                raise ValueError("MoveStates 中的每一项都必须是 object")
            move_id = notification.get("MoveID")
            if not isinstance(move_id, int):
                raise ValueError(f"未知 MoveID={move_id}")
            if move_id in self._past_move_ids:
                continue
            move_state = MoveStateReplay._notification_state(notification)
            if move_id in self._tracker._executed:
                continue
            if move_state == MoveStateReplay.RUNNING and move_id in self._tracker.running_move_ids:
                continue
            applicable.append(notification)

        for notification in applicable:
            self._tracker.update_move_state(notification, snapshot=False)

    def _ensure_safe_cut(self, timestamp: float) -> None:
        """确认切点前所有应启动 Move 已收到通知，允许非稳定物理状态。"""
        if timestamp + TIME_TOLERANCE < self._tracker.state.CurrentTime:
            raise ValueError("重算时间不能早于最后一条 Move 通知")
        known = self._tracker.running_move_ids.union(self._tracker._executed)
        missing = [int(m["MoveID"]) for m in self._tracker.moves
                   if float(m.get("StartTime") or 0) < timestamp - TIME_TOLERANCE and m.get("MoveID", -1) not in known]
        if missing:
            raise ValueError(f"重算点之前存在未上报 Move：{missing[:8]}")

    def _schedule_segment(self, problem, state, offset):
        # 死锁前缀同样会由设备执行，交给本代回放处理后续通知。
        from src.strategy.scheduler import start_schedule_by_cycle

        try:
            result = start_schedule_by_cycle(
                problem,
                initial_state=state,
                current_time=offset,
                initial_move_id=max(0, self._next_move_id - 1),
            )
            moves = expand_dual_moves(
                list(result.machine_moves or []),
                problem.dual_view,
                initial_positions={name: r.position for name, r in state.robots.items() if r.position},
            )
        except MachineDeadlockError as error:
            self.last_feedback = [error.feedback()]
            self.last_deadlock_diagnostic = deepcopy(error.diagnostic)
            return [dict(move) for move in error.partial_moves]
        self.last_feedback = []
        self.last_deadlock_diagnostic = {}
        return moves


def _running_held_destination_commitments(
    state: MachineState,
    running_moves: Sequence[Mapping[str, Any]],
) -> Dict[Any, str]:
    """提取运行中目标准备动作对 Robot 持片作出的站点承诺。

    Pick 的开门动作也会携带 ``MatIDList``，因此这里只接受当前确实位于 Robot
    手槽中的物料。目标站来自运行中的 PreTrans 或 Prepare；其它运行 Move 只保留
    自身物理效果，不额外冻结尚未开始的旧计划后继。
    """
    held_material_ids = {mid for mid, mat in state.Materials.items() if mat.CurrentModuleName in state.robots}
    commitments: Dict[Any, str] = {}
    for move in running_moves:
        move_type = move.get("MoveType")
        if move_type == PRE_TRANS_MOVE:
            destinations = move.get("DestStationList") or []
            destination = str(destinations[0]) if destinations else ""
        elif move_type == PREPARE_MOVE:
            destination = str(move.get("Station") or move.get("ModuleName") or "")
        else:
            continue
        if not destination:
            continue
        for material_id in move.get("MatIDList") or []:
            if material_id not in held_material_ids:
                continue
            previous = commitments.get(material_id)
            if previous is not None and previous != destination:
                raise ValueError(
                    f"运行中动作对 MatID={material_id} 给出冲突目标："
                    f"{previous} 与 {destination}"
                )
            commitments[material_id] = destination
    return commitments
