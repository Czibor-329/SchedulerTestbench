"""把复合 Dummy 路线投影为各产品 PJob 的 Cycle 发片前缀。

编译器以一片物理 Dummy 对应一个复合 Route，Route 可跨多个产品 PJob 重复
经过 ``DummyPort → LoadLock → PM → LoadLock → DummyPort``。Cycle 不把复合
Route 当成产品串行工艺，而是按 ``Stage.dummy_owner`` 切成独立趟次，并把这些
趟次放到所属产品片之前。投影只服务宏计划，Machine 仍执行原 Problem 中的
同一物理 MatID，因此不会复制库存或改变标准输出。
"""
from __future__ import annotations
from itertools import zip_longest
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from typing import Dict, List, Sequence, Tuple
from src.model import Problem, Wafer
from src.planning.topology import CycleTopology, LOCK_MODE_DEDICATED, LOCK_MODE_SHARED, ROUTE_KIND_PARALLEL


def _dummy_trip_view(wafer: Wafer, process_index: int) -> Wafer:
    """截取一个 Dummy process 两侧最近的 DummyPort 边界，生成单趟规划视图。"""
    start = process_index
    while start > 0 and not (
            wafer.stages[start].chamber == "DummyPort"
            and wafer.stages[start].stage_type in {"source", "buffer"}):
        start -= 1
    end = process_index
    while end + 1 < len(wafer.stages) and not (
            wafer.stages[end].chamber == "DummyPort"
            and wafer.stages[end].stage_type in {"sink", "buffer"}):
        end += 1
    if (start >= process_index and process_index != 0) or end <= process_index:
        raise ValueError(f"Dummy {wafer.mat_id} 的第 {process_index} 个加工步骤缺少归库边界")
    stages = deepcopy(wafer.stages[start:end + 1])
    if start != 0:
        stages[0].stage_type = "source"
    stages[-1].stage_type = "sink"
    for index, stage in enumerate(stages):
        stage.j = index
    return replace(wafer, route_name=f"{wafer.route_name}#dummy-trip-{process_index}",
                   stages=stages, transports=wafer.transports[start:end], resume_stage_index=0,
                   transport_step_ids=wafer.transport_step_ids[start:end], cycle_parallel_chamber="")



def _round_robin_dummy_prefix(
    dummy_trips: Sequence[Wafer],
    chamber_order: Sequence[str],
    *,
    assignment_phase: int = 0,
) -> List[Wafer]:
    """按“轮次优先、PM 次序其次”交错 Dummy 趟次。

    例如每个 PM 需要两次 Dummy 时，顺序为
    ``PM1, PM2, PM3, PM1, PM2, PM3``，而不是按 PM 分组连续执行。
    """
    trips_by_chamber = {}
    for trip in dummy_trips:
        stages = trip.process_stages
        if len(stages) != 1:
            raise ValueError(f"Dummy {trip.mat_id} 单趟视图包含 {len(stages)} 个加工步骤")
        stage = stages[0]
        trips_by_chamber.setdefault(str(stage.chamber), []).append((stage.dummy_visit_order, trip))

    order = list(chamber_order)
    if order:
        offset = assignment_phase % len(order)
        order = order[offset:] + order[:offset]
    queues = [sorted(trips_by_chamber[pm], key=lambda row: row[0])
              for pm in dict.fromkeys([*order, *trips_by_chamber]) if pm in trips_by_chamber]
    return [row[1] for round_ in zip_longest(*queues) for row in round_ if row is not None]


