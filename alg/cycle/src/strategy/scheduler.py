"""Cycle 路线识别、宏计划生成、Machine 推演和候选工期比较。"""
from __future__ import annotations
from time import perf_counter
from dataclasses import replace
from functools import partial
from typing import Any, Dict, Mapping
from src.model import Problem
from src.machine.dispatch import _material_order
from src import config
from src.machine.engine import Machine
from src.machine.engine import schedule_with_machine
from src.protocol import _freeze_move, PICK_MOVE, PLACE_MOVE, SWAP_MOVE, PREPARE_MOVE
from src.machine.state import MachineState, SlotPhase
from src.strategy.controller import CycleSelector, CycleTemplateInfeasibleError
from src.planning.dummy import build_cycle_owner_topologies, restore_owner_segments, split_reused_dummy_segments
from src.planning.dummy import DummyInventoryOverlapError, distinguish_dummy_visits, restore_dummy_identities, preload_segment_dummy
from src.planning.flow import (
    LOADLOCK_ACCESS_EXCHANGE, LOADLOCK_ACCESS_PICK, OPERATION_PICK, OPERATION_SWAP,
    build_cycle_plan, collect_cycle_occupancy, CyclePlan,
)
from src.planning.topology import (
    LOCK_MODE_SHARED, LOCK_MODE_DEDICATED, ROUTE_KIND_PARALLEL, CycleTopology, CycleUnsupported,
    analyze_cycle_topology, apply_cycle_chamber_assignments, restore_cycle_assignment_phase,
)


# 调度/缓存语义版本；43：移除审计与输出物理校验。
# 44：同一 PJob 的 Dummy 库存复用按真实归库边界分段。
ALGORITHM_SCHEMA_VERSION = 44

# 默认压力批量：单腔为一片，双腔为一个逻辑对片；分向锁可配置为两单元。
LOADLOCK_BATCH_SIZE = 1
DEDICATED_LOADLOCK_BATCH_SIZE = 2


