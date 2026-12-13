"""按执行通知更新物料、门、压力和资源释放时间。

开始通知登记资源占用，完成通知落地物料、门和压力状态；不校验调度输出。
"""
from __future__ import annotations
from copy import copy, deepcopy
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from src.model import Problem
from src.machine.state import (
    PROCESSING_IN_PROCESS, ATMOSPHERE, VACUUM, DoorState, LoadLockState, MachineState,
    MaterialState, RobotState, SlotPhase, StationState, normalize_environment,
    is_doorless_station, is_inventory_station,
)
from src.protocol import (
    RELATED_ACTION_PICK, RELATED_ACTION_PLACE, RELATED_ACTION_SWAP, RELATED_ROBOT_ATMOSPHERE,
    RELATED_ROBOT_VACUUM, FIRST_SLOT_ID, TIME_TOLERANCE,
    COMPLETE_MOVE, PICK_MOVE, PLACE_MOVE, PREPARE_MOVE, PRE_PREPARE_MOVE, PRE_TRANS_MOVE,
    PROCESS_MOVE, SWAP_MOVE, as_list, first, num, sort_key, station_name,
)


# 开门衔接的搬运动作及其站点、槽位字段。
_ACCESS = {
    PICK_MOVE: (RELATED_ACTION_PICK, "SrcStationList", "SrcSlotList"),
    PLACE_MOVE: (RELATED_ACTION_PLACE, "DestStationList", "DestSlotList"),
    SWAP_MOVE: (RELATED_ACTION_SWAP, "StationList", "StnSendSlotList"),
}


@dataclass
class _RunningMove:
    move: dict
    complete: Callable[[], None]
    reservations: list[tuple[Any, str]]


_MoveLookup = dict[tuple[int, str], Mapping[str, Any]]


def _time_bucket(value: float) -> int:
    """把时间量化到匹配容差网格。"""
    return int(round(float(value) / TIME_TOLERANCE))


def _build_move_lookup(moves: Sequence[Mapping[str, Any]]) -> _MoveLookup:
    """预索引开门可能关联的 pick/place/swap，避免逐开门扫描整个 MoveList。"""
    related: Dict[Tuple[int, str], Mapping[str, Any]] = {}
    for move in moves:
        start_time = num(move.get("StartTime"))
        kind = move.get("MoveType")
        if start_time is None or kind not in _ACCESS:
            continue
        _, field, _ = _ACCESS[kind]
        stations = as_list(move, field) if kind == SWAP_MOVE else [_first_text(move, field)]
        bucket = _time_bucket(start_time)
        for station in stations:
            if station:
                related.setdefault((bucket, str(station)), move)
    return related


