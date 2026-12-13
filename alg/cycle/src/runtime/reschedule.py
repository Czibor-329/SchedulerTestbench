"""重算任务构造：裁剪在制路线、恢复目标承诺并合并新任务与可复用 Dummy。

本模块从 Problem 与 MachineState 构造独立的下一代任务/状态，不执行调度或通知。
Dummy 复用保持物理身份、库存槽及跨代 StepID；实时会话由 realtime 模块管理。
"""
from __future__ import annotations
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from typing import Any, List, Mapping, Optional, Sequence, Tuple
from src.model import Problem, Wafer
from src.machine.cleaning import seed_process_counters
from src.twins.snapshot import logical_station_slot, split_partially_collected_pairs
from src.machine.state import ATMOSPHERE, LoadLockState, MachineState, MaterialState, SlotPhase, SlotState


from src.protocol import FIRST_SLOT_ID, TIME_TOLERANCE


def _append_reused_dummy_route(existing: Wafer, incoming: Wafer) -> int:
    """把新 PJob 的 Dummy 清洁段追加到同一物理 wafer 的剩余路线。

    ``existing`` 已从现场位置裁掉完成前缀；它的末站与 ``incoming`` 的首站均为
    DummyPort，因此合并该站并续接 transport，避免生成连续重复站点。

    返回:
        追加段的 Step 偏移（``existing`` 保留路线的最大 StepID）。调用方必须
        用同一偏移平移该物理 Dummy 的 ``_StepIDMap`` 键，否则输出 Move 的
        复合 StepID 与还原映射对不上。
    """
    if not existing.stages or not incoming.stages:
        raise ValueError(f"Dummy MatID={existing.mat_id} 缺少可续接 Route")
    tail = existing.stages[-1]
    source = incoming.stages[0]
    if tail.chamber != source.chamber:
        raise ValueError(
            f"Dummy MatID={existing.mat_id} 路线无法续接："
            f"{tail.chamber} != {source.chamber}"
        )
    step_offset = max((stage.step_id for stage in existing.stages), default=0)
    tail.stage_type = "buffer"
    tail.out_robot = source.out_robot
    appended = incoming.stages[1:]
    for index, stage in enumerate(appended, len(existing.stages)):
        stage.j = index
        stage.step_id = step_offset + int(stage.step_id)
        # 在途 Dummy 的 Materials.SlotID 是当前 PM/锁/手槽，不是库存槽。
        # 新清洁段必须沿用旧路线的归库槽，不能把多片都重定位到当前槽号。
        if stage.chamber == tail.chamber:
            stage.slot = tail.slot
            stage.slot_options_by_chamber = {tail.chamber: (tail.slot + FIRST_SLOT_ID,)}
    existing.stages.extend(appended)
    existing.transports.extend(incoming.transports)
    existing.transport_step_ids.extend(step_offset + int(step) for step in incoming.transport_step_ids)
    return int(step_offset)