class CycleMachine(Machine):
    """单片循环使用的 Machine：打开双臂线性空腔清洁交接续行。

    公用内核默认禁止在下游 PM 欠清洁时把下一片取到手上，以免单臂持片
    等待形成死锁。本策略的 VAC 有两个独立持片位，模板明确要求先完成
    LoadLock 交换，再按 ``Pick 旧片 → 空腔 Clean → Place 新片`` 交接。
    清洁义务仍由内核账本判定；``_allow_linear_clean_handoff`` 同时让 Job
    边界按当前 PM 的剩余访问交接，不必把 ``dual_macro_cycles`` 写回
    Problem。
    """

    def __init__(self, *args: Any, allow_dummy_owner_preload: bool = False,
                 single_pressure_visits=frozenset(), cascade=False, **kwargs: Any) -> None:
        """初始化循环内核；只有库存校验通过的连续计划允许跨 Job 预装 Dummy。"""
        self._single_pressure_visits = single_pressure_visits
        self._cascade = cascade
        super().__init__(*args, **kwargs)
        self._allow_dummy_owner_preload = allow_dummy_owner_preload
        self._allow_linear_clean_handoff = True
        # 单片压力模板使用原槽原子换片；不能把等价空槽的先放后取当成 Swap。
        self._single_wafer_loadlock = self._loadlock_batch_size == 1

        if cascade:
            # 内部桥始终只用一个 Route 授权槽；单片外锁也固定原槽，
            # 两片外锁则保留完整批次槽位，不能错误钳成单片锁。
            for wafer in self.task.wafers:
                for stage in wafer.stages:
                    if stage.stage_type == "loadlock" and (
                            self._loadlock_batch_size == 1 or stage.chamber in {"UBR", "DBR"}):
                        slot = int(stage.slot) + 1
                        stage.slot_options_by_chamber = {
                            chamber: (slot,) if slot in slots else slots
                            for chamber, slots in stage.slot_options_by_chamber.items()
                        }

    def _schedule_pending_batched_loadlock_services(self, station: Any) -> None:
        """重算半批等待补齐；模板明确授权的单片尾批及时执行压力服务。"""
        materials = [slot.material for slot in station.slots.values()
                     if slot.material is not None and slot.phase is SlotPhase.UNPROCESSED]
        if self._loadlock_batch_size > 1 and len(materials) < self._loadlock_batch_size:
            if len(materials) != 1:
                return
            material = materials[0]
            wafer = self._wafer_by_material[material.material_id]
            stage = wafer.stages[material.step_id]
            if (station.name, material.material_id, stage.step_id) not in self._single_pressure_visits:
                return
        super()._schedule_pending_batched_loadlock_services(station)

    def apply_action(self, action):
        """提交宏动作后及时切压已授权的分段单片尾批，释放后续归库屏障。"""
        committed = super().apply_action(action)
        if self._single_pressure_visits:
            for station in self.state.stations.values():
                if (station.name in {visit[0] for visit in self._single_pressure_visits}
                        and station.occupied_count == 1):
                    self._schedule_pending_batched_loadlock_services(station)
        return committed


    def _preview_transfer(self, **kwargs):
        """桥开门紧邻真实取放，使标准协议可从关联动作识别局部机器人侧。

        两台 VAC 的全局 RelatedRobotType 相同，提前开门后长时间等待 Robot
        会失去局部侧证据。只向后移动尚未提交的桥开门窗口，保留门时长、
        压力转换、取放时刻与全部资源占用上界。
        """
        action = super()._preview_transfer(**kwargs)
        if action is None or not self._cascade:
            return action
        # 预览本身不可变；只替换确实需要后移的桥开门 Move，复用其余物理证据。
        moves = action.move_preview
        replacements = {}
        for index, move in enumerate(moves):
            station = str(move.get("Station") or "")
            if move.get("MoveType") != PREPARE_MOVE or station not in {"UBR", "DBR"}:
                continue
            transfer = next((candidate for candidate in moves[index + 1:]
                             if candidate.get("MoveType") in {PICK_MOVE, PLACE_MOVE, SWAP_MOVE}
                             and station in [*(candidate.get("SrcStationList") or []),
                                             *(candidate.get("DestStationList") or []),
                                             *(candidate.get("StationList") or [])]), None)
            if transfer is not None and float(transfer["StartTime"]) > float(move["EndTime"]):
                duration = float(move["EndTime"]) - float(move["StartTime"])
                replacements[index] = _freeze_move({
                    **move,
                    "EndTime": float(transfer["StartTime"]),
                    "StartTime": float(transfer["StartTime"]) - duration,
                })
        return replace(action, move_preview=tuple(
            replacements.get(index, move) for index, move in enumerate(moves)
        )) if replacements else action


class CycleUnsupportedInputError(ValueError):
    """输入不满足单片循环模板前提。

    :param rejection: 结构化拒绝结果，含稳定错误码与中文原因。
    """

    def __init__(self, rejection: CycleUnsupported) -> None:
        super().__init__(f"[{rejection.reason}] {rejection.detail}")
        self.reason = rejection.reason
        self.detail = rejection.detail


def _loadlock_service_summary(plan: Any, topology: CycleTopology) -> list[Dict[str, Any]]:
    """汇总每次 VAC 的 LoadLock 访问及其释放的 ATM 服务请求。

    诊断按压力资源别名记录访问语义、被取走的生片与被放入的成品，用于核对
    启动空补与稳态回补没有混用。
    """
    reasons = {LOADLOCK_ACCESS_PICK: "empty-refill", LOADLOCK_ACCESS_EXCHANGE: "return-refill"}
    return [dict(feedRound=a.feed_round, loadLockAlias=topology.pressure_domain_alias(a.station),
                 loadLock=a.station, access=a.access, retrievedMaterial=a.retrieved,
                 deliveredMaterial=a.delivered, serviceReason=reasons.get(a.access, "drain-return"))
            for a in plan.loadlock_accesses]



