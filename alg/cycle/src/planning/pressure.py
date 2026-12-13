"""分向锁两片模板的供片/回收编排与压力批次身份。

沿 VAC 访问序列计算入口取空时已经形成的出口批，启动先补片，稳态连续供回。
出口在入口取空前已成批时先回收再补片，避免两侧空位互等。
已切压的现场残批独立排空，不与新物料重复切压。
物理动作仍由 Machine 生成。
"""
from __future__ import annotations
from typing import Any, Dict, Optional
from src.model import Problem
from src.machine.cleaning import counter_key, restore_process_counters, seed_process_counters
from src.machine.state import MachineState
from src.config import read_options
from src.planning.flow import (
    CycleOccupancy, CyclePlan, _StepWriter, _VacuumChain, _supply,
    _collect, _write_atmosphere_return, PHASE_SUPPLY, PHASE_STARTUP, PHASE_STEADY, PHASE_DRAIN,
    LOADLOCK_ACCESS_PICK, LOADLOCK_ACCESS_DELIVER,
)
from src.planning.topology import (
    CycleTopology, LOCK_MODE_DEDICATED, LOCK_MODE_SINGLE, ROUTE_KIND_PARALLEL,
    requires_dummy_wac,
)
from collections import defaultdict
from itertools import product
from src.twins.snapshot import project_dual_machine_state
from src.planning.flow import _material_resolver


BATCH_SIZE = 2


def assign_batch_slots(plan, occupancy, problem, initial_state=None):
    """按真实路线的访问次序为压力批选槽，保留现场槽及各趟 Route 授权。

    Dummy 规划视图是副本且不在全局产品占用表中，槽位必须写入 Machine
    使用的完整物理路线。同一库存 Dummy 再次经过同一锁时推进到下一工序。
    返回带外部 StepID 的单片尾批访问及完整压力批身份，供执行与候选过滤使用。
    """
    state = project_dual_machine_state(problem, initial_state)
    resolve = _material_resolver(problem)
    resident_locations = {}
    for station_name, station in (getattr(state, "stations", None) or {}).items():
        for slot_id, slot in station.slots.items():
            material = resolve(slot.material)
            if material is not None:
                resident_locations[material] = (station_name, slot_id - 1)
    stages_by_visit = defaultdict(list)
    for wafer in problem.wafers:
        for index, stage in enumerate(wafer.stages):
            if stage.stage_type in ("loadlock", "source"):
                resident = False
                if index == 0 and stage.ll_type and state is not None:
                    location = resident_locations.get(wafer.mat_id)
                    # 已持离锁的首 source 只记录已完成的访问，下一压力批对应后续趟。
                    if location is None or location[0] != stage.chamber:
                        continue
                    # Dummy 不在产品占用表中，必须按真实快照固定仍驻锁的原槽。
                    stage.slot, resident = location[1], True
                stages_by_visit[wafer.mat_id, stage.chamber].append((stage, resident))
    visit_counts = defaultdict(int)
    single_pressure_visits = set()
    pressure_batch_visits = set()
    for station, members in plan.pressure_batches:
        stages = []
        batch_visits = []
        for material in members:
            key = material, station
            visit = visit_counts[key]
            visits = stages_by_visit[key]
            if visit >= len(visits):
                raise ValueError(f"两片循环找不到晶圆 {material} 的 LoadLock {station} 工序")
            stage, source_resident = visits[visit]
            batch_visits.append((material, stage.step_id))
            if len(members) == 1:
                single_pressure_visits.add((station, material, stage.step_id))
            visit_counts[key] += 1
            resident = source_resident or visit == 0 and (
                occupancy.raw_lock_by_material.get(material) == station
                or material in occupancy.products_by_lock.get(station, ()))
            options = (stage.slot + 1,) if resident else (
                stage.slot_options_by_chamber.get(station) or (stage.slot + 1,))
            stages.append((stage, tuple(options), resident))
        pressure_batch_visits.add((station, frozenset(batch_visits)))
        # 两片时尝试完整组合，避免首片占走第二片唯一授权槽。
        assignment = next((slots for slots in product(*(row[1] for row in stages))
                           if len(set(slots)) == len(slots)), None)
        if assignment is None:
            raise ValueError(f"LoadLock {station} 的两片批 {members} 没有互异的 Route 授权槽位")
        for (stage, _, resident), slot in zip(stages, assignment):
            if not resident:
                stage.slot = slot - 1
    return frozenset(single_pressure_visits), frozenset(pressure_batch_visits)