def build_cycle_owner_topologies(
    problem: Problem,
    topology: CycleTopology,
) -> Tuple[CycleTopology, ...]:
    """按产品 PJob 构造 ``Dummy 前缀 + 产品片`` 的连续 Cycle 视图。

    同一 PJob 内 Dummy 与产品共享一份宏计划，因此产品可以在 Dummy 尚未回到
    DummyPort 时进入 LoadLock。不同 PJob 仍沿编译后的优先级顺序串接，保证
    同一物理 Dummy 的复用次序与既有发片控制一致。这里的分段只表达归属与
    轮转相位；共享锁并行入口可在库存检查通过后把多段合成连续循环。
    宏计划按库存边界分段，真实归库与再出库由 Machine 检查。
    """
    product_by_owner: Dict[str, List[Wafer]] = {}
    for wafer in topology.feed_order:
        product_by_owner.setdefault(str(wafer.pjob_name), []).append(wafer)
    if not product_by_owner:
        return (topology,)

    dummy_by_owner: Dict[str, List[Wafer]] = {}
    returning_dummies: List[Wafer] = []
    for wafer in sorted(problem.wafers, key=lambda item: int(item.wid)):
        if not wafer.is_dummy:
            continue
        # 重算裁剪后，已完成加工的趟次只剩 PM/锁到 DummyPort 的回库尾段。
        # 保留该尾段占用，后续复用趟次才能在真实归库后重新出库。
        return_end = next((index for index, stage in enumerate(wafer.stages)
                           if stage.stage_type in {"buffer", "sink"}
                           and stage.chamber == "DummyPort"), None)
        if (return_end is not None and return_end > 0
                and wafer.stages[0].chamber != "DummyPort"
                and not any(stage.stage_type == "process"
                            for stage in wafer.stages[:return_end])):
            stages = deepcopy(wafer.stages[:return_end + 1])
            stages[-1].stage_type = "sink"
            stages[0].dummy_owner = next(iter(product_by_owner))
            returning_dummies.append(replace(
                wafer, stages=stages, transports=list(wafer.transports[:return_end]),
                transport_step_ids=list(wafer.transport_step_ids[:return_end]),
            ))
        for process_index, stage in enumerate(wafer.stages):
            owner = str(stage.dummy_owner or "")
            if stage.stage_type != "process" or not owner:
                continue
            dummy_by_owner.setdefault(owner, []).append(_dummy_trip_view(wafer, process_index))

    if not dummy_by_owner and not returning_dummies:
        return (topology,)

    ordered_owners = sorted(
        product_by_owner,
        key=lambda owner: min(int(wafer.wid) for wafer in product_by_owner[owner]),
    )
    segments: List[CycleTopology] = []
    assignment_phase = topology.assignment_phase
    for owner in ordered_owners:
        prefix = _round_robin_dummy_prefix(
            dummy_by_owner.get(owner, []),
            tuple(dict.fromkeys(pm for node in topology.process_nodes for pm in node.chambers)),
            # 串行级联每片产品访问全部 PM，不消费并行 PM 分配相位。
            # 每个产品 PJob 的 Dummy 保持原 Route 次序 A1→B1→A2→B2。
            assignment_phase=0 if topology.downstream_robot else assignment_phase,
        )
        products = product_by_owner[owner]
        segments.append(replace(
            topology,
            feed_order=tuple([*(returning_dummies if not segments else []), *prefix, *products]),
            assignment_phase=assignment_phase,
        ))
        # 归库尾段只恢复物理占用；没有新的 PM 访问，不能再次消费轮转位置。
        assignment_phase += len(prefix) + len(products)
    return tuple(segments)