def _plan_diagnostics(plan: Any, topology: CycleTopology) -> Dict[str, Any]:
    """生成宏计划层面的诊断字段。"""
    return {
        "algorithmSchemaVersion": ALGORITHM_SCHEMA_VERSION,
        "strategy": "cycle",
        "routeKind": topology.route_kind,
        "loadLockMode": topology.lock_mode,
        "assignmentPhase": topology.assignment_phase,
        "routeName": topology.route_name,
        "waferCount": plan.wafer_count,
        "atmosphereRobot": topology.atmosphere_robot,
        "vacuumRobot": topology.vacuum_robot,
        "downstreamRobot": topology.downstream_robot or None,
        "cascadeBridges": list(topology.cascade_bridges),
        "additionalRobotStepCounts": {robot: len(steps) for robot, steps in plan.additional_robot_steps.items()},
        "pressureDomainAliases": {
            topology.pressure_domain_alias(station): station
            for station in topology.pressure_domains
        },
        "processChamberAliases": dict(topology.chamber_aliases),
        "expectedStartupRounds": topology.startup_round_count,
        "plannedStartupRounds": plan.startup_rounds,
        "plannedSteadyRounds": plan.steady_rounds,
        "plannedDrainRounds": plan.drain_rounds,
        "plannedVacuumStepCount": len(plan.vacuum_steps),
        "plannedAtmosphereStepCount": len(plan.atmosphere_steps),
        "loadLockBatchSize": plan.loadlock_batch_size,
        "maximumWafersPerPressureDomain": plan.loadlock_batch_size,
        "loadLockServices": _loadlock_service_summary(plan, topology),
        "safetyFloor": "none",
        "heuristicFallback": False,
    }


def _continuous_parallel_dummy_plan(problem, topology, owner_topologies, initial_state):
    """尝试连接共享锁并行 PJob；库存或产品 FIFO 不允许时返回 None。

    保留各段既定的 PM 轮转和 Dummy 归属，只统一生成供片与回收队列。
    趟次键避免跨 PJob 复用覆盖符号占用；恢复身份时检查 ATM 原槽归库
    先于再次出库。纯并行产品只有一次 PM 访问，逐队列检查出腔顺序，
    防止部分 PM 的 Dummy 前缀跨过尚未出腔的较早产品。上述边界使用
    既有分段排空计划；其它规划错误直接上抛，不捕获运行时排程失败。
    """
    if (
        len(owner_topologies) < 2
        or topology.downstream_robot
        or topology.lock_mode != LOCK_MODE_SHARED
        or topology.route_kind != ROUTE_KIND_PARALLEL
    ):
        return None
    continuous = replace(
        topology,
        feed_order=tuple(wafer for owner in owner_topologies for wafer in owner.feed_order),
    )
    planning, identities = distinguish_dummy_visits(continuous)
    occupancy = collect_cycle_occupancy(problem, planning, initial_state)
    plan = build_cycle_plan(
        planning, problem=problem, initial_state=initial_state, occupancy=occupancy,
    )
    # 连续队列只改变交接效率，不能让下一批 Dummy 换出产品 23 时，
    # 同队列产品 22 仍留在另一 PM。比较口径与 Machine 原子预算一致。
    products = {wafer.mat_id: wafer for wafer in continuous.feed_order if not wafer.is_dummy}
    last_departure_by_queue = {}
    process_chambers = {chamber for node in topology.process_nodes for chamber in node.chambers}
    for step in plan.vacuum_steps:
        if step.operation not in (OPERATION_PICK, OPERATION_SWAP) or step.station not in process_chambers:
            continue
        product = products.get(step.outgoing)
        if product is None:
            continue
        queue = (product.cjob_id, product.pjob_name, product.route_name)
        order = _material_order(product)
        previous = last_departure_by_queue.get(queue)
        if previous is not None and order < previous:
            return None
        last_departure_by_queue[queue] = order
    try:
        return restore_dummy_identities(plan, continuous, identities)
    except DummyInventoryOverlapError:
        return None


def _is_compiled_dual_view(problem: Problem) -> bool:
    """判断输入是否为编译后的双腔逻辑对片视图。"""
    view = getattr(problem, "dual_view", None) or {}
    return bool(view.get("merged_ll") or view.get("physical_stations"))


