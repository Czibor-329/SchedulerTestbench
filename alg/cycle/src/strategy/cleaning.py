"""共享双锁并行 Cycle 的确定性空腔清洁卸片与补片服务计划。

保持输入 FIFO 和每片既定 PM，遇到 WAC 到期或真实 PJob 清洁交接先卸片，再按有限窗口卸出
后续成品，最后按原发片次序补空腔。真实锁替代研究中的无限交接站：
一次服务预约一把锁，VAC 在服务首尾空手；ATM 按锁的下一次服务供收。
Pre/Post 不参与周期计数，仍由 Machine 根据所属 PJob 的首尾访问触发。
"""
from __future__ import annotations
from copy import deepcopy
from dataclasses import replace
from time import perf_counter
from src.machine.engine import schedule_with_machine
from src.protocol import MachineDeadlockError
from src.machine.state import DoorState, is_doorless_station
from src.strategy.scheduler import CycleMachine
from src.strategy.controller import CycleSelector, CycleTemplateInfeasibleError
from dataclasses import dataclass
from collections import Counter
from itertools import groupby
from typing import Any
from src.model import Problem, Wafer
from src.machine.cleaning import restore_process_counters
from src.machine.state import MachineState
from src.planning.flow import (
    CyclePlan, _StepWriter, _supply, _collect, build_cycle_plan, collect_cycle_occupancy,
    PHASE_STARTUP, PHASE_STEADY, PHASE_DRAIN, PHASE_SUPPLY,
)
from src.planning.topology import LOCK_MODE_SHARED, ROUTE_KIND_PARALLEL


@dataclass(frozen=True)
class CleaningService:
    """一次空手起止服务：指定 PM，入片或出片至少存在一项。"""

    chamber: str
    incoming: Any = None
    outgoing: Any = None


class CleaningCandidateUnsupportedError(ValueError):
    """某个卸/补候选不满足已授权 Route 或固定轮转，不影响原模板适用性。"""


def cleaning_candidate_scope(
    problem: Problem, plan: CyclePlan, initial_state: Any,
) -> tuple[int | None, str]:
    """根据计划和现场返回可优化的完整 PJob 后缀起点及稳定的范围判定。

    只开放共享双锁、单槽纯并行产品。非空现场已发片所属的整个
    PJob 保留原宏动作前缀；空腔 Pre 可提前启动，不裁切计数或迁移 PM 承诺。
    """
    topology = plan.topology
    if topology.route_kind != ROUTE_KIND_PARALLEL:
        return None, "unsupported-route"
    if (topology.lock_mode != LOCK_MODE_SHARED or topology.downstream_robot or problem.dual_view
            or problem.dummy_clean or problem.dummy_wac
            or any(wafer.is_dummy for wafer in topology.feed_order)):
        return None, "unsupported-topology"
    chambers = topology.process_nodes[0].chambers
    if any(problem.chambers[name].capacity != 1 for name in chambers):
        return None, "unsupported-topology"
    occupancy = collect_cycle_occupancy(problem, topology, initial_state)
    active = (set(occupancy.occupied_chambers) | set(occupancy.held_vacuum)
              | set(occupancy.raw_lock_by_material) | set(occupancy.product_by_lock.values()))
    if occupancy.held_atmosphere is not None:
        active.add(occupancy.held_atmosphere)
    active.update(wafer.mat_id for wafer in topology.feed_order
                  if wafer.already_released or wafer.resume_stage_index)
    boundary = 0
    # 连续同属 PJob 为完整边界；包括 ATM 尚未归库或下一 PJob 已预取的现场。
    position = 0
    for _, members in groupby(topology.feed_order, key=lambda wafer: (wafer.cjob_id, wafer.pjob_name)):
        group = list(members)
        position += len(group)
        if any(wafer.mat_id in active for wafer in group):
            boundary = position
    suffix = topology.feed_order[boundary:]
    if not suffix:
        return None, "no-complete-pjob"
    process_stages = [[stage for stage in wafer.stages if stage.chamber in chambers
                       and stage.stage_type == "process"] for wafer in suffix]
    if any(len(stages) != 1 for stages in process_stages):
        return None, "unsupported-process-visits"
    owners = {wafer.pjob_name for wafer in suffix}
    has_job_cleaning = any(clean.time > 0 and (not clean.pjob_name or clean.pjob_name in owners)
                           and set(clean.visits).intersection(chambers)
                           for clean in (*problem.pre_clean, *problem.post_clean))
    if not has_job_cleaning and not any(stages[0].clean_trigger > 0 and stages[0].clean_time > 0
                                       for stages in process_stages):
        return None, "no-cleaning"
    # 非零初始计数不是冷启动研究状态；完整新 PJob 在累计历史中不得已有访问。
    counters = restore_process_counters(problem, MachineState.from_sources(problem, initial_state))
    if any(counters.get((chamber, owner), 0) for chamber in chambers for owner in owners):
        return None, "existing-process-counter"
    return boundary, "eligible"


