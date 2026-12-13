"""双腔状态投影与部分收片释放。"""
from __future__ import annotations
from copy import deepcopy, copy
from src.machine.state import MachineState, SlotState


def logical_station_slot(problem, station, slot):
    """将物理站槽映射到编译器的逻辑站槽；LoadLock 层号保持不变。"""
    view = problem.dual_view or {}
    for merged, members in (view.get("merged_ll") or {}).items():
        if station in members:
            return merged, slot
    kind = str((view.get("physical_stations") or {}).get(station, {}).get("Type", "")).lower()
    if kind in {"multiprocesschamber", "cooler"}:
        return station, (slot + 1) // 2
    return station, slot


def project_dual_machine_state(problem, physical):
    """复制现场状态并投影逻辑资源，不写回调用方的物理回放状态。"""
    if not problem.dual_view or not isinstance(physical, MachineState):
        return physical
    projected = physical.clone()
    representatives = {wafer.mat_id for wafer in problem.wafers}
    groups = problem.dual_view.get("merged_ll") or {}
    for merged, members in groups.items():
        available = [physical.stations[name] for name in members if name in physical.stations]
        if not available:
            continue
        station = deepcopy(available[0])
        station.name = merged
        station.slots = {slot: SlotState() for source in available for slot in source.slots}
        for field in ("door_busy_until", "transfer_busy_until", "environment_busy_until"):
            setattr(station, field, max(getattr(source, field) for source in available))
        for source in available:
            for slot, value in source.slots.items():
                if value.material is not None and value.material.material_id in representatives:
                    station.slots[slot] = deepcopy(value)
        projected.stations[merged] = station
        for member in members:
            projected.stations.pop(member, None)
    for name, station in projected.stations.items():
        slots = {}
        for slot, value in station.slots.items():
            _, logical_slot = logical_station_slot(problem, name, slot)
            if value.material is not None and value.material.material_id not in representatives:
                value = SlotState()
            if logical_slot not in slots or value.material is not None:
                slots[logical_slot] = value
        station.slots = slots
    for robot in projected.robots.values():
        hands = {}
        for slot, material in robot.hands.items():
            logical_slot = (slot + 1) // 2
            if material is not None and material.material_id not in representatives:
                material = None
            if logical_slot not in hands or material is not None:
                hands[logical_slot] = material
        robot.hands = hands
        if robot.position:
            robot.position, _ = logical_station_slot(problem, robot.position, 1)
    projected.index_positions()
    return projected


def _member_return_wafer(wafer, member_id, view, physical_state):
    """复制成员的收尾路线，恢复自身 PJob、原盒原槽及已经占用的真实手槽。"""
    retained = deepcopy(wafer)
    retained.mat_id = member_id
    retained.pjob_name = (view.get("physical_pjobs") or {}).get(str(member_id), wafer.pjob_name)
    if physical_state is not None:
        held = physical_state.Materials.get(member_id)
        if held is not None and held.CurrentModuleName in physical_state.robots:
            view.setdefault("singleton_robot_slots", {})[str(member_id)] = {"robot": held.CurrentModuleName, "slot": held.SlotID}
    material = next(row for row in view.get("physical_materials") or [] if row["ID"] == member_id)
    port = material.get("SrcPortName") or material.get("CurrentModuleName")
    for stage in (retained.stages[0], retained.stages[-1]):
        if stage.stage_type not in {"source", "sink"}:
            continue
        if str((view.get("physical_stations") or {}).get(stage.chamber, {}).get("Type", "")).lower() != "loadport":
            continue
        stage.select_chamber(port)
        stage.cands = [port]
        stage.slot = int(material.get("SlotID") or 1) - 1
    return retained


def split_partially_collected_pairs(problem, physical_state):
    """返回出口半对已取片的独立任务视图，不修改输入任务或物理现场。

    仅处理首成员已在 ATM、后成员仍在孪生出口锁的成品对。两片分别回原盒，
    不把尚未取出的成员投影成手持片，也不执行或保留未启动的旧动作。
    入站组对、PM 驻片及完整持对保持原协议。
    """
    view = problem.dual_view or {}
    groups = view.get("merged_ll") or {}
    if not groups:
        return problem
    locations = {mid: m.CurrentModuleName for mid, m in physical_state.Materials.items()}
    split_members = {}
    for wafer in problem.wafers:
        members = (view.get("pair_members") or {}).get(str(wafer.mat_id), ())
        if len(members) != 2 or locations.get(members[0]) not in physical_state.robots:
            continue
        station = locations.get(members[1])
        if any(stage.ll_type == "exit" and stage.out_robot == locations[members[0]]
               and groups[stage.chamber][-1] == station
               for stage in wafer.stages if len(groups.get(stage.chamber, ())) == 2):
            split_members[wafer.mat_id] = members
    if not split_members:
        return problem
    planned = copy(problem)
    planned.dual_view = deepcopy(view)
    planned.wafers = []
    for wafer in problem.wafers:
        members = split_members.get(wafer.mat_id)
        if members is None:
            planned.wafers.append(wafer)
            continue
        for member in members:
            tail = _member_return_wafer(wafer, member, planned.dual_view, physical_state)
            # 两个成品收尾已经不再访问 PM，不能各自占一个旧选腔相位锚点。
            tail.cycle_parallel_chamber = ""
            planned.wafers.append(tail)
    planned.dual_view["pair_members"] = {
        str(member): [member] if int(root) in split_members else members
        for root, members in view["pair_members"].items()
        for member in (members if int(root) in split_members else [root])
    }
    return planned


def retain_unreleased_pair_members(problem, released_ids, physical_state=None):
    """在删除已卸载物料前拆开其逻辑对片，原地保留未卸载成员。

    调用方负责依据权威现场决定 released_ids，并随后清理对应物理槽。
    新代表沿用原路线进度，但起终端口、槽号及 PJob 恢复成员自身归属。
    """
    view = problem.dual_view or {}
    pairs = view.get("pair_members") or {}
    for index, wafer in enumerate(problem.wafers):
        members = pairs.get(str(wafer.mat_id), [wafer.mat_id])
        remaining = [mid for mid in members if mid not in released_ids]
        if not remaining or len(remaining) == len(members):
            continue
        member_id = remaining[0]
        retained = _member_return_wafer(wafer, member_id, view, physical_state)
        # 保持原逻辑单元在压力流中的位置；追加新键会令后续补片批次错位。
        original_key = str(wafer.mat_id)
        replacement = {
            str(member_id) if key == original_key else key:
            remaining if key == original_key else value
            for key, value in pairs.items()
        }
        pairs.clear()
        pairs.update(replacement)
        problem.wafers[index] = retained