def _schedule_original_cycle(
    problem: Problem,
    *,
    initial_state: MachineState | Mapping[str, Any] | None = None,
    current_time: float = 0.0,
    initial_move_id: int = 0,
    clean_overlap=None,
) -> Any:
    """按固定的单片 LoadLock 循环模板生成最终排程。

    流程为：识别路线与资源别名 → 按现场占用生成启动/稳态/收尾宏计划 →
    用只含 Pick、Place、Swap 的原子动作空间驱动 Machine 展开最终 MoveList。

    :param problem: 编译后的调度输入。
    :param initial_state: 可选的实时现场快照；允许非空机重算与合批补片。
    :param current_time: 排程起点的绝对时刻。
    :param initial_move_id: 已下发 MoveID 的上界，用于续编号。
    :return: ``SolveResult``，附带 ``cycle_diagnostics``。
    :raises CycleUnsupportedInputError: 输入不满足模板前提。
    :raises CycleTemplateInfeasibleError: 模板在物理约束下无法推进。
    """
    planning_start = perf_counter()
    has_dummy_material = any(wafer.is_dummy for wafer in problem.wafers)
    if clean_overlap is None:
        clean_overlap = config.read_options()["cleanHandoffLoadLockOverlap"]
    topology = analyze_cycle_topology(problem, initial_state=initial_state)
    if isinstance(topology, CycleUnsupported):
        raise CycleUnsupportedInputError(topology)
    if topology.downstream_robot:
        from src.planning.cascade import validate_cascade_snapshot
        rejection = validate_cascade_snapshot(problem, topology, initial_state)
        if rejection is not None:
            raise CycleUnsupportedInputError(rejection)
    batch_size = DEDICATED_LOADLOCK_BATCH_SIZE if topology.lock_mode == LOCK_MODE_DEDICATED else LOADLOCK_BATCH_SIZE
    if batch_size > 1:
        for station in topology.pressure_domains:
            if problem.chambers[station].capacity < batch_size:
                raise ValueError(f"两片循环要求 LoadLock {station} 至少两个授权槽位")
    occupancy = collect_cycle_occupancy(problem, topology, initial_state)
    if topology.route_kind == "reentrant":
        from src.planning.reentry import validate_reentry_occupancy

        rejection = validate_reentry_occupancy(occupancy, topology)
        if rejection is not None:
            raise CycleUnsupportedInputError(rejection)
    topology = restore_cycle_assignment_phase(
        topology, occupancy.occupied_chambers, use_planned_assignments=False,
    )
    if topology.route_kind == ROUTE_KIND_PARALLEL and not topology.downstream_robot:
        topology, owner_topologies = restore_owner_segments(problem, topology, occupancy.occupied_chambers)
    else:
        owner_topologies = build_cycle_owner_topologies(problem, topology)
    for owner_topology in owner_topologies:
        apply_cycle_chamber_assignments(
            problem,
            owner_topology,
            occupied_chambers=occupancy.occupied_chambers,
            assigned_locks=occupancy.entry_lock_by_material(),
        )
    if not topology.downstream_robot or topology.lock_mode == LOCK_MODE_DEDICATED:
        dummy_occupancy = collect_cycle_occupancy(problem, owner_topologies[0], initial_state)
        owner_topologies = tuple(segment for index, owner in enumerate(owner_topologies)
                                 for segment in split_reused_dummy_segments(
                                     owner, held_atmosphere=dummy_occupancy.held_atmosphere if index == 0 else None,
                                 ))
    continuous_plan = _continuous_parallel_dummy_plan(problem, topology, owner_topologies, initial_state)
    owner_plans = [continuous_plan] if continuous_plan is not None else []
    for owner_index, owner_topology in enumerate(() if owner_plans else owner_topologies):
        owner_state = initial_state if owner_index == 0 else None
        planning_topology, identities = distinguish_dummy_visits(owner_topology)
        owner_occupancy = collect_cycle_occupancy(problem, planning_topology, owner_state)
        if topology.route_kind == "reentrant":
            rejection = validate_reentry_occupancy(owner_occupancy, planning_topology)
            if rejection is not None:
                raise CycleUnsupportedInputError(rejection)
        owner_plan = build_cycle_plan(
            planning_topology,
            problem=problem,
            initial_state=owner_state,
            occupancy=owner_occupancy,
            loadlock_batch_size=batch_size, clean_overlap=clean_overlap,
        )
        owner_plans.append(restore_dummy_identities(owner_plan, owner_topology, identities))

    owner_plans, dummy_preload_count = preload_segment_dummy(owner_plans, topology)
    plan = CyclePlan.concatenate(topology, owner_plans)
    if topology.downstream_robot:
        from src.planning.cascade import expand_cascade_plan
        plan = expand_cascade_plan(problem, plan, initial_state)
    single_pressure_visits = frozenset()
    pressure_batch_visits = None
    if batch_size > 1:
        from src.planning.pressure import assign_batch_slots

        single_pressure_visits, pressure_batch_visits = assign_batch_slots(plan, occupancy, problem, initial_state)
    planning_seconds = perf_counter() - planning_start

    selector = CycleSelector(plan, pressure_batch_visits=pressure_batch_visits)
    rollout_start = perf_counter()
    machine_class = partial(CycleMachine, single_pressure_visits=single_pressure_visits,
                            cascade=bool(topology.downstream_robot),
                            allow_dummy_owner_preload=bool(continuous_plan or dummy_preload_count))
    result = schedule_with_machine(
        problem,
        selector,
        initial_state=initial_state,
        current_time=current_time,
        initial_move_id=initial_move_id,
        allow_loadlock_exchange=topology.lock_mode == LOCK_MODE_SHARED,
        loadlock_batch_size=batch_size,
        machine_class=machine_class,
    )
    rollout_seconds = perf_counter() - rollout_start

    # 模板执行完整性：所有机器人宏队列必须全部提交，否则说明内核在中途结束推演。
    unfinished = selector.unfinished_robots
    if unfinished:
        raise CycleTemplateInfeasibleError(
            "Machine 已结束推演但宏步骤未执行完："
            f"未完成机器人 {list(unfinished)}，游标 {dict(selector.cursors())}"
        )

    diagnostics = _plan_diagnostics(plan, topology)
    diagnostics.update({
        "planningRuntimeSeconds": planning_seconds,
        "rolloutRuntimeSeconds": rollout_seconds,
        **selector.diagnostics(),
        "cleanHandoffOverlapEnabled": clean_overlap,
        "moveCount": len(result.machine_moves or []),
        "dualChamberLogicalPair": _is_compiled_dual_view(problem),
        "recomputeFromSnapshot": occupancy.has_in_process_material,
        "dummyCycleEnabled": has_dummy_material,
        "cycleOwnerSegmentCount": len(owner_plans),
        "cycleDummyOwnerOverlapEnabled": continuous_plan is not None,
        "cycleDummyOwnerPreloadCount": dummy_preload_count,
    })
    result.cycle_diagnostics = diagnostics
    result.cycle_plan = plan
    return result