def build_cleaning_services(wafers: tuple[Wafer, ...], chambers: tuple[str, ...], window: int,
                            *, pre_clean=(), post_clean=()) -> tuple[CleaningService, ...]:
    """按固定 PM 归属与 FIFO 生成有限服务词，window 是一次连续卸片的上限。

    计数按 PM/PJob 分开，只用于确定服务次序；Machine 仍独立判定真实清洁。
    输入和返回均不包含时刻，也不修改 wafer 或配方。
    """
    stages = {wafer.mat_id: next(stage for stage in wafer.stages
              if stage.stage_type == "process" and stage.chamber in chambers) for wafer in wafers}
    by_material = {wafer.mat_id: wafer for wafer in wafers}
    occupied: dict[str, Any] = {}
    counters: dict[tuple[str, str], int] = {}
    services: list[CleaningService] = []
    remaining = Counter((stages[wafer.mat_id].chamber, wafer.pjob_name) for wafer in wafers)
    entered = set()

    def due(chamber: str) -> bool:
        """由驻片自己的 Visit 与 PJob 判断本次离腔是否到期。"""
        material = occupied[chamber]
        stage = stages[material]
        count = counters.get((chamber, by_material[material].pjob_name), 0) + 1
        return stage.clean_trigger > 0 and count >= stage.clean_trigger

    def unload(chamber: str, incoming: Any = None) -> None:
        """提交符号离腔并更新独立周期；可同时按原模板换入下一片。"""
        material = occupied[chamber]
        is_due = due(chamber)
        key = (chamber, by_material[material].pjob_name)
        counters[key] = 0 if is_due else counters.get(key, 0) + 1
        remaining[key] -= 1
        services.append(CleaningService(chamber, incoming, material))

        del occupied[chamber]
        if incoming is not None:
            occupied[chamber] = incoming

            entered.add((chamber, by_material[incoming].pjob_name))

    def job_handoff(chamber: str, incoming: Wafer) -> bool:
        """按真实首/尾访问判断 Pre/Post 交接；不把批次长度换算成 WAC 阈值。"""
        previous = by_material[occupied[chamber]].pjob_name
        current = incoming.pjob_name
        if previous == current:
            return False
        pre_due = (chamber, current) not in entered and any(
            clean.time > 0 and chamber in clean.visits and clean.pjob_name in ("", current)
            for clean in pre_clean)
        post_due = remaining[chamber, previous] == 1 and any(
            clean.time > 0 and chamber in clean.visits and clean.pjob_name in ("", previous)
            for clean in post_clean)
        return pre_due or post_due

    for wafer in wafers:
        chamber = stages[wafer.mat_id].chamber
        if chamber in occupied:
            if next(iter(occupied)) != chamber:
                raise CleaningCandidateUnsupportedError("cleaning-service-assignment-fifo")
            if due(chamber) or job_handoff(chamber, wafer):
                for target in tuple(occupied)[:window]:
                    unload(target)
            else:
                unload(chamber, wafer.mat_id)
                continue
        services.append(CleaningService(chamber, wafer.mat_id))
        occupied[chamber] = wafer.mat_id

        entered.add((chamber, wafer.pjob_name))
    for chamber in tuple(occupied):
        unload(chamber)
    return tuple(services)