def split_reused_dummy_segments(topology: CycleTopology, *, held_atmosphere=None) -> Tuple[CycleTopology, ...]:
    """在重复库存或同腔下一轮发片前排空，返回保持选腔相位的分段。

    输入为一个产品归属的规划视图，不修改物理库存或路线。每段最多使用同一
    Dummy 一次；分向锁还限制每段每腔一次，并先接续在途趟次。held_atmosphere
    标识 ATM 真实持片，避免把这趟当成尚在库存的新片。返回值供宏模板顺序展开。
    """
    segments = []
    pending = []
    seen = set()
    chambers = set()
    phase = topology.assignment_phase
    dummy_materials = [wafer.mat_id for wafer in topology.feed_order if wafer.is_dummy]
    if (len(dummy_materials) == len(set(dummy_materials))
            and not (topology.downstream_robot and topology.lock_mode == LOCK_MODE_DEDICATED)):
        return (topology,)
    # 在途趟次先按真实现场收尾；库存新趟不能抢占其入口锁或目标 PM。
    held_visit = next((wafer for wafer in topology.feed_order if wafer.mat_id == held_atmosphere), None)
    residents = tuple(wafer for wafer in topology.feed_order if topology.lock_mode == LOCK_MODE_DEDICATED
                      and wafer.is_dummy
                      and (wafer.stages[0].chamber != "DummyPort" or wafer is held_visit))
    if residents:
        segments.append(replace(topology, feed_order=residents))
        phase += sum(any(stage.stage_type == "process" for stage in wafer.stages)
                     for wafer in residents)
    for wafer in topology.feed_order:
        if any(wafer is resident for resident in residents):
            continue
        targets = {stage.chamber for stage in wafer.stages if stage.stage_type == "process"}
        if (wafer.is_dummy and wafer.mat_id in seen
                or topology.lock_mode == LOCK_MODE_DEDICATED and wafer.is_dummy and targets & chambers
                or not wafer.is_dummy and seen):
            segments.append(replace(topology, feed_order=tuple(pending), assignment_phase=phase))
            phase += sum(not item.is_dummy or any(
                stage.stage_type == "process" for stage in item.stages
            ) for item in pending)
            pending = []
            seen = set()
            chambers = set()
        pending.append(wafer)
        if wafer.is_dummy:
            seen.add(wafer.mat_id)
            chambers.update(targets)
    if pending:
        segments.append(replace(topology, feed_order=tuple(pending), assignment_phase=phase))
    return tuple(segments)




class DummyInventoryOverlapError(ValueError):
    """连续宏计划要求尚未归库的同一物理 Dummy 再次出库。"""


def distinguish_dummy_visits(topology):
    """返回规划拓扑及趟次到物理 ID 的映射；输入拓扑和库存保持不变。"""
    counts = Counter()
    identities = {}
    wafers = []
    for wafer in topology.feed_order:
        material = wafer.mat_id
        if wafer.is_dummy:
            counts[material] += 1
            if counts[material] > 1:
                key = (material, counts[material])
                identities[key] = material
                wafer = replace(wafer, mat_id=key)
        wafers.append(wafer)
    return replace(topology, feed_order=tuple(wafers)), identities


def restore_dummy_identities(plan, topology, identities):
    """恢复各宏步骤的物理 ID，并拒绝尚未归库的重复出库或 self Swap。"""
    def steps(values):
        """只重写内部趟次键；机器人、槽位授权和动作顺序保持原值。"""
        result = []
        for step in values:
            incoming = identities.get(step.incoming, step.incoming)
            outgoing = identities.get(step.outgoing, step.outgoing)
            if incoming is not None and incoming == outgoing:
                raise DummyInventoryOverlapError(f"Dummy {incoming} 库存不足，固定循环不能重复复用尚未归库的同一物理片")
            result.append(replace(step, incoming=incoming, outgoing=outgoing))
        return tuple(result)

    atmosphere = steps(plan.atmosphere_steps)
    dummy_sources = {wafer.mat_id: wafer.stages[0].chamber for wafer in topology.feed_order
                     if wafer.is_dummy}
    active = set()
    for step in atmosphere:
        if step.operation == "pick" and step.station == dummy_sources.get(step.outgoing):
            if step.outgoing in active:
                raise DummyInventoryOverlapError(f"Dummy {step.outgoing} 库存不足，固定供片次序先于原槽归库")
            active.add(step.outgoing)
        elif step.operation == "place" and step.station == dummy_sources.get(step.incoming):
            active.discard(step.incoming)
    return replace(plan, topology=topology, vacuum_steps=steps(plan.vacuum_steps),
                   atmosphere_steps=atmosphere,
                   loadlock_accesses=tuple(replace(access,
                       retrieved=identities.get(access.retrieved, access.retrieved),
                       delivered=identities.get(access.delivered, access.delivered))
                       for access in plan.loadlock_accesses),
                   pressure_batches=tuple((station, tuple(identities.get(material, material) for material in materials))
                                          for station, materials in plan.pressure_batches))


