"""把双腔逻辑排程展开为可回放的物理取放、校准及跨端口访问。"""
from __future__ import annotations
from copy import deepcopy
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence
from src.twins.pairing import (
    single_slot_aligners, _is_atmosphere_robot, _station_type, _trans_time, _DUAL_PM_TYPE,
    _LOAD_PORT_TYPE, _COOLER_TYPE,
)


from src.protocol import (
    PICK_MOVE, MULTI_PICK_MOVE, PLACE_MOVE, SWAP_MOVE, PRE_TRANS_MOVE, PREPARE_MOVE,
    COMPLETE_MOVE, PROCESS_MOVE, PRE_PREPARE_MOVE, TIME_TOLERANCE,
)
_SERIAL_PHYSICAL_MOVE = "_DualSerialPhysicalMove"


def _values(move: Mapping[str, Any], field: str) -> List[Any]:
    """把 Move 的标量或数组字段统一转成列表。"""
    value = move.get(field)
    if value is None:
        return []
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return list(value)
    return [value]


def _pair_materials(dual_view: Mapping[str, Any], material_ids: Iterable[Any]) -> List[Any]:
    """把逻辑物料 ID 列表展开为对应的物理晶圆 ID 列表。"""
    pairs = dual_view.get("pair_members") or {}
    source = list(material_ids)
    expanded: List[Any] = []
    index = 0
    while index < len(source):
        material_id = source[index]
        members = pairs.get(str(material_id), [material_id])
        # 导出和校验入口都可能调用本函数；已经是完整物理 pair 时保持幂等。
        expanded.extend(members)
        index += len(members) if members and source[index:index + len(members)] == list(members) else 1
    return expanded


def _physical_robot_slots(
    dual_view: Mapping[str, Any], robot_name: str, logical_slot: int
) -> List[int]:
    """返回一个逻辑手槽占用的两个物理 RobotSlot。"""
    pairs = (dual_view.get("robot_slot_pairs") or {}).get(robot_name) or []
    index = max(int(logical_slot), 1) - 1
    if index < len(pairs) and pairs[index]:
        return [int(value) for value in pairs[index]]
    first = index * 2 + 1
    return [first, first + 1]


def _material_source_slots(dual_view: Mapping[str, Any]) -> Dict[str, int]:
    """建立物理晶圆初始槽位索引，主要用于 LoadPort 的双片 Pick/Place。"""
    return {
        str(material.get("ID")): int(material.get("SlotID", 1) or 1)
        for material in dual_view.get("physical_materials") or []
        if isinstance(material, Mapping) and material.get("ID") is not None
    }


def _expanded_material_fields(move: Mapping[str, Any], dual_view: Mapping[str, Any]) -> Dict[str, Any]:
    """复制 Move，并展开所有可能携带物料 ID 的协议字段。"""
    expanded = dict(move)
    for field in ("MatIDList", "RecvMatList", "SendMatList"):
        if field in move:
            expanded[field] = _pair_materials(dual_view, _values(move, field))
    materials = _values(expanded, "MatIDList")
    for field in ("PJobName", "StepIDList"):
        values = _values(move, field)
        if len(values) == 1 and len(materials) > 1:
            expanded[field] = values * len(materials)
    if materials and dual_view.get("physical_pjobs"):
        expanded["PJobName"] = [dual_view["physical_pjobs"].get(str(mid), "") for mid in materials]
    return expanded


def _assigned_hands(hands, count):
    """奇数尾片使用一对手槽中的后一槽。"""
    return hands[-1:] if count == 1 else hands[:count]


def _logical_slot(move):
    for field in ("SlotList", "SrcSlotList", "DestSlotList"):
        if values := _values(move, field):
            return int(values[0])
    return 1


def _transfer_fields(kind):
    prefix = "Src" if kind == PICK_MOVE else "Dest"
    return prefix + "StationList", prefix + "SlotList"


def _paired_station_slots(
    dual_view: Mapping[str, Any], station_name: str, logical_slot: int,
    material_ids: Sequence[Any], source_slots: Mapping[str, int],
) -> List[int]:
    """把一个逻辑站点槽展开为两个物理槽位。"""
    station_type = _station_type(dual_view, station_name)
    if station_type == _LOAD_PORT_TYPE and material_ids:
        return [source_slots.get(str(material_id), logical_slot) for material_id in material_ids]
    if station_type in {_DUAL_PM_TYPE, _COOLER_TYPE}:
        first = (max(logical_slot, 1) - 1) * 2 + 1
        return [first, first + 1][:max(len(material_ids), 1)]
    return [logical_slot] * max(len(material_ids), 1)