def start_schedule_by_cycle(
    problem: Problem,
    *,
    initial_state: MachineState | Mapping[str, Any] | None = None,
    current_time: float = 0.0,
    initial_move_id: int = 0,
) -> Any:
    """优先实例化匹配的依赖表，未命中时生成原模板并比较清洁候选。

    参数与 Machine 现场入口一致；单进单出固定两片并可比较两类真空序列，
    共享双向锁固定一片并可比较清洁卸补窗口。返回合法结果并记录候选工期。
    命中表时直接返回缓存计划，machine 为 None。
    """
    from src.strategy.cache import lookup_template, save_template
    from src.strategy import cleaning as cleaning_schedule

    started = perf_counter()
    options = config.read_options()
    enabled = options["moveTemplateTable"]
    key, cache_status = None, "disabled"
    if enabled:
        key, cached, cache_status = lookup_template(problem, initial_state, current_time, initial_move_id, options)
        if cached is not None:
            cached.runtime = perf_counter() - started
            return cached
    from src.strategy.sequences import dedicated_search_scope, choose_dedicated_schedule
    scope = dedicated_search_scope(problem) if options["dedicatedSequenceSearch"] else None
    start = dict(initial_state=initial_state, current_time=current_time, initial_move_id=initial_move_id)
    original = partial(_schedule_original_cycle, clean_overlap=options["cleanHandoffLoadLockOverlap"])
    if scope is not None:
        result = choose_dedicated_schedule(problem, scope, original, **start)
    else:
        baseline = original(problem, **start)
        result = cleaning_schedule.choose_cleaning_schedule(problem, baseline, enabled=options["cleaningServiceUnloadRefill"], **start)
    stored = save_template(key, problem, result, current_time, initial_move_id) if enabled else "disabled"
    result.cycle_diagnostics.update({"moveTemplateStatus": cache_status,
                                     "moveTemplateWriteStatus": stored,
                                     "moveTemplateKey": key})
    result.runtime = perf_counter() - started
    return result