def preload_segment_dummy(plans, topology):
    """返回调整后的独立计划和预装次数；仅前移已有的原槽取片与入锁步骤。

    必须证明目标锁的前段最终交付已被 ATM 取走，且 Dummy 已归库。
    VAC 的 PM 访问次序和产品回收顺序保持不变；下一段锁名可成对互换，
    输入计划保持不变。
    """
    if (topology.lock_mode != LOCK_MODE_SHARED
            or topology.route_kind != ROUTE_KIND_PARALLEL or topology.downstream_robot):
        return plans, 0
    result = list(plans)
    count = 0
    for index in range(1, len(result)):
        previous, following = result[index - 1:index + 1]
        steps = following.atmosphere_steps
        if len(steps) < 2:
            continue
        pick, place = steps[:2]
        if (pick.operation != "pick" or pick.station != "DummyPort"
                or place.operation != "place" or place.incoming != pick.outgoing
                or place.station not in topology.pressure_domains):
            continue
        earlier = previous.atmosphere_steps
        # 前段最后两次回收可能与下一段冷启动的 A/B 相位相反；选择先空出的锁。
        final_pick_by_lock = {step.station: position for position, step in enumerate(earlier)
                              if step.operation == "pick" and step.station in topology.pressure_domains}
        available_lock = min(final_pick_by_lock, key=final_pick_by_lock.get, default=place.station)
        if available_lock != place.station:
            lock_map = dict(zip(topology.pressure_domains, reversed(topology.pressure_domains)))
            def relabel(rows):
                return tuple(replace(row, station=lock_map.get(row.station, row.station)) for row in rows)
            following = replace(following, vacuum_steps=relabel(following.vacuum_steps),
                                atmosphere_steps=relabel(steps), loadlock_accesses=relabel(following.loadlock_accesses))
            steps = following.atmosphere_steps
            pick, place = steps[:2]
        last_pick = final_pick_by_lock.get(place.station)
        if last_pick is None:
            continue
        collected = earlier[last_pick].outgoing
        final_access = next((access for access in reversed(previous.loadlock_accesses)
                             if access.station == place.station), None)
        if final_access is None or final_access.delivered != collected:
            continue
        # 等当前持片完整回盒，再发 Dummy；另一个锁的尾片仍继续正常回收。
        insertion = next((position for position in range(last_pick + 1, len(earlier))
                          if earlier[position].operation == "pick"
                          and earlier[position].outgoing != collected), None)
        if insertion is None or any(step.station == place.station for step in earlier[insertion:]):
            continue
        if any(step.operation == "place" and step.station == "DummyPort"
               and step.incoming == pick.outgoing for step in earlier[insertion:]):
            continue
        result[index - 1] = replace(previous, atmosphere_steps=(
            earlier[:insertion] + steps[:2] + earlier[insertion:]
        ))
        result[index] = replace(following, atmosphere_steps=steps[2:])
        count += 1
    return result, count

def restore_owner_segments(problem, topology, occupied):
    """按第一段实际供片顺序恢复并行轮转锚点，再据此生成各 Job 段。"""
    from src.planning.topology import restore_cycle_assignment_phase
    owners = build_cycle_owner_topologies(problem, topology)
    first = owners[0]
    phase_input = replace(topology, feed_order=tuple(w for w in first.feed_order if not w.is_dummy or w.process_stages))
    restored = restore_cycle_assignment_phase(phase_input, occupied)
    topology = replace(topology, assignment_phase=restored.assignment_phase)
    return topology, build_cycle_owner_topologies(problem, topology)