def build_recompute_problem(
    previous: Problem,
    incoming: Problem,
    state: MachineState,
    *,
    committed_destinations: Optional[Mapping[Any, str]] = None,
) -> Tuple[Problem, MachineState]:
    """从任意投影状态裁剪旧晶圆前缀，并与新任务合成下一轮 Problem。

    ``committed_destinations`` 保存切点上已启动开门或转位动作所承诺的目标站。
    这些原子 Move 虽然尚未搬动物料，但目标选择已经进入设备执行，续排不能把
    Robot 手上的晶圆改派到另一候选腔。
    """
    next_state = state.clone()
    previous = split_partially_collected_pairs(previous, next_state)
    # Materials 是站点和机械手共享的位置索引。持片继承刚离开的工序，
    # 该逻辑位置只参与裁剪，不改变物料实际所在的机械手。
    residual = {}
    started_cjobs = set()
    source_locations = {mid: (m.CurrentModuleName, m.SlotID) for mid, m in next_state.Materials.items()
                        if m.CurrentModuleName in next_state.stations}
    for wafer in previous.wafers:
        material = next_state.Materials.get(wafer.mat_id)
        if material is None:
            raise ValueError(f"状态中找不到旧任务物料 MatID={wafer.mat_id}")
        stage_index = _stage_index_from_route_step(wafer, material.step_id)
        station_name, slot_id = material.CurrentModuleName, material.SlotID
        if station_name in next_state.stations:
            phase = next_state.stations[station_name].slots[slot_id].phase
        elif station_name in next_state.robots:
            stage = wafer.stages[stage_index or 0]
            station_name, slot_id, phase = stage.chamber, stage.slot + FIRST_SLOT_ID, SlotPhase.COMPLETED
            source_locations[wafer.mat_id] = station_name, slot_id
        else:
            raise ValueError(f"状态中找不到旧任务物料 MatID={wafer.mat_id}")
        station_name, slot_id = logical_station_slot(previous, station_name, slot_id)
        if stage_index is None or not wafer.stages[stage_index].accepts(station_name):
            matches = [(stage.slot == slot_id - FIRST_SLOT_ID, i) for i, stage in enumerate(wafer.stages)
                       if stage.accepts(station_name)]
            if not matches:
                raise ValueError(f"MatID={wafer.mat_id} 的当前站点 {station_name} 不在剩余路线中")
            stage_index = max(matches)[1]
        if stage_index > 0 or wafer.already_released:
            started_cjobs.add(wafer.cjob_id)
        if stage_index == len(wafer.stages) - 1 and wafer.stages[stage_index].stage_type == "sink":
            continue
        residual_wafer = _trim_wafer(wafer, stage_index, station_name, slot_id, phase)
        committed_destination = (committed_destinations or {}).get(wafer.mat_id)
        if committed_destination:
            committed_destination, _ = logical_station_slot(
                previous, str(committed_destination), FIRST_SLOT_ID,
            )
            _pin_next_stage_to_committed_destination(residual_wafer, committed_destination)
        residual[wafer.mat_id] = residual_wafer
        material.step_id = 0

    incoming_wafers = deepcopy(incoming.wafers)
    highest_ids = {w.cjob_id for w in incoming_wafers if w.cjob_job_type == 2}
    higher_ids = {w.cjob_id for w in incoming_wafers if w.cjob_job_type == 3}
    for wafer in residual.values():
        blockers = set(wafer.dispatch_after)
        if not wafer.already_released:
            blockers.update(highest_ids)
        if wafer.cjob_id not in started_cjobs:
            blockers.update(higher_ids)
        wafer.dispatch_after = tuple(sorted(blockers))
    for wafer in incoming_wafers:
        blockers = started_cjobs - {""} if wafer.cjob_job_type == 3 else set()
        wafer.dispatch_after = tuple(sorted(blockers.union(wafer.dispatch_after)))
    _assign_incoming_resources(incoming_wafers, next_state, previous.chambers, residual.values())
    reused = [w for w in incoming_wafers if w.mat_id in source_locations]
    duplicates = sorted({w.mat_id for w in reused if not w.is_dummy})
    reused_step_offsets = {}
    if duplicates:
        raise ValueError(f"新增任务 MatID 与在机物料重复：{duplicates[:8]}")
    for incoming_dummy in reused:
        existing_dummy = residual.get(incoming_dummy.mat_id)
        if existing_dummy is None:
            if not incoming_dummy.stages:
                raise ValueError(f"状态中找不到可复用 Dummy MatID={incoming_dummy.mat_id}")
            station_name, slot_id = source_locations[incoming_dummy.mat_id]
            source = incoming_dummy.stages[0]
            if str(source.chamber) != str(station_name):
                raise ValueError(
                    f"可复用 Dummy MatID={incoming_dummy.mat_id} 当前位于"
                    f" {station_name}，新路线来源为 {source.chamber}"
                )
            # 旧复合 Route 已在 DummyPort 完整结束时，物理片仍在库存槽，
            # 但不会出现在 residual。直接以新 Route 复活该片，不能把它当作
            # 重复新增物料，也不能要求上一趟清洁重新执行。
            source.slot = int(slot_id) - FIRST_SLOT_ID
            source.cands = [str(station_name)]
            incoming_dummy.already_released = False
            incoming_dummy.resume_stage_index = 0
            residual[incoming_dummy.mat_id] = incoming_dummy
            material = next_state.Materials[incoming_dummy.mat_id]
            material.pjob_name = incoming_dummy.pjob_name
            material.step_id = int(source.step_id)
            reused_step_offsets[int(incoming_dummy.mat_id)] = 0
            continue
        reused_step_offsets[int(incoming_dummy.mat_id)] = _append_reused_dummy_route(existing_dummy, incoming_dummy)
    incoming_wafers = [wafer for wafer in incoming_wafers if wafer.mat_id not in reused_step_offsets]
    _add_incoming_materials(next_state, incoming_wafers, incoming.dual_view)

    wafers = [*residual.values(), *incoming_wafers]
    for wid, wafer in enumerate(wafers):
        wafer.wid = wid
    dual_view = deepcopy(incoming.dual_view or previous.dual_view)
    if previous.dual_view and incoming.dual_view:
        for field in ("pair_members", "pair_aligners", "pair_aligner_steps", "physical_pjobs", "singleton_robot_slots"):
            dual_view[field] = {**(previous.dual_view.get(field) or {}), **(incoming.dual_view.get(field) or {})}
        materials_by_id = {
            str(material.get("ID")): deepcopy(material)
            for source_view in (previous.dual_view, incoming.dual_view)
            for material in source_view.get("physical_materials") or []
            if isinstance(material, Mapping) and material.get("ID") is not None
        }
        dual_view["physical_materials"] = list(materials_by_id.values())
    # 输出 DRI 只保留尚未完成的趟次：已完成趟次的 StepID 与下一轮 Move 不再
    # 相关，保留会让校验器误以为 Dummy 还要从第一趟重新推进。按 residual 的
    # 第一个 process stage 落在哪一趟决定裁剪点（复合 StepID 与 _StepIDMap
    # 键同属一个编号空间）。
    remaining_dummy_return_info = deepcopy(previous.dummy_return_info)
    for material_id, entries in remaining_dummy_return_info.items():
        residual_dummy = residual.get(int(material_id))
        if residual_dummy is None or not entries:
            continue
        process_step = next((s.step_id for s in residual_dummy.stages if s.stage_type == "process"), None)
        if process_step is None:
            continue
        for index, entry in enumerate(entries):
            keys = {int(key) for key in (entry.get("_StepIDMap") or {})}
            if keys and min(keys) <= process_step <= max(keys):
                remaining_dummy_return_info[material_id] = entries[index:]
                break
    problem = Problem(
        chambers=previous.chambers,
        robots=previous.robots,
        wafers=wafers,
        # 旧 PJob 在重算切点可能尚未执行其 PreClean；是否已经满足由
        # Machine 从已提交 Clean Move 恢复，不能因为它不属于本轮新增任务
        # 就丢弃原始 PrePJob 约束。
        pre_clean=list(previous.pre_clean) + list(incoming.pre_clean),
        post_clean=list(previous.post_clean) + list(incoming.post_clean),
        dummy_wac=list(previous.dummy_wac) + list(incoming.dummy_wac),
        dummy_clean=list(previous.dummy_clean) + list(incoming.dummy_clean),
        dummy_owner={**previous.dummy_owner, **incoming.dummy_owner},
        dummy_return_info=remaining_dummy_return_info,
        dual_view=dual_view,
        initial_process_visits=dict(incoming.initial_process_visits),
        initial_process_visit_owners=deepcopy(incoming.initial_process_visit_owners),
        initial_process_counter_baseline=(
            dict(previous.initial_process_counter_baseline)
            if previous.initial_process_counter_baseline is not None
            else seed_process_counters(previous)
        ),
    )
    for material_id, entries in deepcopy(incoming.dummy_return_info).items():
        step_offset = reused_step_offsets.get(int(material_id), 0)
        if step_offset:
            for entry in entries:
                entry["_StepIDMap"] = {str(int(key) + step_offset): value
                                       for key, value in (entry.get("_StepIDMap") or {}).items()}
        problem.dummy_return_info.setdefault(material_id, []).extend(entries)
    for wafer in problem.wafers:
        for stage in wafer.stages:
            next_state.ensure_station(stage.chamber, stage.slot + FIRST_SLOT_ID)
    # 合并后的 Problem 才包含补片物料及其双腔物理成员。同步刷新状态中的
    # 路线证据，保证本代省略的零时长产品工艺能在物理回放时完成。
    next_state.include_process_steps(problem)
    return problem, next_state