def build_cleaning_service_plan(problem: Problem, original: CyclePlan, *, boundary: int,
                                window: int, initial_state: Any = None) -> CyclePlan:
    """构造候选宏计划并钉住候选的入口锁；仅修改传入的隔离 Problem。

    非空前缀继续使用既有模板，后缀服务预约两把锁；ATM 的供片步骤记录
    所需 VAC 前缀长度，防止趁锁有空槽提前形成双片压力批。
    """
    topology = original.topology
    prefix = None
    if boundary:
        prefix_topology = replace(topology, feed_order=topology.feed_order[:boundary])
        prefix_occupancy = collect_cycle_occupancy(problem, prefix_topology, initial_state)
        prefix = build_cycle_plan(prefix_topology, problem=problem, initial_state=initial_state,
                                  occupancy=prefix_occupancy)
    wafers = topology.feed_order[boundary:]
    chambers = topology.process_nodes[0].chambers
    services = build_cleaning_services(wafers, chambers, window,
                                       pre_clean=problem.pre_clean, post_clean=problem.post_clean)
    by_material = {wafer.mat_id: wafer for wafer in wafers}
    vacuum = _StepWriter(topology.vacuum_robot)
    atmosphere = _StepWriter(topology.atmosphere_robot)
    releases: dict[int, int] = {}
    service_ends = []
    locks = topology.pressure_domains
    startup_count = next((index for index, service in enumerate(services)
                          if service.outgoing is not None), len(services))
    last_input_service = max(index for index, service in enumerate(services) if service.incoming is not None)

    # 各服务使用一把真实锁；取生片后该锁保留给本次成品交付，不插入下一供片。
    for index, service in enumerate(services):
        lock = locks[index % len(locks)]
        phase = (PHASE_STARTUP if index < startup_count else PHASE_DRAIN
                 if index > last_input_service else PHASE_STEADY)
        if service.incoming is not None:
            wafer = by_material[service.incoming]
            entry = next(stage for stage in wafer.stages
                         if stage.stage_type == "loadlock" and stage.ll_type == "entry")
            if lock not in (entry.stations):
                raise CleaningCandidateUnsupportedError("cleaning-service-lock-authorization")
            entry.chamber = lock
            vacuum.add(phase, index + 1, lock, outgoing=service.incoming)
        vacuum.add(phase, index + 1, service.chamber, incoming=service.incoming, outgoing=service.outgoing)
        if service.outgoing is not None:
            vacuum.add(phase, index + 1, lock, incoming=service.outgoing)
        service_ends.append(len(vacuum))

    def supply(index: int, release: int) -> None:
        """为指定服务预装生片，并登记完整服务释放屏障。"""
        service = services[index]
        if service.incoming is None:
            return
        wafer = by_material[service.incoming]
        first = len(atmosphere)
        _supply(atmosphere, wafer, locks[index % len(locks)], PHASE_SUPPLY, index + 1)
        for step_index in range(first, len(atmosphere)):
            releases[step_index] = release

    for index in range(min(len(locks), len(services))):
        supply(index, 0)
    for index, service in enumerate(services):
        if service.outgoing is not None:
            _collect(atmosphere, by_material[service.outgoing], locks[index % len(locks)],
                     PHASE_DRAIN, index + 1)
        if index + len(locks) < len(services):
            supply(index + len(locks), service_ends[index])

    suffix = CyclePlan(topology, tuple(vacuum), tuple(atmosphere), vacuum.lock_accesses(topology),
                       startup_count, len(wafers) - startup_count, len(services) - last_input_service - 1,
                       atmosphere_vacuum_releases=releases)
    return CyclePlan.concatenate(topology, [prefix, suffix]) if prefix else suffix


MAKESPAN_TOLERANCE_SECONDS = 1e-6


