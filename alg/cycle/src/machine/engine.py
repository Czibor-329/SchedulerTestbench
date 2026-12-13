"""Cycle 规划状态、原子动作运行与排程结果。"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Sequence

from src.machine.cleaning import MachineCleaning, restore_process_counters
from src.machine.dispatch import build_reentrant_route_flows
from src.machine.loadlock import MachineLoadLock
from src.machine.routing import MachineRouting
from src.machine.state import (
    DoorState,
    LoadLockState,
    MachineState,
    SlotPhase,
    is_doorless_station,
    normalize_environment,
)
from src.machine.transport import MachineTransport
from src.model import Durations, Problem, SolveResult
from src.protocol import (
    COMPLETE_MOVE,
    FIRST_SLOT_ID,
    MAX_ALGORITHM_PRESSURE_TRANSITION_WAFERS,
    MAXIMUM_DECISIONS,
    PICK_MOVE,
    PLACE_MOVE,
    PRE_PREPARE_MOVE,
    PREPARE_MOVE,
    SWAP_MOVE,
    MachineDeadlockError,
    RobotAction,
    _copy_move,
)
from src.twins.moves import expand_dual_moves


def _timeline_order(move):
    return float(move.get("StartTime") or 0), int(move.get("MoveID") or 0)


class Machine(MachineTransport, MachineRouting, MachineLoadLock, MachineCleaning):
    """Cycle 规划状态、原子动作运行与排程结果。"""

    def _index_wafers(self):
        self._wafer_by_material = {w.mat_id: w for w in self.task.wafers}
        self._wafer_by_id = {int(w.wid): w for w in self.task.wafers}
        self._ordered_wafers = tuple(sorted(self._wafer_by_material.items(), key=lambda item: int(item[1].wid)))

    @property
    def current_time(self) -> float:
        """从公司状态字段读取本轮绝对起点。"""
        return self.state.CurrentTime

    def __init__(
        self,
        task: Problem,
        init_data: "Optional[Mapping[str, Any] | MachineState]" = None,
        *,
        current_time: float = 0.0,
        initial_move_id: int = 0,
        allow_loadlock_exchange: bool = True,
        loadlock_batch_size: int = 1,
    ) -> None:
        """克隆输入现场并建立任务、资源时间线及策略前动作预算，隔离调用方状态。"""
        self.task = task
        self.state = MachineState.from_sources(task, init_data)
        self.state.CurrentTime = float(current_time)
        self._initial_environments = {
            name: station.environment for name, station in self.state.stations.items()
            if isinstance(station, LoadLockState)
        }
        self._durations = Durations(task)
        self._index_wafers()
        self._reentrant_route_flows = build_reentrant_route_flows(task)
        self.revision = 0
        self._moves: list[dict] = []
        self._pressure_history_latest = {}
        self._pressure_history_visits = {}
        self._next_move_id = int(initial_move_id) + 1
        self._current_actions: Dict[str, RobotAction] = {}
        # 单腔 WAC 属于各 PJob，已加工但未出片的次数在恢复时扣除。
        self._process_visits = restore_process_counters(task, self.state)
        self._pre_cleaned: set[tuple[str, str]] = set()
        self._post_cleaned: set[tuple[str, str]] = set()
        self._allow_loadlock_exchange = bool(allow_loadlock_exchange)
        self._loadlock_batch_size = max(1, int(loadlock_batch_size))
        if self._loadlock_batch_size > MAX_ALGORITHM_PRESSURE_TRANSITION_WAFERS:
            raise ValueError("LoadLock 压力批量不能超过当前策略切压片数上限")
        self._refresh_job_constraints()
        self._apply_runtime_availability()
        self._restore_clean_history()
        self._schedule_pending_services()


    def _pending_clean_status(self, station):
        """返回离腔后待执行的清洁及当前清洁结束时刻，仅供失败诊断。"""
        pending = [
            stage.clean_time for slot in station.slots.values() if slot.material is not None
            and (stage := self._periodic_clean_due_stage(slot.material, station.name)) is not None
        ]
        return bool(pending), float(max(pending, default=0.0)), station.cleaning_until

    def run(self, selector) -> list[dict]:
        """按 Cycle 队头选择原子动作，直到所有物料到达终点。"""
        for _ in range(MAXIMUM_DECISIONS):
            if self._is_done():
                self._close_orphan_doors()
                return self.export_movelist()
            actions = self.get_actions()
            if not actions:
                raise self._deadlock_error()
            action = self.apply_action(selector.choose(self, actions))
            selector.on_action_applied(action)
        raise RuntimeError(f"Machine 超过最大决策次数 {MAXIMUM_DECISIONS}")

    def export_movelist(self) -> list[dict]:
        """返回按统一时间轴排序、MoveID 稳定且无冗余空切压的 MoveList。"""
        ordered = sorted(self._moves, key=_timeline_order)
        moves = [_copy_move(move) for move in ordered]
        return self._remove_redundant_preprepare_moves(moves)

    def _remove_redundant_preprepare_moves(self, moves: Sequence[dict]) -> list[dict]:
        """删除时间线上不改变压力态的空 PrePrepare，并清理其依赖引用。

        同一 LoadLock 的候选可按非时间顺序提交。若保留目标压力态已经成立的
        空 Pump/Vent，下一次增量回放会把它当成一次反向切换，导致环境链失真。
        带物料的服务动作始终保留。
        """
        environments = self._initial_environments.copy()
        removed_ids: set[int] = set()
        retained: list[dict] = []
        for move in moves:
            if int(move.get("MoveType", -1)) != PRE_PREPARE_MOVE:
                retained.append(move)
                continue
            station_name = str(move.get("Station") or move.get("ModuleName") or "")
            if station_name not in environments:
                retained.append(move)
                continue
            target = normalize_environment(
                self.state.stations[station_name].environment_aliases,
                move.get("CurState") or environments[station_name],
            )
            if not (move.get("MatIDList") or ()) and environments.get(station_name) == target:
                removed_ids.add(int(move.get("MoveID") or 0))
                continue
            environments[station_name] = target
            retained.append(move)
        if not removed_ids:
            return retained
        for move in retained:
            predecessors = move.get("PreMoveID")
            if isinstance(predecessors, (list, tuple)):
                move["PreMoveID"] = [
                    predecessor
                    for predecessor in predecessors
                    if int(predecessor) not in removed_ids
                ]
        return retained


    def _is_done(self) -> bool:
        """判断所有已知任务物料是否位于 Route 终点。"""
        progress = self._action_budget.progress(self)
        return all(progress[mid] >= end and self.state.located(mid) is not None
                   for mid, end in self._action_budget.end_progress.items())

    def _close_orphan_doors(self) -> None:
        """在终态为没有后继意图的开门站补关门动作。"""
        for station in self.state.stations.values():
            if is_doorless_station(station.name) or station.door is DoorState.CLOSED:
                continue
            duration = max((self._durations.door(robot.name, station.name, "pick_complete_time") for robot in self.state.robots.values()
                            if not robot.scope or station.name in robot.scope), default=0.0)
            self._close_station(station, duration, [FIRST_SLOT_ID])

    def _close_station(self, station, duration, slots, *, start=None, **fields):
        if start is None:
            start = max(self.current_time, station.door_busy_until, station.transfer_busy_until)
        end = start + duration
        self._moves.append({"MoveType": COMPLETE_MOVE, "MoveID": self._next_move_id,
                            "StartTime": start, "EndTime": end, "ModuleName": station.name,
                            "Station": station.name, "SlotList": slots, "MatIDList": [], **fields})
        self._next_move_id += 1
        station.door = DoorState.CLOSED
        station.door_busy_until = end
        return end

    def _deadlock_diagnostic(self) -> Dict[str, Any]:
        """提取可长期扩展且不会淹没 Feedback 的死锁现场摘要。"""
        pending_materials: list[Dict[str, Any]] = []
        for material_id, wafer in self._wafer_by_material.items():
            material = self.state.located(material_id)
            if material is None:
                pending_materials.append({"MaterialID": material_id, "Location": "missing"})
                continue
            stage_index = self._stage_index(wafer, material)
            if stage_index >= len(wafer.stages) - 1:
                continue
            next_stage = wafer.stages[stage_index + 1]
            pending_materials.append({
                "MaterialID": material_id,
                "PJobName": str(wafer.pjob_name),
                "IsDummy": str(material_id) in self.task.dummy_return_info,
                "LocationType": "robot" if material.CurrentModuleName in self.state.robots else "station",
                "Location": material.CurrentModuleName,
                "SlotID": int(material.SlotID),
                "StageIndex": int(stage_index),
                "NextStageType": str(next_stage.stage_type),
                "NextStations": list(dict.fromkeys(
                    next_stage.stations
                )),
                "NextSlotID": int(next_stage.slot) + FIRST_SLOT_ID,
                "Robot": str(wafer.transports[stage_index]),
                "RemainingProcessStations": list(dict.fromkeys(
                    pm for stage in wafer.stages[stage_index + 1:] if stage.stage_type == "process"
                    for pm in stage.stations if pm)),
            })

        held_robots = []
        for robot in self.state.robots.values():
            held = {str(i): m.material_id for i, m in robot.hands.items() if m is not None}
            if held:
                held_robots.append(dict(Robot=robot.name, Position=robot.position, Capacity=len(robot.hands), Hands=held))

        load_locks = []
        occupied_stations = []
        pending_clean_stations = []
        for station in self.state.stations.values():
            occupied = {str(i): slot.material.material_id for i, slot in station.slots.items() if slot.material is not None}
            if occupied:
                summary = dict(Station=station.name, Capacity=len(station.slots), Occupied=occupied,
                               Full=len(occupied) >= len(station.slots))
                occupied_stations.append(dict(summary, Type=station.station_type))
                if isinstance(station, LoadLockState):
                    load_locks.append(dict(summary, Environment=station.environment))
            pending, seconds, until = self._pending_clean_status(station)
            if pending:
                pending_clean_stations.append({
                    "Station": station.name, "PendingEmptyClean": pending,
                    "PendingCleanSeconds": seconds, "CleaningUntil": until,
                })
        return {
            "PlanningStartTime": float(self.current_time),
            "ActionCount": self.revision,
            "PendingMaterialCount": len(pending_materials),
            "PendingMaterials": pending_materials[:50],
            "PendingMaterialsTruncated": len(pending_materials) > 50,
            "HeldRobots": held_robots,
            "OccupiedStations": occupied_stations,
            "LoadLocks": load_locks,
            "PendingCleanStations": pending_clean_stations,
        }

    def _deadlock_error(self) -> MachineDeadlockError:
        """冻结部分 Move 前缀并报告通用终止状态，不在算法层分类死锁。"""
        diagnostic = self._deadlock_diagnostic()
        partial_moves = expand_dual_moves(self.export_movelist(), self.task.dual_view)
        diagnostic["DeadlockHorizon"] = max(
            (
                float(move.get("EndTime") or self.current_time)
                for move in partial_moves
            ),
            default=float(self.current_time),
        )
        pending = [
            f"{row['MaterialID']}:{row['Location']}" + (
                f"#{row['SlotID']}@step{row['StageIndex']}" if "SlotID" in row else "")
            for row in diagnostic["PendingMaterials"][:12]
        ]
        return MachineDeadlockError(
            f"Machine 无可执行搬运意图：{pending}",
            partial_moves=partial_moves,
            diagnostic=diagnostic,
        )

    def _apply_runtime_availability(self) -> None:
        """把实时重算的相对释放下界写入 Machine 绝对资源日历。"""
        availability = self.task.runtime_availability
        if availability is None:
            return
        def reserve(resource, after, *fields):
            if resource is not None:
                end = self.current_time + max(float(after), 0.0)
                for field in fields:
                    setattr(resource, field, max(getattr(resource, field), end))

        for name, after in availability.station_ready.items():
            reserve(self.state.stations.get(name), after, "door_busy_until", "transfer_busy_until", "environment_busy_until")
        for (name, slot), after in availability.slot_ready.items():
            station = self.state.stations.get(name)
            if station is not None:
                reserve(station.slots.get(int(slot)), after, "busy_until")
        for name, after in availability.robot_ready.items():
            reserve(self.state.resolve_robot(name), after, "busy_until")
        for name, position in availability.robot_positions.items():
            robot = self.state.resolve_robot(name)
            if robot is not None and position:
                robot.position = str(position)
        for mid, after in availability.material_ready.items():
            material = self.state.Materials.get(mid)
            if material and material.CurrentModuleName in self.state.stations:
                reserve(self.state.stations[material.CurrentModuleName].slots[material.SlotID], after, "busy_until")

    def _apply_projected_action(
        self,
        action: RobotAction,
        committed_moves: Sequence[Mapping[str, Any]],
    ) -> None:
        """把已提交搬运及其自动服务投影到完成态和资源日历。"""
        material_id = action.material_ids[0]
        material = self.state.Materials[material_id]
        robot = self.state.robots[material.CurrentModuleName]
        self.state.place(robot.name, material.SlotID, None)
        destination = self.state.stations[action.destination_station]
        target_slot = destination.slots[action.destination_slot]
        outgoing = None
        if action.transfer_kind in {"swap", "clean_swap"}:
            outgoing = target_slot.material
        elif action.transfer_kind == "ll_exchange":
            outgoing = self.state.Materials[action.material_ids[1]]
            slot = destination.slots[outgoing.SlotID]
            self.state.place(destination.name, outgoing.SlotID, None)
            slot.phase = SlotPhase.EMPTY
            slot.busy_until = max(slot.busy_until, action.finish_time)
            slot.busy_action = ""
        # 物料已从源槽解除绑定，迁移同一权威记录即可；Route 等输入元数据
        # 在 Machine 初始化时已隔离，不应每次 Place 再深复制整条路线两遍。
        material.StageIndex = action.stage_index + 1
        material.StepID = self._wafer_by_material[material_id].stages[action.stage_index + 1].step_id
        self.state.place(destination.name, action.destination_slot, material)
        # 交换可以只完成搬运；没有带片压力服务时仍须等待后续 Pump/Vent。
        parked = action.transfer_kind == "ll_park" or (isinstance(destination, LoadLockState)
                  and not any(m.get("MoveType") == PRE_PREPARE_MOVE and material_id in (m.get("MatIDList") or ())
                              for m in committed_moves))
        target_slot.phase = SlotPhase.UNPROCESSED if parked else SlotPhase.COMPLETED
        target_slot.sync_process(destination)
        ends = (float(m.get("EndTime") or action.finish_time) for m in committed_moves
                if str(m.get("Station") or "") == action.destination_station)
        target_slot.busy_until = max(target_slot.busy_until, max(ends, default=action.finish_time))
        target_slot.busy_action = ""
        if outgoing is not None:
            self.state.place(robot.name, action.robot_slots[-1], outgoing)
        robot.position = action.destination_station
        self._update_robot_calendar(robot, action, committed_moves)
        for station_name in {m["Station"] for m in committed_moves if m.get("Station")}:
            station = self.state.stations.get(station_name)
            if station is not None:
                self._update_station_calendar(station, committed_moves)

    @staticmethod
    def _update_robot_calendar(robot, action, moves):
        ends = (float(m["EndTime"] or action.finish_time) for m in moves if m.get("Robot") == action.robot)
        robot.busy_until = max(robot.busy_until, max(ends, default=action.finish_time))

    def _update_station_calendar(self, station, moves):
        """按实际提交的门、搬运和压力动作更新资源；同刻按 MoveID 决定门状态。"""
        related = [m for m in moves if m.get("Station") == station.name]
        doors = [m for m in related if m["MoveType"] in (PREPARE_MOVE, COMPLETE_MOVE)]
        if doors:
            last = max(doors, key=lambda m: (m["EndTime"], m["MoveID"]))
            station.door = DoorState.OPEN if last["MoveType"] == PREPARE_MOVE else DoorState.CLOSED
            station.door_busy_until = max(station.door_busy_until, last["EndTime"])
        for move in moves:
            if move["MoveType"] in (PICK_MOVE, PLACE_MOVE, SWAP_MOVE) and (
                    station.name in move.get("SrcStationList", ()) or
                    station.name in move.get("DestStationList", ())):
                station.transfer_busy_until = max(station.transfer_busy_until, move["EndTime"])
        if isinstance(station, LoadLockState):
            self._refresh_projected_loadlock_environment(station)

    def _apply_projected_pick(
        self,
        action: RobotAction,
        committed_moves: Sequence[Mapping[str, Any]],
    ) -> None:
        """把独立 Pick 投影为“源槽为空、晶圆停在 Robot 手上”的状态。"""
        if action.source_station is None or action.source_slot is None:
            raise ValueError("原子 Pick 缺少源站或源槽位")
        source = self.state.stations[action.source_station]
        source_slot = source.slots[action.source_slot]
        material = source_slot.material
        if material is None or material.material_id != action.material_ids[0]:
            raise ValueError("原子 Pick 提交时源槽位物料已经变化")
        robot = self.state.resolve_robot(action.robot)
        if robot is None:
            raise ValueError(f"原子 Pick 的 Robot {action.robot} 不存在")
        robot_slot = int(action.robot_slots[0])
        if robot.hands.get(robot_slot) is not None:
            raise ValueError("原子 Pick 的目标 Robot 手槽已被占用")

        self.state.place(source.name, action.source_slot, None)
        source_slot.phase = SlotPhase.EMPTY
        self.state.place(robot.name, robot_slot, material)
        material.StageIndex = action.stage_index
        wafer = self._wafer_by_material.get(material.material_id)
        if wafer is not None:
            material.StepID = wafer.transport_step(action.stage_index)
        robot.position = action.source_station
        self._update_robot_calendar(robot, action, committed_moves)
        self._update_station_calendar(source, committed_moves)
        source_slot.busy_until = max(source_slot.busy_until, source.transfer_busy_until)
        source_slot.busy_action = ""


def _schedule_rows(
    problem: Problem,
    moves: Sequence[Mapping[str, Any]],
    current_time: float,
) -> Dict[int, list[tuple[str, str, float, float]]]:
    """从 Machine MoveList 合成兼容 ``SolveResult.schedule`` 的工序行。"""
    rows = {}
    for wafer in problem.wafers:
        rows[int(wafer.wid)] = [[stage.stage_type, stage.chamber, 0.0, 0.0] for stage in wafer.stages]
        if wafer.stages:
            rows[int(wafer.wid)][0][2:] = [float(current_time), float(current_time)]
    wafer_by_material = {w.mat_id: w for w in problem.wafers}
    current_step = dict.fromkeys(wafer_by_material, 0)
    for move in sorted(moves, key=_timeline_order):
        ids = move.get("MatIDList")
        if not ids or (wafer := wafer_by_material.get(ids[0])) is None:
            continue
        material_id = ids[0]
        if move.get("MoveType") == 0:
            step = current_step[material_id]
            rows[int(wafer.wid)][step][3] = float(move.get("StartTime") or 0.0)
        elif move.get("MoveType") == 1:
            raw_step = move.get("StepID")
            step = (
                int(raw_step)
                if isinstance(raw_step, int)
                else min(current_step[material_id] + 1, len(wafer.stages) - 1)
            )
            destination = str((move.get("DestStationList") or [wafer.stages[step].chamber])[0])
            rows[int(wafer.wid)][step][1] = destination
            rows[int(wafer.wid)][step][2] = float(move.get("EndTime") or 0.0)
            current_step[material_id] = step
    return {wid: [(kind, pm, start, start if i == len(stages) - 1 else max(end, start))
                  for i, (kind, pm, start, end) in enumerate(stages)] for wid, stages in rows.items()}



def schedule_with_machine(
    problem: Problem,
    selector: Any,
    *,
    initial_state: "MachineState | Mapping[str, Any] | None" = None,
    current_time: float = 0.0,
    initial_move_id: int = 0,
    allow_loadlock_exchange: bool = True,
    loadlock_batch_size: int = 1,
    machine_class: type[Machine] = Machine,
) -> SolveResult:
    """运行 Cycle 选择器并从最终 MoveList 生成排程结果。"""
    from src.twins.snapshot import project_dual_machine_state

    initial_state = project_dual_machine_state(problem, initial_state)
    machine = machine_class(
        problem,
        initial_state,
        current_time=current_time,
        initial_move_id=initial_move_id,
        allow_loadlock_exchange=allow_loadlock_exchange,
        loadlock_batch_size=loadlock_batch_size,
    )
    return result_from_moves(problem, machine.run(selector), current_time, machine=machine)


def result_from_moves(problem, moves, current_time, *, machine=None) -> SolveResult:
    """所有求解路径从同一份 MoveList 生成工期和工序行。"""
    return SolveResult(
        status=0, makespan=max((move["EndTime"] for move in moves), default=current_time),
        schedule=_schedule_rows(problem, moves, current_time), machine_moves=moves, machine=machine,
    )