class MoveStateReplay:
    """接收外部 Move 开始/结束通知并维护实时设备状态。

    ``MoveState`` 兼容接口枚举值 ``0=Running``、``1=Done``、``2=Aborted``，也接受
    对应英文字符串。开始通知登记资源占用，结束通知才真正落地物料、门和环境状态。
    重算方可以读取 ``state`` 快照，并通过 ``running_move_ids`` 判断是否处于安全切点。
    """

    RUNNING = 0
    DONE = 1
    ABORTED = 2

    def __init__(
        self,
        task: Problem,
        moves: Sequence[Mapping[str, Any]],
        init_data: "Optional[Mapping[str, Any] | MachineState]" = None,
    ) -> None:
        """用当前计划和初始整机状态创建实时回放器。"""
        self.moves = [dict(move) for move in sorted(moves, key=sort_key)]
        self._move_lookup = _build_move_lookup(self.moves)
        self.state = MachineState.from_sources(task, init_data)
        self._moves_by_id = {m["MoveID"]: m for m in self.moves if isinstance(m.get("MoveID"), int)}
        self._running: dict[int, _RunningMove] = {}
        self._running_state_initialized = False
        self._executed: Dict[int, Dict[str, Any]] = {}

    @property
    def running_move_ids(self) -> frozenset[int]:
        """返回已经开始、尚未收到结束通知的 MoveID。"""
        return frozenset(self._running)

    @property
    def executed_moves(self) -> List[dict]:
        """返回按实际开始时间排序的已完成 Move，不暴露内部可变对象。"""
        return [dict(move) for move in sorted(self._executed.values(), key=sort_key)]

    @property
    def materialized_plan(self) -> List[dict]:
        """以实际完成记录覆盖原计划，返回当前段可拼接的 MoveList。"""
        return [dict(self._executed.get(int(m.get("MoveID", -1)), m)) for m in self.moves]

    def update_move_state(
        self,
        notification: Mapping[str, Any],
        *,
        snapshot: bool = True,
    ) -> Optional[MachineState]:
        """应用一条 Move 开始或结束通知并返回当前状态快照。

        通知至少包含 ``MoveID`` 和 ``MoveState``；开始通知可带 ``StartTime``，结束通知可带
        ``EndTime``。未提供的时间沿用计划值。Abort 无法从稳定状态安全回滚，因此明确报错并要求
        上层先执行设备恢复流程。
        """
        move_id = notification.get("MoveID")
        if not isinstance(move_id, int) or move_id not in self._moves_by_id:
            raise ValueError(f"未知 MoveID={move_id}")
        move_state = self._notification_state(notification)
        if move_state == self.RUNNING:
            self._start_notified_move(move_id, notification)
        elif move_state == self.DONE:
            self._finish_notified_move(move_id, notification)
        else:
            raise ValueError(f"MoveID={move_id} 已中止；请先完成设备恢复，再从稳定状态重算")
        if not self._running_state_initialized:
            self.state.RunningMoves = {}
            self._running_state_initialized = True
        if move_state == self.RUNNING:
            self.state.RunningMoves[move_id] = deepcopy(self._running[move_id].move)
        else:
            self.state.RunningMoves.pop(move_id, None)
        self.state.MoveStates.append(dict(notification))
        return self.state.clone() if snapshot else None

    @classmethod
    def _notification_state(cls, notification: Mapping[str, Any]) -> int:
        """把数字或字符串 MoveState 归一成接口枚举值。"""
        raw = notification.get("MoveState", notification.get("State"))
        if isinstance(raw, int) and raw in {cls.RUNNING, cls.DONE, cls.ABORTED}:
            return raw
        name = str(raw or "").strip().lower()
        states = {"running": cls.RUNNING, "start": cls.RUNNING, "done": cls.DONE, "finished": cls.DONE,
                  "end": cls.DONE, "aborted": cls.ABORTED, "abort": cls.ABORTED}
        if name not in states:
            raise ValueError(f"不支持 MoveState={raw}")
        return states[name]

    def _start_notified_move(
        self, move_id: int, notification: Mapping[str, Any]
    ) -> None:
        """按开始通知登记资源与完成回调。"""
        if move_id in self._running or move_id in self._executed:
            raise ValueError(f"MoveID={move_id} 收到重复开始通知")
        move = dict(self._moves_by_id[move_id])
        planned_start = float(num(move.get("StartTime")) or 0.0)
        planned_end = float(num(move.get("EndTime")) or planned_start)
        actual_start = num(notification.get("StartTime"))
        if actual_start is None:
            actual_start = planned_start
        if isinstance(notification.get("SrcStationList"), list):
            move["SrcStationList"] = list(notification["SrcStationList"])
        move["StartTime"] = actual_start
        end = move["EndTime"] = actual_start + max(0.0, planned_end - planned_start)
        reservations = []

        def reserve(owner, field, *, action=None):
            # 只有本动作真正改变的下界，才能在实际 Done 到来时被改写。
            if abs(getattr(owner, field) - end) > TIME_TOLERANCE:
                reservations.append((owner, field))
            setattr(owner, field, end)
            if action is not None:
                owner.busy_action = action

        complete = _START_HANDLERS[move["MoveType"]](self.state, move, reserve, self._move_lookup)
        self._running[move_id] = _RunningMove(move, complete, reservations)
        self.state.CurrentTime = max(self.state.CurrentTime, actual_start)

    def _finish_notified_move(self, move_id: int, notification: Mapping[str, Any]) -> None:
        """按结束通知只落地对应 Move 的状态更新。"""
        running = self._running.get(move_id)
        if running is None:
            raise ValueError(f"MoveID={move_id} 尚未开始，不能结束")
        move = running.move
        actual_end_value = num(notification.get("EndTime"))
        actual_end = float(move["EndTime"] if actual_end_value is None else actual_end_value)
        if actual_end + TIME_TOLERANCE < float(move["StartTime"]):
            raise ValueError(f"MoveID={move_id} 的 EndTime 早于 StartTime")
        planned_end = move["EndTime"]
        for owner, field_name in running.reservations:
            if abs(float(getattr(owner, field_name)) - planned_end) <= TIME_TOLERANCE:
                setattr(owner, field_name, actual_end)
        running.complete()
        move["EndTime"] = actual_end
        self._executed[move_id] = dict(move)
        del self._running[move_id]
        self.state.CurrentTime = max(self.state.CurrentTime, actual_end)