def _bind_transfer(move, station, slots, hands):
    """统一物理取放的站点、站槽与手槽协议字段。"""
    station_field, slot_field = _transfer_fields(move["MoveType"])
    move[station_field] = list(station) if isinstance(station, (list, tuple)) else [station] * len(slots)
    move[slot_field], move["RobotSlotList"] = list(slots), list(hands)
    if move["MoveType"] == PICK_MOVE:
        move.pop("SlotList", None)
    return move


def _split_atmosphere_transfer(move, view, members, materials, hands, slots):
    """把大气手双片取放展开为一次转位连接的两个单片动作。"""
    kind = int(move["MoveType"])
    if min(len(members), len(materials), len(hands)) < 2:
        return [dict(move)]
    robot = str(move.get("Robot") or move.get("ModuleName") or "")
    config = (view.get("physical_robots") or {}).get(robot) or {}
    times = config.get("PickTime" if kind == PICK_MOVE else "PlaceTime") or {}
    first, second = members[:2]
    start = float(move.get("StartTime") or 0)
    end = float(move.get("EndTime") or start)
    pick_or_place = float(times.get(first, 0))
    travel = _trans_time(config, first, second)
    expected = pick_or_place + travel + float(times.get(second, 0))
    if expected > 0 and abs(expected - (end - start)) > TIME_TOLERANCE:
        scale = max(end - start, 0) / expected
        pick_or_place *= scale
        travel *= scale
    departure = start + pick_or_place
    arrival = departure + travel
    carried = int(kind == PLACE_MOVE)
    transfer = {"MoveType": PRE_TRANS_MOVE, "StartTime": departure, "EndTime": arrival,
                "ModuleName": robot, "Robot": robot, "MatIDList": [materials[carried]],
                "RobotSlotList": [hands[carried]], "SrcStationList": [first], "DestStationList": [second]}
    actions = []
    for index, (begin, finish) in enumerate(((start, departure), (arrival, end))):
        row = dict(move, StartTime=begin, EndTime=finish, MatIDList=[materials[index]],
                   RobotSlotList=[hands[index]])
        _bind_transfer(row, members[index], [slots[index]], [hands[index]])
        for field in ("PJobName", "StepIDList"):
            if values := _values(move, field):
                row[field] = [values[min(index, len(values) - 1)]]
        actions.append(row)
    return [actions[0], transfer, actions[1]]


def _move_station(move: Mapping[str, Any]) -> str:
    """返回站点动作或取放动作实际访问的站点名。"""
    move_type = int(move.get("MoveType", -1))
    field = {PICK_MOVE: "SrcStationList", PLACE_MOVE: "DestStationList"}.get(move_type, "StationList")
    values = _values(move, field)
    return str(values[0] if values else move.get("Station") or move.get("ModuleName") or "")


def _station_time(view, station, field, key):
    config = (view.get("physical_stations") or {}).get(station) or {}
    value = config.get(field) or 0.0
    if isinstance(value, Mapping):
        value = value.get(str(key), value.get(key, 0.0))
    try:
        return max(float(value or 0.0), 0.0)
    except (TypeError, ValueError):
        return 0.0


class _Visit:
    """在同一物理访问中连续安排动作。新插入的行由最终展开步骤分配 ID。"""

    def __init__(self, moves, start):
        self.moves = moves
        self.end = start

    def add(self, row, duration, *, keep_id=True):
        if not keep_id:
            row.pop("PreMoveID", None)
            row.pop("MoveID", None)
        row["StartTime"], self.end = self.end, self.end + duration
        row["EndTime"] = self.end
        row[_SERIAL_PHYSICAL_MOVE] = True
        self.moves.append(row)
        return row