def _groups(materials, serviced):
    """保留已切压现场首批，其余物料按两片编批，最后不足两片按尾批。"""
    ready = tuple(material for material in materials if material in serviced)
    pending = [material for material in materials if material not in serviced]
    return ([ready] if ready else []) + [tuple(pending[i:i + BATCH_SIZE])
                                        for i in range(0, len(pending), BATCH_SIZE)]


def write_batched_atmosphere(topology, occupancy, accesses, supply, collect):
    """生成 ATM 队列并返回压力批身份；供片轮号表示上一入口批取空依赖。

    不依赖时间估计：只有 VAC 取下一入口批之前可以交付的整批成品，
    才能安排回收；若该批在上一入口批取空前形成，先回收再供下一批。
    避免启动少一片或 WAC 提前卸片导致 ATM/VAC 循环等待。
    supply、collect 分别接收物料与释放轮号，按调用顺序写入单臂队列。
    """
    entrance, outlet = topology.pressure_domains
    feed = {wafer.mat_id: wafer for wafer in occupancy.feed_wafers}
    incoming = _groups(list(feed), occupancy.serviced_lock_materials)
    products = list(occupancy.products_by_lock.get(outlet, ()))
    products.extend(access.delivered for access in accesses
                    if access.access == LOADLOCK_ACCESS_DELIVER)
    outgoing = _groups(products, occupancy.serviced_lock_materials.intersection(
        occupancy.products_by_lock.get(outlet, ())))
    pick_position = {access.retrieved: i for i, access in enumerate(accesses)
                     if access.access == LOADLOCK_ACCESS_PICK}
    pick_round = {access.retrieved: access.feed_round for access in accesses
                  if access.access == LOADLOCK_ACCESS_PICK}
    delivered_position = {material: -1 for material in occupancy.products_by_lock.get(outlet, ())}
    delivered_position.update({access.delivered: i for i, access in enumerate(accesses)
                               if access.access == LOADLOCK_ACCESS_DELIVER})
    returned = 0
    held_supply = occupancy.held_atmosphere if occupancy.held_atmosphere in feed else None
    if held_supply is not None:
        # 单臂已持生片时先安排入锁，不能先要求它回收出口成品。
        supply(feed[held_supply], 0)
    # 已持成品表示重算切在回收途中；先收完已切压的现场残批，再开启下一次供片。
    if (occupancy.held_atmosphere is not None and occupancy.held_atmosphere not in feed
            and outgoing and all(mid in occupancy.serviced_lock_materials for mid in outgoing[0])):
        for material in outgoing[0]:
            collect(material, 0)
        returned = 1
    for index, batch in enumerate(incoming):
        release = pick_round[incoming[index - 1][-1]] if index else 0
        position = pick_position[batch[0]]
        available = (outgoing[returned] if returned < len(outgoing)
                     and all(delivered_position[mid] < position for mid in outgoing[returned]) else ())
        # 若出口整批在上一入口批取空前已形成，先回收再补下一批。
        # WAC 先卸后补和重算持片交付均可能提前填满出口，不能让 ATM
        # 等待入口空位、VAC 同时等待出口空位。其余情况维持先补后收。
        release_position = pick_position[incoming[index - 1][-1]] if index else position
        collect_first = bool(available) and all(
            delivered_position[mid] < release_position for mid in available)
        if collect_first:
            for material in available:
                collect(material, release)
        pending_supply = [mid for mid in batch if mid not in occupancy.raw_lock_by_material
                          and mid != held_supply]
        for material in pending_supply:
            supply(feed[material], release)
        if not collect_first:
            for material in available:
                collect(material, release)
        returned += bool(available)
    for batch in outgoing[returned:]:
        for material in batch:
            collect(material, len(feed))
    return tuple((entrance, batch) for batch in incoming) + tuple((outlet, batch) for batch in outgoing)


def _seed_wac_counts(problem: Optional[Problem], initial_state: Any) -> Dict[Any, int]:
    """按 Machine 离腔口径恢复各腔已完成次数，供重算判断下一次是否 WAC。

    快照在加工完成时累计，计划层在旧片离腔时累计。有现场状态时走
    ``restore_process_counters``，扣掉仍停在腔内、尚未离腔的已加工访问。
    """
    if problem is None:
        return {}
    if isinstance(initial_state, MachineState):
        return dict(restore_process_counters(problem, initial_state))
    counts: Dict[Any, int] = dict(seed_process_counters(problem))
    for station, value in (problem.initial_process_visits or {}).items():
        counts.setdefault(station, int(value))
    return counts