def _start_prepare(state, move, reserve, all_moves):
    """在开门完成时更新门状态。"""
    station = state.stations[station_name(move)]
    if isinstance(station, LoadLockState):
        related = _related_move(move, all_moves)
        action = move.get("RelatedActionType")
        if not isinstance(action, int) and related:
            action = _ACCESS[related["MoveType"]][0]
        expected = _required_environment(state, move, related)
        if station.environment != expected:
            _complete_omitted_zero_duration_preprepare(station, expected)
        station.last_environment_transition_was_empty = False
        if action == RELATED_ACTION_PICK:
            slot_id = _first_slot(move, "SlotList")
            if slot_id is None and related:
                slot_id = _first_slot(related, _ACCESS[related["MoveType"]][2])
            _complete_ready_loadlock_outbound_slots(station, (slot_id,))
        elif action == RELATED_ACTION_SWAP and related is not None:
            _complete_ready_loadlock_outbound_slots(
                station, tuple(as_list(related, "StnSendSlotList"))
            )
    else:
        _apply_omitted_zero_duration_process(state, station)
    reserve(station, "door_busy_until")
    return lambda: setattr(station, "door", DoorState.OPEN)


def _start_complete(state, move, reserve, _all_moves):
    """在关门完成时更新门和零时长工序。"""
    station = state.stations[station_name(move)]
    reserve(station, "door_busy_until")

    def complete() -> None:
        """关门完成后补齐可证明的零时长产品工序。"""
        station.door = DoorState.CLOSED
        _apply_omitted_zero_duration_process(state, station)

    return complete


def _integer_values(move: Mapping[str, Any], key: str) -> List[int]:
    """读取字段中的有效一基整数槽位列表。"""
    return [value for value in as_list(move, key) if isinstance(value, int) and value >= FIRST_SLOT_ID]


def _start_transport(state, move, reserve, _lookup):
    """开始时一次读取全部源片；Done 才将同一原子动作的成员转移到手槽或站点。"""
    pick = move["MoveType"] == PICK_MOVE
    side = "Src" if pick else "Dest"
    robot = _robot(state, move)
    stations = as_list(move, side + "StationList")
    slots = _integer_values(move, side + "SlotList")
    hands = _integer_values(move, "RobotSlotList")
    transfers = []
    for index in range(len(as_list(move, "MatIDList"))):
        station = state.stations[str(stations[0 if len(stations) == 1 else index])]
        slot, hand = station.slots[slots[index]], hands[index]
        material = slot.material if pick else robot.hands.get(hand)
        transfers.append((station, slots[index], hand, _material_with_move_metadata(material, move)))

    reserve(robot, "busy_until")
    for station, slot_id, _, _ in transfers:
        if not is_doorless_station(station.name):
            reserve(station, "transfer_busy_until")
        reserve(station.slots[slot_id], "busy_until", action="取片" if pick else "放片")

    def complete():
        for station, slot_id, hand, material in transfers:
            if pick:
                station.slots[slot_id].phase = SlotPhase.EMPTY
                state.place(robot.name, hand, material)
            else:
                phase = SlotPhase.COMPLETED if is_inventory_station(station) else SlotPhase.UNPROCESSED
                state.place(station.name, slot_id, material)
                station.slots[slot_id].phase = phase
                station.slots[slot_id].sync_process(station)
            robot.position = station.name
    return complete