def serialize_cross_port_visits(moves, view):
    """展开跨端口对片的 Prepare/Pick或Place/Complete，并传播新增时间。

    不修改输入。物理成员保留自己的 Job、槽号与端口，既有依赖 ID 映射到
    同一服务块中已完成的物理动作；新增事务由最终物理回放复核。
    """
    materials = {int(row['ID']): row for row in view.get('physical_materials') or []}
    cross = {int(root): members for root, members in (view.get('pair_members') or {}).items()
             if len(members) == 2 and all(mid in materials for mid in members)
             and len({materials[mid].get('SrcPortName', materials[mid].get('CurrentModuleName'))
                                          for mid in members}) == 2}
    if not cross:
        return [dict(move) for move in moves]
    ordered = sorted((deepcopy(move) for move in moves), key=lambda row: (row['StartTime'], row.get('MoveID', 0)))
    # 逻辑 Machine 可以提前打开尚未访问的 LP，但跨端口对片还会向该 LP
    # 插入更早的一次物理取放。将 LP 开门收敛到其关联取放前，避免后一次
    # 服务的开门跨过插入的前一次服务；不改变取放时刻或开门时长。
    prepares = {}
    for row in ordered:
        station = _move_station(row)
        if _station_type(view, station) != 'loadport':
            continue
        key = (station, tuple(row.get('MatIDList') or []))
        if row.get('MoveType') == PREPARE_MOVE:
            prepares[key] = row
        elif row.get('MoveType') in (PICK_MOVE, PLACE_MOVE):
            prepare = prepares.pop(key, None)
            if prepare is not None:
                duration = prepare['EndTime'] - prepare['StartTime']
                start = max(prepare['StartTime'], row['StartTime'] - duration)
                prepare['StartTime'], prepare['EndTime'] = start, start + duration
    ordered.sort(key=lambda row: (row['StartTime'], row.get('MoveID', 0)))
    blocks = []
    for index, action in enumerate(ordered):
        ids = action.get('MatIDList') or []
        if action.get('MoveType') not in (0, 1) or len(ids) != 1 or ids[0] not in cross:
            continue
        station = _move_station(action)
        if _station_type(view, station) != 'loadport':
            continue
        prepare = next((row for row in reversed(ordered[:index])
                        if row.get('MoveType') == 6 and _move_station(row) == station
                        and row.get('MatIDList') == ids), None)
        complete = next((row for row in ordered[index + 1:]
                         if row.get('MoveType') == 7 and _move_station(row) == station
                         and row.get('MatIDList') == ids), None)
        if prepare is None or complete is None:
            raise ValueError('跨 LP 对片缺少完整 Prepare/Transfer/Complete 服务块')
        blocks.append((prepare, action, complete))
    for prepare, action, complete in blocks:
        members = cross[action['MatIDList'][0]]
        ports = [materials[mid].get('SrcPortName', materials[mid].get('CurrentModuleName')) for mid in members]
        robot = action['Robot']
        config = view['physical_robots'][robot]
        hands = _physical_robot_slots(view, robot, action['RobotSlotList'][0])
        old_end = action['EndTime']
        inserted = []
        visit = _Visit(inserted, prepare['StartTime'])

        def append_transfer(source, destination, carried):
            """补充带真实持片集合的跨端口转位，并推进块内时刻。"""
            duration = _trans_time(config, source, destination, 1 if carried else 0)
            row = {'MoveType': 5, 'ModuleName': robot, 'Robot': robot,
                   'SrcStationList': [source], 'DestStationList': [destination],
                   'RobotSlotList': [hands[members.index(mid)] for mid in carried] or hands,
                   'MatIDList': list(carried)}
            visit.add(row, duration)

        for member_index, (mid, port) in enumerate(zip(members, ports)):
            if member_index:
                carried = members[:1] if action['MoveType'] == 0 else members[1:]
                append_transfer(ports[0], ports[1], carried)
            for template in (prepare, action, complete):
                row = deepcopy(template)
                # 既有入站服务依赖只保留在第一成员上；第二成员由串行资源顺序连接。
                kind = row['MoveType']
                slot = int(materials[mid].get('SlotID') or 1)
                row['MatIDList'] = [mid]
                row['PJobName'] = [view['physical_pjobs'][str(mid)]]
                if kind in (0, 1):
                    _bind_transfer(row, port, [slot], [hands[member_index]])
                    if kind == PLACE_MOVE:
                        row['SlotList'] = [slot]
                    duration = float(config['PickTime' if kind == 0 else 'PlaceTime'][port])
                else:
                    row['ModuleName'] = row['Station'] = port
                    row['SlotList'] = [slot]
                    prefix = 'Pick' if action['MoveType'] == 0 else 'Place'
                    field = prefix + ('PrepareTime' if kind == 6 else 'CompleteTime')
                    duration = float(view['physical_stations'][port].get(field, {}).get(robot, 0))
                visit.add(row, duration, keep_id=not member_index)
        append_transfer(ports[1], ports[0], members if action['MoveType'] == 0 else [])
        extra = visit.end - old_end
        consumed = {id(row) for row in (prepare, action, complete)}
        for row in ordered:
            if id(row) not in consumed and row['StartTime'] >= old_end - 1e-7:
                row['StartTime'] += extra
                row['EndTime'] += extra
        ordered = [row for row in ordered if id(row) not in consumed] + inserted
    return sorted(ordered, key=lambda row: (round(row['StartTime'], 8), row.get('MoveID', 0)))