def _pin_next_stage_to_committed_destination(wafer: Wafer, destination: str) -> None:
    """把 Robot 持片的下一站固定到已经开始准备的目标模块。"""
    if len(wafer.stages) < 2:
        raise ValueError(f"MatID={wafer.mat_id} 已承诺目标 {destination}，但残余路线没有下一站")
    following = wafer.stages[1]
    candidates = set(following.stations)
    if destination not in candidates:
        raise ValueError(
            f"MatID={wafer.mat_id} 已承诺目标 {destination}，"
            f"但下一工序候选为 {sorted(candidates)}"
        )
    following.select_chamber(destination)
    following.cands = [destination]





def _stage_index_from_route_step(wafer: Wafer, step_id: Any) -> Optional[int]:
    """把现场标准 Route StepID 转换成压缩后的 station stage 下标。

    标准 Route 会交替包含 Station 与 Robot Step，而 ``Wafer.stages`` 只保留
    Station。Robot 持片时的 StepID 因此应通过 ``transport_step_ids`` 映射到
    对应 hop 的源 stage；站内物料则通过 ``Stage.step_id`` 映射。最后才兼容
    早期状态中直接保存内部 stage 下标的格式。

    参数:
        wafer: 需要恢复进度的晶圆路线。
        step_id: 现场 MaterialState 保存的 StepID。

    返回:
        对应的内部 stage 下标；无法识别时返回 ``None``。
    """
    if not isinstance(step_id, int):
        return None

    for index, stage in enumerate(wafer.stages):
        if getattr(stage, "step_id", None) == step_id:
            return index
    for index, transport_step_id in enumerate(getattr(wafer, "transport_step_ids", ())):
        if transport_step_id == step_id and index < len(wafer.stages):
            return index
    if 0 <= step_id < len(wafer.stages):
        return step_id
    return None