def choose_cleaning_schedule(problem, baseline, *, enabled, initial_state=None, current_time=0.0, initial_move_id=0):
    """保留原模板基线，枚举有限卸片窗口并返回真实工期最短的合法结果。

    窗口为 1..并行腔数，平局保留原模板；候选不改变每片既定 PM。
    返回结果的入口锁分配同步回调用者 Problem，其它候选不泄露状态。
    """
    from src.strategy.scheduler import _plan_diagnostics

    plan = baseline.cycle_plan
    boundary, scope = cleaning_candidate_scope(problem, plan, initial_state) if enabled else (None, "disabled")
    diagnostics = baseline.cycle_diagnostics
    diagnostics["cleaningServiceSelected"] = False
    diagnostics["cleaningServiceEnabled"] = enabled
    diagnostics["cleaningServiceBaselineMakespan"] = float(baseline.makespan)
    if boundary is None:
        diagnostics["cleaningServiceDecision"] = scope
        diagnostics["cleaningServiceCandidateCount"] = 0
        diagnostics["cleaningServiceScope"] = "original-template"
        return baseline
    started = perf_counter()
    candidates = []
    best, selected_problem = baseline, None
    # 快照和 Problem 都逐候选复制，避免前一 Machine 的资源日历污染后一个。
    for window in range(1, len(plan.topology.process_nodes[0].chambers) + 1):
        candidate_problem = deepcopy(problem)
        candidate_state = deepcopy(initial_state)
        by_material = {wafer.mat_id: wafer for wafer in candidate_problem.wafers}
        topology = replace(plan.topology, feed_order=tuple(by_material[wafer.mat_id] for wafer in plan.topology.feed_order))
        try:
            candidate_plan = build_cleaning_service_plan(
                candidate_problem, replace(plan, topology=topology), boundary=boundary,
                window=window, initial_state=candidate_state,
            )
            selector = CycleSelector(candidate_plan)
            candidate = schedule_with_machine(
                candidate_problem, selector, initial_state=candidate_state, current_time=current_time,
                initial_move_id=initial_move_id, allow_loadlock_exchange=True,
                loadlock_batch_size=1, machine_class=CleaningServiceMachine,
            )
            if selector.unfinished_robots:
                raise CycleTemplateInfeasibleError("清洁服务计划尚未完整提交")
            moves = list(candidate.machine_moves or [])
        except (CleaningCandidateUnsupportedError, CycleTemplateInfeasibleError, MachineDeadlockError) as error:
            candidates.append({"unloadWindow": window, "rejected": True,
                               "reason": type(error).__name__, "code": getattr(error, "code", None),
                               "detail": str(error)})
            continue
        candidates.append({"unloadWindow": window, "makespan": float(candidate.makespan)})
        if float(candidate.makespan) + MAKESPAN_TOLERANCE_SECONDS >= float(best.makespan):
            continue
        candidate.cycle_plan = candidate_plan
        candidate.cycle_diagnostics = {
            **diagnostics, **_plan_diagnostics(candidate_plan, topology),
            "cleaningServiceSelected": True, "cleaningServiceUnloadWindow": window,
            "cleaningServicePrefixWaferCount": boundary,
            "cleaningServiceScope": "shared-single-slot-parallel-fifo",
            **selector.diagnostics(),
            "moveCount": len(moves),
        }
        best, selected_problem = candidate, candidate_problem
    decision = "selected" if selected_problem is not None else (
        "all-candidates-rejected" if all(candidate.get("rejected") for candidate in candidates)
        else "no-faster-candidate"
    )
    best.cycle_diagnostics.update({
        "cleaningServiceDecision": decision,
        "cleaningServiceCandidateCount": len(candidates),
        "cleaningServiceCandidates": candidates,
        "cleaningServiceComparisonSeconds": perf_counter() - started,
        "cleaningServiceBaselineMakespan": float(baseline.makespan),
    })
    if selected_problem is not None:
        selected_wafers = {wafer.mat_id: wafer for wafer in selected_problem.wafers}
        for wafer in problem.wafers:
            for stage, selected in zip(wafer.stages, selected_wafers[wafer.mat_id].stages):
                stage.chamber = selected.chamber
    return best


class CleaningServiceMachine(CycleMachine):
    """按固定服务计划提前启动真实 PreClean，避免先取首片再等待清洁。"""

    def __init__(self, *args, **kwargs):
        """恢复 Machine 后，仅为各 PM 的第一个实际待加工 PJob 排首次前清洁。"""
        super().__init__(*args, **kwargs)
        first_owner = {}
        for wafer in sorted(self.task.wafers, key=lambda item: item.wid):
            for stage in wafer.stages:
                if stage.stage_type == "process":
                    first_owner.setdefault(stage.chamber, wafer.pjob_name)
        for station, owner in first_owner.items():
            self._start_ready_pre_clean(owner, station)

    def _start_ready_pre_clean(self, owner, station_name):
        """在目标 PM 无片、门关闭、前驱结束且确有后续访问时追加该 PJob 前清洁。"""
        station = self.state.stations.get(station_name)
        predecessor = self._process_job_predecessors.get((owner, station_name))
        if (station is None or not self._pre_clean_required(owner, station_name)
                or self._remaining_process_visits.get((owner, station_name), 0) <= 0
                or predecessor and self._remaining_process_visits.get((predecessor, station_name), 0) > 0
                or any(slot.material is not None for slot in station.slots.values())
                or station.door is not DoorState.CLOSED and not is_doorless_station(station_name)):
            return
        self._schedule_pre_clean(owner, station_name)

    def _schedule_successor_pre_clean(self, completed_pjob_name, station_name):
        """前批末片出腔并排完 WAC/Post 后，按该腔真实后继启动 PreClean。"""
        for (owner, chamber), predecessor in self._process_job_predecessors.items():
            if chamber == station_name and predecessor == completed_pjob_name:
                self._start_ready_pre_clean(owner, station_name)
                break