def _insert_bypassed_serial_aligners(
    moves: Sequence[Mapping[str, Any]], dual_view: Mapping[str, Any],
) -> List[Dict[str, Any]]:
    """在 LoadPort→LoadLock 的 ATM 转位中恢复被逻辑层绕过的 Aligner。"""
    pair_aligners = dual_view.get("pair_aligners") or {}
    if not pair_aligners:
        return [dict(move) for move in moves]
    result: List[Dict[str, Any]] = []
    delay = 0.0
    for raw_move in sorted(moves, key=lambda move: (
        float(move.get("StartTime") or 0.0),
        int(move.get("MoveID") or 0),
    )):
        move = dict(raw_move)
        raw_start = float(move.get("StartTime") or 0.0)
        raw_end = float(move.get("EndTime") or raw_start)
        move["StartTime"] = raw_start + delay
        move["EndTime"] = raw_end + delay
        logical_materials = _values(raw_move, "MatIDList")
        root = str(logical_materials[0]) if logical_materials else ""
        aligner_name = str(pair_aligners.get(root) or "")
        aligner_steps = list((dual_view.get("pair_aligner_steps") or {}).get(root) or [])
        robot_name = str(raw_move.get("Robot") or "")
        sources = _values(raw_move, "SrcStationList")
        destinations = _values(raw_move, "DestStationList")
        is_entry_transfer = (
            int(raw_move.get("MoveType", -1)) == PRE_TRANS_MOVE
            and aligner_name
            and robot_name
            and _is_atmosphere_robot(dual_view, robot_name)
            and sources
            and destinations
            and _station_type(dual_view, str(sources[0])) == _LOAD_PORT_TYPE
            and str(destinations[0]) in (dual_view.get("merged_ll") or {})
        )
        if not is_entry_transfer:
            result.append(move)
            continue
        physical_materials = _pair_materials(dual_view, logical_materials)
        logical_hand = int((_values(raw_move, "RobotSlotList") or [1])[0])
        hands = _physical_robot_slots(dual_view, robot_name, logical_hand)
        assigned_hands = _assigned_hands(hands, len(physical_materials))
        physical_robot = (dual_view.get("physical_robots") or {}).get(robot_name) or {}
        source_name = str(sources[0])
        target_members = list((dual_view.get("merged_ll") or {}).get(str(destinations[0])) or [])
        target_name = target_members[0] if target_members else str(destinations[0])
        visit = _Visit(result, raw_start + delay)

        def transfer(source, target, *, keep_id):
            row = _expanded_material_fields(raw_move, dual_view)
            row.update(SrcStationList=[source], DestStationList=[target], RobotSlotList=assigned_hands)
            return visit.add(row, _trans_time(physical_robot, source, target), keep_id=keep_id)

        inbound = transfer(source_name, aligner_name, keep_id=False)
        pjobs = _values(inbound, "PJobName")
        for member_index, material_id in enumerate(physical_materials):
            common = dict(Station=aligner_name, ModuleName=aligner_name, SlotList=[1], MatIDList=[material_id],
                          PJobName=pjobs[member_index:member_index + 1] or pjobs[-1:])
            for kind, prefix in ((PLACE_MOVE, "Place"), (PICK_MOVE, "Pick")):
                def door_time(suffix):
                    return _station_time(dual_view, aligner_name, prefix + suffix, robot_name)

                visit.add(dict(common, MoveType=PREPARE_MOVE, RelatedActionType=int(kind == PICK_MOVE),
                               RelatedRobotType=0), door_time("PrepareTime"))
                row = dict(common, MoveType=kind, ModuleName=robot_name, Robot=robot_name,
                           RobotSlotList=[assigned_hands[member_index]])
                _bind_transfer(row, aligner_name, [1], [assigned_hands[member_index]])
                if aligner_steps:
                    row["StepIDList"] = [int(aligner_steps[min(int(kind == PICK_MOVE), len(aligner_steps) - 1)])]
                visit.add(row, float((physical_robot.get(prefix + "Time") or {}).get(aligner_name, 0.0)))
                visit.add(dict(common, MoveType=COMPLETE_MOVE), door_time("CompleteTime"))
                if kind == PLACE_MOVE:
                    visit.add(dict(common, MoveType=PROCESS_MOVE, ProcessRecipe=""),
                              _station_time(dual_view, aligner_name, "AlignmentTime", 1))

        transfer(aligner_name, target_name, keep_id=True)
        delay += max(visit.end - (raw_start + delay) - (raw_end - raw_start), 0.0)
    return result