def _trim_wafer(
    wafer: Wafer,
    stage_index: int,
    station_name: str,
    slot_id: int,
    phase: SlotPhase,
) -> Wafer:
    """把旧晶圆已经完成的路线前缀裁掉，并以当前槽位作为新起点。"""
    stages = deepcopy(wafer.stages[stage_index:])
    first = stages[0]
    if not any(stage.dummy_owner for stage in stages):
        # 最后一趟 Dummy 已离开 PM 时，剩余路线可能只有锁与归库段。
        # 在当前起点保留最近的清洁归属，避免下轮把该物理片当成产品，
        # 参与产品 FIFO、归属分段并重复消费 PM 轮转相位。
        first.dummy_owner = next(
            (stage.dummy_owner for stage in reversed(wafer.stages[:stage_index + 1])
             if stage.dummy_owner),
            "",
        )
    first.select_chamber(station_name)
    first.slot = slot_id - FIRST_SLOT_ID
    first.in_robot = ""
    first.cands = [station_name]
    if phase is SlotPhase.COMPLETED:
        first.completed_process = first.completed_process or first.stage_type == "process"
        first.stage_type = "source"
        first.proc = 0.0
        first.residency = -1.0
        # 已完成的 LoadLock stage 不再重复抽/充气，但保留 entry/exit 方向元数据；
        # timing 的双槽压力顺序和 MoveList 的同门换片识别仍需要它。
        # 已加工 PM 的 AfterOutPM 尚未执行，必须保留周期清洁配置。
    elif phase is not SlotPhase.UNPROCESSED:
        raise ValueError(f"MatID={wafer.mat_id} 当前槽位状态 {phase} 不能续排")
    for index, stage in enumerate(stages):
        stage.j = index
    return replace(wafer, stages=stages, transports=wafer.transports[stage_index:],
                   transport_step_ids=wafer.transport_step_ids[stage_index:],
                   already_released=wafer.already_released or stage_index > 0,
                   resume_stage_index=wafer.resume_stage_index + stage_index)