def _start_pretrans(state, move, reserve, _all_moves):
    """登记空载或负载转位，并在结束时更新机器人指向。"""
    robot = _robot(state, move)
    destination = _first_text(move, "DestStationList")
    reserve(robot, "busy_until")
    return lambda: setattr(robot, "position", destination)


def _service_slots(station, move, material_ids):
    slots = _integer_values(move, "SlotList")
    if len(slots) == 1:
        slots *= len(material_ids)
    return [station.slots[slot] for slot, _ in zip(slots, material_ids)]


def _start_process(state, move, reserve, _all_moves):
    """登记加工或无片清洁，并在结束时写入槽位完成状态。"""
    station = state.stations[station_name(move)]
    material_ids = as_list(move, "MatIDList")
    if not material_ids:
        slot_id = _first_slot(move, "SlotList")
        slot = station.slots[slot_id]
        reserve(slot, "busy_until", action="清洁")
        def clean():
            slot.phase = SlotPhase.CLEANED
            state.place(station.name, slot_id, None)
        return clean
    slots = _service_slots(station, move, material_ids)
    for slot in slots:
        reserve(slot, "busy_until", action="加工")
    for mid in material_ids:
        if material := state.Materials.get(mid):
            material.ProcessingState = PROCESSING_IN_PROCESS

    def complete() -> None:
        for slot in slots:
            slot.phase = SlotPhase.COMPLETED
            slot.sync_process(station)

    return complete


def _start_preprepare(state, move, reserve, _all_moves):
    """登记 LoadLock 抽气或充气，并在结束时更新环境。"""
    station = state.stations[station_name(move)]
    last_state = _environment_state(station, move.get("LastState"))
    current_state = _environment_state(station, move.get("CurState"))
    if last_state in {ATMOSPHERE, VACUUM} and station.environment != last_state:
        _complete_omitted_zero_duration_preprepare(station, last_state)
    material_ids = [mid for mid in as_list(move, "MatIDList") if mid is not None]
    slots = _service_slots(station, move, material_ids)
    contents = [(slot.material.SlotID, slot.material) for slot in slots if slot.material is not None]
    for slot in slots:
        reserve(slot, "busy_until", action="抽充气")
    reserve(station, "environment_busy_until")

    def complete() -> None:
        station.environment = current_state
        station.last_environment_transition_was_empty = not material_ids
        for slot in slots:
            slot.phase = SlotPhase.COMPLETED
        for index, material in contents:
            state.place(station.name, index, material)

    return complete


def _start_swap(state, move, reserve, _lookup):
    """预约所有参与换片的槽位，保存两侧物料，完成通知再提交。"""
    robot = _robot(state, move)
    names = as_list(move, "StationList")
    multi = max(len(as_list(move, side + "MatList")) for side in ("Send", "Recv")) > 1
    if not multi:
        names = [next(str(name) for name in names if name)]
    stations = [state.stations[str(name)] for name in names]
    twin = frozenset(names) in {frozenset(("LA", "LB")), frozenset(("LC", "LD"))}

    def transfers(side, station_field):
        steps = as_list(move, side + "MatStepIDList")
        if multi:
            members = as_list(move, side + "MatList")
            slots = as_list(move, station_field)
            hands = as_list(move, side + "SlotList")
            pairs = zip(members, hands, slots)
        else:
            pairs = [(None, _first_slot(move, side + "SlotList"), _first_slot(move, station_field))]
        rows = []
        for i, (_, hand, slot_id) in enumerate(pairs):
            station = stations[i if twin else 0]
            slot = station.slots[int(slot_id)]
            hand = int(hand)
            material = slot.material if side == "Recv" else robot.hands.get(hand)
            rows.append((hand, station, int(slot_id), material, steps[i] if steps else None))
        return rows

    pick = transfers("Recv", "StnSendSlotList")
    place = transfers("Send", "StnRecvSlotList")
    reserve(robot, "busy_until")
    for station in stations:
        if not is_doorless_station(station.name):
            reserve(station, "transfer_busy_until")
    for _, station, index, _, _ in place + pick:
        reserve(station.slots[index], "busy_until", action="换片")

    def complete():
        def receive(row):
            hand, _, _, material, step = row
            state.place(robot.name, hand, _material_with_move_metadata(material, move, explicit_step_id=step))

        if multi:
            for row in pick:
                _, station, index, _, _ = row
                station.slots[index].phase = SlotPhase.EMPTY
                state.place(station.name, index, None)
                receive(row)
        for hand, station, index, material, step in place:
            if multi:
                state.place(robot.name, hand, None)
            slot = station.slots[index]
            slot.phase = SlotPhase.UNPROCESSED
            slot.sync_process(station)
            state.place(station.name, index, _material_with_move_metadata(material, move, explicit_step_id=step))
            slot.sync_process(station)
        if not multi:
            _, station, index, _, _ = pick[0]
            hand, target, dest, _, _ = place[0]
            if station is not target or index != dest:
                station.slots[index].phase = SlotPhase.EMPTY
                state.place(station.name, index, None)
            state.place(robot.name, hand, None)
            receive(pick[0])
        robot.position = stations[-1].name
    return complete