def expand_dual_moves(
    moves: Sequence[Mapping[str, Any]],
    dual_view: Optional[Mapping[str, Any]],
    initial_positions: Optional[Mapping[str, str]] = None,
) -> List[dict]:
    """把求解器的成对 MoveList 还原为可执行的两片物理 MoveList。

    LA/LB 的门和抽充气分别作用于两个真实腔；大气手的取放严格拆成
    ``pick/place → PreTrans → pick/place``。PM、LoadPort 和真空双槽动作保留为
    一条原子多片 Move，并显式给出两片物料、两个站点槽和两个 RobotSlot。

    ``initial_positions`` 给出重算段开始时各机器人的真实停靠站（物理成员名），
    用于修正展开后转位动作的起点；缺省时按设备配置的 ``SlotAtStation`` 推断。
    """
    def normalize_pick(move, kind):
        if kind in (PICK_MOVE, MULTI_PICK_MOVE):
            move.pop("SlotList", None)
        return move

    if not dual_view:
        return [normalize_pick(dict(move), move.get("MoveType")) for move in moves]
    merged_groups = dual_view.get("merged_ll") or {}
    cooler_names = set(map(str, dual_view.get("cooler_names") or []))
    source_slots = _material_source_slots(dual_view)
    expanded_rows: List[Dict[str, Any]] = []

    prepared_moves = serialize_cross_port_visits(moves, dual_view)
    prepared_moves = _insert_bypassed_serial_aligners(prepared_moves, dual_view)
    # 编译器已将全部单槽 Aligner 从逻辑 Route 裁掉。上一步生成的逐片访问
    # 就是物理动作，只需统一同刻边界，避免浮点尾差改变稳定排序。
    has_serial_aligner = bool(single_slot_aligners(dual_view.get("physical_stations") or {}))
    prepared_moves.sort(key=lambda row: float(row.get("StartTime") or 0))
    if has_serial_aligner:
        for row in prepared_moves:
            start = float(row.get("StartTime") or 0)
            end = float(row.get("EndTime") or start)
            row["StartTime"] = round(start, 9)
            row["EndTime"] = round(start + max(end - start, 0), 9)
    for raw_move in prepared_moves:
        if raw_move.get(_SERIAL_PHYSICAL_MOVE):
            physical = dict(raw_move)
            physical.pop(_SERIAL_PHYSICAL_MOVE, None)
            expanded_rows.append(normalize_pick(physical, int(physical.get("MoveType", -1))))
            continue
        move = _expanded_material_fields(raw_move, dual_view)
        move_type = int(move.get("MoveType", -1))
        station = str(raw_move.get("Station") or raw_move.get("ModuleName") or "")
        if (move_type == PROCESS_MOVE and move.get("MatIDList") and not move.get("CleanTaskName")
                and _station_type(dual_view, station) == _DUAL_PM_TYPE
                and abs(float(move.get("EndTime") or 0) - float(move.get("StartTime") or 0)) <= TIME_TOLERANCE):
            # 平台对空配方/零时长产品工序在下一次 Pick 时即时补齐完成态。
            # 若把逻辑零时长 Process 展成双物理槽的同刻 ProcessMove，事件
            # 回放会在同一时间桶重复完成该动作，并把第二槽误判为无待加工片。
            # 空腔及 Dummy 清洗必须保留显式 ProcessMove，不能走此省略路径。
            continue
        normalize_pick(move, move_type)
        robot_name = str(move.get("Robot") or (move.get("ModuleName") if move_type in {PICK_MOVE, PLACE_MOVE, SWAP_MOVE, PRE_TRANS_MOVE} else "") or "")
        logical_robot_slot = int((_values(raw_move, "RobotSlotList") or [1])[0])
        robot_slots = _physical_robot_slots(dual_view, robot_name, logical_robot_slot) if robot_name else []
        material_ids = _values(move, "MatIDList")
        # 奇数尾片固定使用该逻辑手槽对应的后一物理槽。VAC 的后一槽与
        # LALB/LCLD 的后一成员（LB/LD）精确对准；同一片后续动作也必须
        # 保持该物理手槽，不能在展开过程中无故切回前一槽。
        assigned_robot_slots = _assigned_hands(robot_slots, len(material_ids))
        # 逐片回盒重算产生的收尾单片沿用现场手槽，不能套用新尾片的后一槽惯例。
        if len(material_ids) == 1:
            held_slot = (dual_view.get("singleton_robot_slots") or {}).get(str(material_ids[0]))
            if held_slot and held_slot["robot"] == robot_name and held_slot["slot"] in robot_slots:
                assigned_robot_slots = [held_slot["slot"]]
        logical_slot = _logical_slot(raw_move)
        is_transfer = move_type in {PICK_MOVE, PLACE_MOVE}
        station_field, slot_field = _transfer_fields(move_type)
        station_values = (_values(raw_move, station_field) if is_transfer else
                          _values(raw_move, "SrcStationList") or _values(raw_move, "DestStationList"))
        station_name = str(station_values[0] if station_values else
                           raw_move.get("Station") or raw_move.get("ModuleName") or "")

        if station_name in merged_groups and move_type in {PREPARE_MOVE, COMPLETE_MOVE, PRE_PREPARE_MOVE}:
            members = merged_groups[station_name]
            for index, member in enumerate(members):
                physical = dict(move)
                physical["ModuleName"] = member
                physical["Station"] = member
                # 一次满批切压可以包含多个逻辑 pair；按原始行逐一分配，
                # 不能只截取展开列表的前两片或把两层都写成首槽。
                physical["MatIDList"] = []
                physical["SlotList"] = []
                for field in ("PJobName", "StepIDList"):
                    if field in raw_move:
                        physical[field] = []
                for row, material_id in enumerate(_values(raw_move, "MatIDList")):
                    pair = _pair_materials(dual_view, [material_id])
                    pair_index = index if len(pair) > 1 else (0 if index == len(members) - 1 else -1)
                    if not 0 <= pair_index < len(pair):
                        continue
                    physical["MatIDList"].append(pair[pair_index])
                    slots = _values(raw_move, "SlotList")
                    physical["SlotList"].append(slots[row] if row < len(slots) else logical_slot)
                    for field in ("PJobName", "StepIDList"):
                        values = _values(raw_move, field)
                        if values:
                            value = values[row] if row < len(values) else values[0]
                            if field == "PJobName":
                                value = (dual_view.get("physical_pjobs") or {}).get(str(pair[pair_index]), value)
                            physical[field].append(value)
                if not physical["SlotList"]:
                    physical["SlotList"] = [logical_slot]
                expanded_rows.append(physical)
            continue

        if is_transfer and station_name in merged_groups:
            members = list(merged_groups[station_name])
            if len(material_ids) < 2:
                _bind_transfer(move, members[-1], [logical_slot], assigned_robot_slots)
                if _is_atmosphere_robot(dual_view, robot_name):
                    robot = (dual_view.get("physical_robots") or {}).get(robot_name) or {}
                    start = float(move.get("StartTime") or 0.0)
                    # 尾片只访问后一成员；放片前带片转位，取片前空载转位。
                    placing = move_type == PLACE_MOVE
                    arrival = start + _trans_time(robot, members[0], members[-1], trans_type=int(placing))
                    action_time = robot.get("PlaceTime" if placing else "PickTime") or {}
                    move["StartTime"] = arrival
                    move["EndTime"] = arrival + float(action_time.get(members[-1], 0.0))
                    expanded_rows.append({
                        "MoveType": PRE_TRANS_MOVE, "StartTime": start, "EndTime": arrival,
                        "ModuleName": robot_name, "Robot": robot_name,
                        "MatIDList": list(material_ids) if placing else [],
                        "RobotSlotList": assigned_robot_slots,
                        "SrcStationList": [members[0]], "DestStationList": [members[-1]],
                    })
                expanded_rows.append(move)
                continue
            if _is_atmosphere_robot(dual_view, robot_name):
                expanded_rows.extend(_split_atmosphere_transfer(
                    move, dual_view, members, material_ids, robot_slots, [logical_slot] * 2))
            else:
                _bind_transfer(move, members, [logical_slot] * len(members), robot_slots[:len(members)])
                expanded_rows.append(move)
            continue

        if is_transfer and station_name in cooler_names and _is_atmosphere_robot(dual_view, robot_name):
            first = (logical_slot - 1) * 2 + 1
            actions = _split_atmosphere_transfer(move, dual_view, [station_name] * 2,
                                                 material_ids, robot_slots, [first, first + 1])
            actions[0][slot_field] = [first]
            expanded_rows.extend(actions)
            continue

        if move_type == SWAP_MOVE:
            station_values = _values(raw_move, "StationList")
            logical_station = str(station_values[0]) if station_values else station_name
            counts = {side: len(_values(move, side + "MatList")) for side in ("Recv", "Send")}
            receive_count, send_count = counts["Recv"], counts["Send"]
            pair_count = max(1, receive_count, send_count)
            stations = merged_groups.get(logical_station, [logical_station] * pair_count)
            tail = logical_station in merged_groups and min(counts.values()) == 1
            move["StationList"] = (list(reversed(stations)) if tail else list(stations))[:pair_count]
            for side, station_field in (("Recv", "StnSendSlotList"), ("Send", "StnRecvSlotList")):
                material_field, hand_field, step_field = (side + key for key in ("MatList", "SlotList", "MatStepIDList"))
                hand = int((_values(raw_move, hand_field) or [1])[0])
                slot = int((_values(raw_move, station_field) or [logical_slot])[0])
                ids = _values(move, material_field)
                move[hand_field] = _assigned_hands(_physical_robot_slots(dual_view, robot_name, hand), len(ids))
                move[station_field] = _paired_station_slots(dual_view, logical_station, slot, ids, source_slots)
                steps = _values(raw_move, step_field)
                if len(steps) == 1:
                    move[step_field] = steps * len(ids)
                if tail and len(ids) == 2:
                    for field in (material_field, hand_field, step_field, station_field):
                        if field in move:
                            move[field] = list(reversed(move[field]))
            for field in ("PJobName", "StepIDList"):
                if field == "PJobName" and dual_view.get("physical_pjobs"):
                    continue
                values = _values(raw_move, field)
                if len(values) == 2:
                    move[field] = [values[0]] * receive_count + [values[1]] * send_count
            if tail:
                move["MatIDList"] = move["RecvMatList"] + move["SendMatList"]
            move["SlotList"] = move["StnSendSlotList"] + move["StnRecvSlotList"]
            expanded_rows.append(move)
            continue

        if material_ids and move_type in {PICK_MOVE, PLACE_MOVE}:
            _bind_transfer(move, station_name, [logical_slot] * len(material_ids), assigned_robot_slots)
        if material_ids and move_type in {PICK_MOVE, PLACE_MOVE, PROCESS_MOVE, PREPARE_MOVE,
                                         COMPLETE_MOVE, PRE_PREPARE_MOVE}:
            field = slot_field if is_transfer else "SlotList"
            move[field] = _paired_station_slots(dual_view, station_name, logical_slot, material_ids, source_slots)

        if move_type == PRE_TRANS_MOVE:
            for field in ("SrcStationList", "DestStationList"):
                names = _values(move, field)
                if names and str(names[0]) in merged_groups:
                    members = list(merged_groups[str(names[0])])
                    is_atmosphere = _is_atmosphere_robot(dual_view, robot_name)
                    if field == "SrcStationList" and not is_atmosphere:
                        # 真空手双槽臂在孪生 LL 对（LALB/LCLD）上同时对准两个成员：
                        # Src 必须按 RobotSlot 展开（槽1→成员0、槽2→成员1），否则
                        # MoveStateSim 的 RequirePreTransSource 会逐槽比对并误报
                        # ROBOT.PRETRANS_SOURCE。尾片单槽时取后一成员（与 Pick 展开
                        # members[-1] 口径一致）。
                        move[field] = members if len(assigned_robot_slots) >= 2 else [members[-1]]
                    else:
                        move[field] = [members[0] if is_atmosphere else members[-1]]
            if material_ids:
                move["RobotSlotList"] = assigned_robot_slots
        expanded_rows.append(move)

    expanded_rows.sort(key=lambda move: float(move.get("StartTime") or 0))
    _normalize_robot_positions(expanded_rows, dual_view, initial_positions)
    old_to_new: Dict[int, List[int]] = {}
    for move_id, move in enumerate(expanded_rows, start=1):
        old_id = move.get("MoveID")
        move["MoveID"] = move_id
        if isinstance(old_id, int):
            old_to_new.setdefault(old_id, []).append(move_id)
    for move in expanded_rows:
        predecessors: List[int] = []
        for old_id in _values(move, "PreMoveID"):
            predecessors.extend(old_to_new.get(int(old_id), []))
        if "PreMoveID" in move:
            move["PreMoveID"] = predecessors
    return expanded_rows