def build_dedicated_plan(
    topology: CycleTopology, occupancy: CycleOccupancy,
    *, loadlock_batch_size: int = 1, problem: Optional[Problem] = None,
    initial_state: Any = None, clean_overlap=None,
) -> CyclePlan:
    """从冷启动或现场占用生成无 LL 换片的队列，不修改现场。

    每轮取生片、交接 PM，并立即将旧成品放到 O。ATM 初次供一片，随后
    按 VAC 访问顺序服务；分向先补 I 再收 O，单锁先收再补。有限批次
    最后只回收。重算先续接已有持片和锁内物料，避免重新供入在制品。

    分向并行且产品 WacClean 到期时，VAC 改为先取旧片送出口，再去入口
    取生片放回已清洁腔；冷启动和补片重算使用同一判断。
    """
    entrance, outlet = topology.pressure_domains[0], topology.pressure_domains[-1]
    chain = _VacuumChain(topology, occupancy)
    vacuum, contents = chain.steps, chain.contents
    feed, wafers = occupancy.feed_wafers, occupancy.wafer_by_material
    startup = drain = 0

    # 分向并行 WacClean：腔室接下来要清洁时先出旧片，再取生片放回。
    # 冷启动和现场重算都启用；计数从快照恢复，避免补片后从零误判。
    if clean_overlap is None:
        clean_overlap = read_options()["cleanHandoffLoadLockOverlap"]
    wac_reorder = (clean_overlap and topology.lock_mode == LOCK_MODE_DEDICATED
                   and topology.route_kind == ROUTE_KIND_PARALLEL and problem is not None)

    def wac_process_stage(wafer):
        stages = topology.vacuum_process_stages(wafer)
        if len(stages) == len(topology.process_nodes) == 1 and stages[0].clean_time > 0 and stages[0].clean_trigger > 0:
            return stages[0]
        return None

    wac_counts: Dict[Any, int] = _seed_wac_counts(problem, initial_state) if wac_reorder else {}

    def deliver(material, phase, feed_round):
        """本轮成品立即交付到固定出口，释放 VAC 双臂。"""
        nonlocal drain
        if phase == PHASE_DRAIN:
            drain += 1
        vacuum.add(phase, feed_round, outlet, incoming=material)

    def count_swap(chamber, material, previous):
        stage = wac_process_stage(wafers[material])
        if stage is not None:
            key = counter_key(problem, chamber, wafers[previous].pjob_name)
            visits = wac_counts.get(key, 0) + 1
            wac_counts[key] = 0 if visits >= stage.clean_trigger else visits

    def advance(material, phase, number):
        product = chain.advance(material, phase, number, count_swap if wac_reorder else None)
        if product is not None:
            deliver(product, phase, number)

    for material in chain.resume_order():
        advance(material, PHASE_STARTUP, 0)

    for number, wafer in enumerate(feed, start=1):
        # 一轮能否出成品由沿途占用决定，不能把串行中间换片误标成稳态。
        carried = wafer.mat_id
        while carried is not None and not chain.finished(carried):
            carried = contents.get(chain.target(carried))
        produces_product = carried is not None
        phase = PHASE_STEADY if produces_product else PHASE_STARTUP
        startup += int(not produces_product)
        if problem is not None and problem.dummy_wac:
            chamber = chain.target(wafer.mat_id)
            previous = contents.get(chamber)
            if previous is not None and requires_dummy_wac(wafers[previous], chamber, problem):
                # Dummy 出腔才能触发空腔 WAC。分向锁先送旧片到出口，
                # 再从入口取新片，避免入口 Pick 的加工预览与旧片互锁。
                vacuum.add(phase, number, chamber, outgoing=previous)
                del contents[chamber]
                advance(previous, phase, number)
        if wac_reorder and (stage := wac_process_stage(wafer)) is not None:
            # WacClean 到期的稳态轮：先取腔室旧片送出口，再去入口取生片，
            # 最后回腔室 Place；空腔清洁与 LoadLock 往返并行执行。
            chamber = chain.target(wafer.mat_id)
            previous = contents.get(chamber)
            if previous is not None:
                key = counter_key(problem, chamber, wafers[previous].pjob_name)
                visits = wac_counts.get(key, 0) + 1
                if visits >= int(stage.clean_trigger):
                    vacuum.add(phase, number, chamber, outgoing=previous)
                    deliver(previous, phase, number)
                    vacuum.add(phase, number, entrance, outgoing=wafer.mat_id)
                    vacuum.add(phase, number, chamber, incoming=wafer.mat_id)
                    contents[chamber] = wafer.mat_id
                    chain.cursors[wafer.mat_id] += 1
                    wac_counts[key] = 0
                    continue
        vacuum.add(phase, number, entrance, outgoing=wafer.mat_id)
        advance(wafer.mat_id, phase, number)
    # 尾段优先取剩余工序最少、输入顺序最早的在制品，逐片走完并交付 O。
    while contents:
        number = len(feed) + drain + 1
        advance(chain.drain_pick(number), PHASE_DRAIN, number)

    accesses = vacuum.lock_accesses(topology)
    atmosphere_steps, batches = build_dedicated_atmosphere_plan(
        topology, occupancy, accesses, loadlock_batch_size=loadlock_batch_size,
    )
    return CyclePlan(topology, tuple(vacuum), atmosphere_steps, tuple(accesses),
                     startup, len(feed) - startup, drain, loadlock_batch_size=loadlock_batch_size,
                     pressure_batches=batches)