def _related_move(move: Mapping[str, Any], all_moves: _MoveLookup) -> Optional[Mapping[str, Any]]:
    """查找在开门结束时刻衔接、且访问同一站点的取放或换片动作。"""
    end_time = num(move.get("EndTime"))
    station = station_name(move)
    if end_time is None:
        return None
    bucket = _time_bucket(end_time)
    for neighbor in (bucket - 1, bucket, bucket + 1):
        candidate = all_moves.get((neighbor, station))
        if candidate and abs((candidate["StartTime"] or float("inf")) - end_time) <= TIME_TOLERANCE:
            return candidate
    return None


def _required_environment(
    state: MachineState, move: Mapping[str, Any], related: Optional[Mapping[str, Any]]
) -> Optional[str]:
    """解析 LoadLock 开门动作所需的大气或真空环境。"""
    robot = _robot(state, related) if related else None
    station = state.stations.get(station_name(move))
    if robot and isinstance(station, LoadLockState):
        configured = _environment_state(station, robot.name)
        if configured in {ATMOSPHERE, VACUUM}:
            return configured
    side = move.get("RelatedRobotType")
    if side == RELATED_ROBOT_ATMOSPHERE:
        return ATMOSPHERE
    if side == RELATED_ROBOT_VACUUM:
        return VACUUM
    if not robot:
        return None
    name = robot.name.upper()
    if "ATM" in name:
        return ATMOSPHERE
    if "VAC" in name or "VTR" in name:
        return VACUUM
    atmosphere = any(state.stations[s].station_type.lower() == "loadport" for s in robot.scope if s in state.stations)
    return ATMOSPHERE if atmosphere else VACUUM


def _environment_state(station: LoadLockState, value: Any) -> str:
    """按当前 LoadLock 配置把压力态或机器人侧标签统一成 ATM/VAC。"""
    # 回放优先使用设备为 ATMROBOT/VACROBOT 声明的局部压力侧。
    raw = str(value or "").strip().upper()
    if raw in {"ATMROBOT", "VACROBOT"}:
        configured = station.environment_aliases.get(raw)
        if configured in {ATMOSPHERE, VACUUM}:
            return configured
    return normalize_environment(station.environment_aliases, raw)



def _complete_omitted_zero_duration_preprepare(
    station: LoadLockState, target_environment: str
) -> bool:
    """补齐算法省略的、设备明确配置为零时长的压力转换。

    只有当前状态到目标状态的配置时长为零才允许补齐。其完成语义与真正的
    ``PrePrepareMove`` 相同：更新整腔压力态，并使腔内待服务晶圆可取。
    """
    duration = station.environment_transition_seconds.get((station.environment, target_environment))
    if duration is None or abs(float(duration)) > TIME_TOLERANCE:
        return False
    station.environment = target_environment
    station.last_environment_transition_was_empty = not station.occupied_count
    for slot in station.slots.values():
        if slot.material is not None and slot.phase is SlotPhase.UNPROCESSED:
            slot.phase = SlotPhase.COMPLETED
    return True