def _arm_slot_stations(arm: Mapping[str, Any], station_or_group: str) -> Dict[int, str]:
    """按 SlotsStationMap 解析给定朝向（组键或成员站名）下每个 SlotID 指向的站。

    ``SlotAtStation`` 可能是组键（``PM1``/``LALB``）或成员站名（``LB``）：组键直接按
    组投影；站名反查包含它的组后再按槽投影（槽1→LA、槽2→LB）。
    """
    slotmap = arm.get("SlotsStationMap") or {}
    if not isinstance(slotmap, Mapping) or not slotmap or not station_or_group:
        return {}
    per_slot = slotmap.get(station_or_group)
    if station_or_group not in slotmap:
        per_slot = next((group for group in slotmap.values() if isinstance(group, Mapping)
                         and any(str((entry or {}).get("Key") or "") == station_or_group
                                 for values in group.values() for entry in values or [])), None)
    if not per_slot:
        return {}
    result: Dict[int, str] = {}
    for slot_id in arm.get("SlotIDs") or []:
        kvs = per_slot.get(str(slot_id)) or per_slot.get(slot_id)
        if kvs:
            result[int(slot_id)] = str((kvs[0] or {}).get("Key") or "")
    return result


def _normalize_robot_positions(
    expanded_rows: Sequence[Dict[str, Any]],
    dual_view: Mapping[str, Any],
    initial_positions: Optional[Mapping[str, str]] = None,
) -> None:
    """按物理动作顺序修正 Twins 展开后 Robot 的真实起点。

    逻辑 LALB 不记录 Robot 当前停在 LA 还是 LB；连续 pair/尾片操作因此可能让
    后一条逻辑 PreTrans 带上错误成员名。这里仅把转位的 SrcStationList 改为前一
    条真实动作落点，不改目标或动作顺序。修正后若成为配置时长为零的原地
    大气手转位，将起点推到原结束时刻，保留后继动作时间与依赖。

    展开段的起点位置默认按设备 ``SlotAtStation`` 推断（首排与完整计划适用）；
    重算段只包含本代新动作、不含历史，必须由调用方传入机器人真实停靠站，
    否则段内第一条转位会被错误地改成出厂默认位置。
    """
    configs = dual_view.get("physical_robots") or {}
    slot_positions = {}
    representative = {}

    def orient(robot, position=None, extra_slots=()):
        arms = (configs.get(robot) or {}).get("ArmInfo") or {}
        arms = [arm for arm in arms.values() if isinstance(arm, Mapping)] if isinstance(arms, Mapping) else []
        by_slot = slot_positions.setdefault(robot, {})
        resolved = {}
        for arm in arms:
            resolved.update(_arm_slot_stations(arm, position or str(arm.get("SlotAtStation") or "")))
        if resolved:
            by_slot.update(resolved)
        elif position:
            by_slot.update(dict.fromkeys(set(by_slot).union(map(int, extra_slots)), position))
        else:
            for arm in arms:
                if station := arm.get("SlotAtStation"):
                    by_slot.update(dict.fromkeys(map(int, arm.get("SlotIDs") or []), str(station)))
        if position:
            representative[robot] = position
        elif by_slot and len(set(by_slot.values())) == 1:
            representative[robot] = next(iter(by_slot.values()))

    for robot in configs:
        orient(robot)
    for robot, position in (initial_positions or {}).items():
        if position:
            orient(str(robot), str(position))

    # 各机器人的停靠朝向独立演进；按机器人分组也让前瞻两步无需扫描整份计划。
    queues = {}
    station_fields = {PICK_MOVE: "SrcStationList", PLACE_MOVE: "DestStationList", SWAP_MOVE: "StationList"}
    for move in expanded_rows:
        kind = int(move.get("MoveType", -1))
        robot = str(move.get("Robot") or move.get("ModuleName") or "")
        if robot and (kind in station_fields or kind == PRE_TRANS_MOVE):
            queues.setdefault(robot, []).append(move)
    for robot, queue in queues.items():
        by_slot = slot_positions.setdefault(robot, {})
        atmosphere = _is_atmosphere_robot(dual_view, robot)
        for index, move in enumerate(queue):
            kind = int(move["MoveType"])
            position = representative.get(robot)
            if kind == PICK_MOVE and position and index + 2 < len(queue):
                first = _values(move, "SrcStationList")
                middle, last = queue[index + 1:index + 3]
                final = _values(last, "SrcStationList")
                if (first and str(first[0]) != position and final and str(final[0]) == position
                        and int(middle.get("MoveType", -1)) == PRE_TRANS_MOVE
                        and int(last.get("MoveType", -1)) == PICK_MOVE):
                    for field in ("SrcStationList", "SrcSlotList", "MatIDList", "RobotSlotList", "PJobName", "StepIDList"):
                        move[field], last[field] = last.get(field), move.get(field)
                    middle["SrcStationList"], middle["DestStationList"] = middle.get("DestStationList"), middle.get("SrcStationList")
                    for field in ("MatIDList", "RobotSlotList"):
                        middle[field] = list(_values(move, field))

            hands = _values(move, "RobotSlotList")
            if kind != PRE_TRANS_MOVE:
                stations = _values(move, station_fields[kind])
                by_slot.update((int(hand), str(station)) for hand, station in zip(hands, stations) if station)
                if stations:
                    representative[robot] = str(stations[-1])
                continue
            active_hands = hands or sorted(by_slot)
            if atmosphere:
                if robot in representative:
                    move["SrcStationList"] = [representative[robot]]
            else:
                sources = [by_slot[int(hand)] for hand in active_hands if by_slot.get(int(hand))]
                if sources:
                    move["SrcStationList"] = sources
            sources = _values(move, "SrcStationList")
            destinations = _values(move, "DestStationList")
            if atmosphere and sources and destinations and len(set(map(str, sources + destinations))) == 1:
                loaded = int(bool(_values(move, "MatIDList")))
                duration = _trans_time(configs.get(robot) or {}, str(sources[0]), str(destinations[0]),
                                       int(move.get("TransType", loaded)))
                if duration == 0:
                    move["StartTime"] = move["EndTime"]
            if destinations:
                orient(robot, str(destinations[-1]), active_hands)