def build_dedicated_atmosphere_plan(
    topology: CycleTopology, occupancy: CycleOccupancy, accesses,
    *, loadlock_batch_size: int = 1,
):
    """依据 VAC 锁访问建立无 LL 交换的 ATM 队列与压力批身份。

    分向锁先补入口再收出口，单锁先收成品再补生片；供片均保留原路线、
    初始持片和真实槽位。本函数由普通 PM 接力及重入逐片模板共同使用。
    返回 ``(ATM 步骤, 压力批)``，不修改现场快照。
    """
    single = topology.lock_mode == LOCK_MODE_SINGLE
    entrance, outlet = topology.pressure_domains[0], topology.pressure_domains[-1]
    atmosphere = _StepWriter(topology.atmosphere_robot)
    feed = list(occupancy.feed_wafers)
    wafers = occupancy.wafer_by_material
    def supply(wafer, number):
        """沿原进程送到 I，已在锁内或 ATM 手中的物料不重复取片。"""
        if wafer.mat_id in occupancy.raw_lock_by_material:
            return
        phase = PHASE_SUPPLY if number == 0 else PHASE_STEADY
        _supply(atmosphere, wafer, entrance, phase, number,
                holding=occupancy.held_atmosphere == wafer.mat_id)

    def collect(material, number):
        _collect(atmosphere, wafers[material], outlet, PHASE_DRAIN, number)

    held_atmosphere = occupancy.held_atmosphere
    if held_atmosphere is not None and wafers[held_atmosphere] not in feed:
        _write_atmosphere_return(atmosphere, wafers[held_atmosphere],
                                 phase=PHASE_DRAIN, feed_round=0)
    if loadlock_batch_size > 1:

        batches = write_batched_atmosphere(topology, occupancy, accesses, supply, collect)
        return tuple(atmosphere), batches
    if feed and not single:
        supply(feed[0], 0)
    for lock, material in occupancy.product_by_lock.items():
        if lock != outlet:
            raise ValueError("分向模板现场成品不在固定出口锁")
        collect(material, 0)
    if feed and single:
        # 重算时 VAC 已持有的成品必须先交付、回收，再往同锁供片。
        for access in accesses:
            if access.feed_round == 0 and access.access == LOADLOCK_ACCESS_DELIVER:
                collect(access.delivered, 0)
        supply(feed[0], 0)
    for index, access in enumerate(accesses):
        if single and feed and access.feed_round == 0:
            continue
        if access.access == LOADLOCK_ACCESS_DELIVER:
            collect(access.delivered, access.feed_round)
        # 单锁等本轮所有交付回收后补片；分向锁在入口 Pick 后即可补片。
        refill = (index + 1 == len(accesses) or accesses[index + 1].feed_round != access.feed_round
                  if single else access.access == LOADLOCK_ACCESS_PICK)
        if refill and access.feed_round < len(feed) and (not single or access.feed_round > 0):
            supply(feed[access.feed_round], access.feed_round)
    return tuple(atmosphere), ()