def _is_omitted_zero_duration_process(
    state: MachineState, station_name: str, material: MaterialState
) -> bool:
    """判断某片当前 Route Step 是否为可省略的零时长产品工艺。"""
    material_id = str(material.material_id)
    step_id = str(material.step_id or "")
    if step_id:
        return (material_id, step_id, station_name) in state.zero_duration_process_steps
    process_steps = state.process_steps_by_material_station.get((material_id, station_name), set())
    return bool(process_steps) and all((material_id, step, station_name) in state.zero_duration_process_steps
                                       for step in process_steps)



def _apply_omitted_zero_duration_process(state: MachineState, station: "StationState") -> None:
    """在开关门边界补齐已省略且可由路线证明的零时长产品工艺。"""
    kind = station.station_type.casefold()
    if kind != "multiprocesschamber" and ("process" not in kind or len(station.slots) <= 1):
        return
    unprocessed = [slot for slot in station.slots.values()
                   if slot.phase is SlotPhase.UNPROCESSED and slot.material is not None]
    if not all(_is_omitted_zero_duration_process(state, station.name, slot.material) for slot in unprocessed):
        return
    for slot in unprocessed:
        slot.phase = SlotPhase.COMPLETED
        slot.sync_process(station)


def _complete_ready_loadlock_outbound_slots(
    station: LoadLockState, slot_ids: Sequence[Optional[int]]
) -> None:
    """在已处于取片压力侧时完成无需环境转换的 LoadLock 出片槽位。

    LoadLock 没有独立的产品工艺。晶圆放入后若锁本来就处于该 Pick 所需
    压力侧，算法不会生成 Pump/Vent 或 ProcessMove；开门通知将该槽位转为
    完成态，不作用于普通 PM。
    """
    for slot_id in slot_ids:
        if not isinstance(slot_id, int):
            continue
        slot = station.slots.get(slot_id)
        if slot is not None and slot.phase is SlotPhase.UNPROCESSED:
            slot.phase = SlotPhase.COMPLETED


def _robot(state: MachineState, move: Mapping[str, Any]) -> "RobotState | str":
    return state.resolve_robot(str(move.get("Robot") or move.get("ModuleName") or ""))




def _material_with_move_metadata(
    material: MaterialState, move: Mapping[str, Any], *, explicit_step_id: Any = None
) -> MaterialState:
    """按 MatIDList 投影搬运后的归属/工步，并兼容旧版单值 StepID。

    只复制将被改写的物料记录和 Fields 顶层；Route 等嵌套输入元数据在一次
    回放内部只读。回放初态仍由 from_sources 深拷贝隔离，公开快照仍完整复制。
    """
    material_ids = as_list(move, "MatIDList")
    index = material_ids.index(material.material_id) if material.material_id in material_ids else 0
    jobs = as_list(move, "PJobName")
    pjob = str(jobs[index]) if index < len(jobs) and jobs[index] else material.pjob_name
    steps = as_list(move, "StepIDList")
    step_id = explicit_step_id
    if step_id is None:
        step_id = steps[index] if index < len(steps) else move.get("StepID")
    copied = copy(material)
    copied.Fields = dict(material.Fields)
    copied.pjob_name = pjob
    if step_id is not None:
        copied.StepID = step_id
        copied.StageIndex = None
    return copied


def _first_text(move: Mapping[str, Any], key: str) -> str:
    """读取列表字段的第一个字符串值。"""
    value = first(move, key)
    return str(value) if value is not None else ""


def _first_slot(move: Mapping[str, Any], key: str) -> Optional[int]:
    """读取列表字段中的第一个有效一基槽位。"""
    value = first(move, key)
    return value if isinstance(value, int) and value >= FIRST_SLOT_ID else None

_StartHandler = Callable[[MachineState, Mapping[str, Any], Callable[..., None], _MoveLookup], Callable[[], None]]
_START_HANDLERS: dict[int, _StartHandler] = {
    PREPARE_MOVE: _start_prepare, COMPLETE_MOVE: _start_complete,
    PICK_MOVE: _start_transport, PLACE_MOVE: _start_transport,
    PRE_TRANS_MOVE: _start_pretrans, PROCESS_MOVE: _start_process,
    PRE_PREPARE_MOVE: _start_preprepare, SWAP_MOVE: _start_swap,
}