def _add_incoming_materials(
    state: MachineState,
    wafers: Sequence[Wafer],
    dual_view: Optional[Mapping[str, Any]] = None,
) -> None:
    """把新增任务的首工序物料放入当前状态，供续排 MoveList 校验。

    双腔任务中一个 Wafer 代表一对晶圆（``pair_members``）；成对物料在
    LoadPort 按 MatList 顺序占用连续物理槽位，必须逐个放入，否则重算校验
    会在取次片时误报“槽位没有物料”。
    """
    pair_members = (dual_view or {}).get("pair_members") or {}
    for wafer in wafers:
        if not wafer.stages:
            continue
        first = wafer.stages[0]
        members = pair_members.get(str(wafer.mat_id)) or [wafer.mat_id]
        for offset, member_id in enumerate(members):
            slot_id = first.slot + FIRST_SLOT_ID + offset
            station = state.ensure_station(first.chamber, slot_id)
            slot = station.slots[slot_id]
            if slot.material is not None:
                raise ValueError(
                    f"新增 MatID={member_id} 的起始槽位 "
                    f"{first.chamber}#{slot_id} 已占用"
                )
            state.set_slot(station, slot_id, SlotState(SlotPhase.COMPLETED, MaterialState(member_id, wafer.pjob_name, 0)))


def _assign_incoming_resources(
    wafers: Sequence[Wafer],
    state: MachineState,
    chambers: Mapping[str, Any],
    residual_wafers: Sequence[Wafer] = (),
) -> None:
    """按残余工作量让新增任务延续并行腔负载，而不是从候选列表首项重新开始。

    解析单轮任务时的 round-robin 会从零开始；重算若直接沿用，上一轮最后使用 PM1 后，
    下一轮第一片仍会再次落到 PM1。这里只看切点瞬时占用同样不够：已经离开 PM、但
    后续仍要进入该 PM 的旧晶圆会被漏掉，使新增片出现 1/3/2 一类静态失衡。这里以
    残余路线的剩余加工工时为 PM 基线，并用实时占用和最后释放时刻处理 LoadLock
    与平局。LoadLock 的进/出 stage 对同一晶圆保持同腔，同时保留完整候选集。
    """
    loads = Counter()
    ready = {name: max([station.ready_at, *(slot.busy_until for slot in station.slots.values())])
             for name, station in state.stations.items()}
    for wafer in residual_wafers:
        for stage in wafer.stages:
            pool = frozenset(str(name) for name in stage.stations if name)
            if stage.stage_type == "process" and stage.chamber in pool:
                loads["process", pool, stage.chamber] += max(float(stage.proc), TIME_TOLERANCE)

    def choose(kind, candidates, workload):
        pool = frozenset(str(name) for name in candidates if name)
        if not pool:
            return ""

        def priority(name):
            load = loads[kind, pool, name]
            if kind == "loadlock":
                station = state.stations[name]
                load += station.occupied_count
                load += station.environment != ATMOSPHERE
            return load, ready.get(name, 0.0), name

        chosen = min(pool, key=priority)
        loads[kind, pool, chosen] += max(float(workload), TIME_TOLERANCE)
        return chosen

    for wafer in wafers:
        loadlock_stages = [stage for stage in wafer.stages if stage.stage_type == "loadlock"]
        if loadlock_stages:
            common = set.intersection(*(set(stage.stations) for stage in loadlock_stages))
            candidates = [name for name in common if isinstance(state.stations.get(name), LoadLockState)]
            workload = sum(max(float(stage.proc), TIME_TOLERANCE) for stage in loadlock_stages)
            chosen = choose("loadlock", candidates, workload)
            if chosen:
                for stage in loadlock_stages:
                    stage.select_chamber(chosen)
                    # 保留 Route 的完整候选集；后续 timing 仍可在合法候选中决策。
                    stage.cands = list(stage.cands or [chosen])
                    stage.slot = 0 if stage.ll_type == "entry" else 1
                    chamber = chambers.get(chosen)
                    if chamber is not None:
                        duration = chamber.pump_time if stage.ll_type == "entry" else chamber.vent_time
                        if duration is not None:
                            stage.proc = float(duration)

        for stage in wafer.stages:
            if stage.stage_type != "process":
                continue
            candidates = [name for name in (stage.stations) if name in chambers]
            chosen = choose("process", candidates, float(stage.proc))
            if chosen:
                stage.select_chamber(chosen)
                stage.cands = list(stage.cands or [chosen])
