"""LoadLock 环境、压力批服务与规划投影。"""
from __future__ import annotations
from typing import Any
from src.machine.dispatch import _matching_specs
from src.model import Stage
from src.protocol import (
    COMPLETE_MOVE, PRE_PREPARE_MOVE, PROCESS_MOVE, MAX_ALGORITHM_PRESSURE_TRANSITION_WAFERS,
    RELATED_ROBOT_ATMOSPHERE, RELATED_ROBOT_VACUUM,
)
from src.machine.state import (
    ATMOSPHERE, VACUUM, DoorState, LoadLockState, MaterialState, SlotPhase,
    environment_side_labels, is_doorless_station, is_inventory_station, normalize_environment,
)


def _pressure_states(station, target, *, previous=None):
    atmosphere, vacuum = environment_side_labels(station.environment_aliases)
    labels = {ATMOSPHERE: atmosphere, VACUUM: vacuum}
    if previous is None:
        previous = ATMOSPHERE if target == VACUUM else VACUUM
    return {"LastState": labels.get(previous, previous), "CurState": labels.get(target, target)}


def _pending_in_lock(station, moves=(), *, exclude_slot=None):
    """按槽号返回尚未由本次预览服务的驻片。"""
    scheduled = {material for move in moves
                 if move.get("MoveType") == PRE_PREPARE_MOVE and move.get("Station") == station.name
                 for material in move.get("MatIDList") or ()}
    return [(slot_id, slot) for slot_id, slot in sorted(station.slots.items(), key=lambda item: int(item[0]))
            if slot_id != exclude_slot and slot.material is not None
            and slot.phase is SlotPhase.UNPROCESSED and slot.material.material_id not in scheduled]


class MachineLoadLock:
    """LoadLock 环境、压力批服务与规划投影。"""

    def _station_stage(self, material, station):
        wafer = self._wafer_by_material.get(material.material_id)
        return wafer.stages[self._stage_index(wafer, material, station.name)] if wafer else None

    def _pressure_duration(self, station, target):
        chamber = self.task.chambers.get(station.name)
        return float((chamber.vent_time if target == ATMOSPHERE else chamber.pump_time) or 0) if chamber else 0.0

    def _pressure_move(self, station, target, rows, start, end, move_id, *, empty_slot=None, include_jobs=False, previous=None):
        """从同一批 (槽位、物料、工序) 派生协议列，保持槽位和片号对齐。"""
        move = {
            "MoveType": PRE_PREPARE_MOVE, "MoveID": move_id, "StartTime": float(start), "EndTime": float(end),
            "ModuleName": station.name, "Station": station.name,
            "SlotList": [int(slot) for slot, _, _ in rows] or [empty_slot],
            "MatIDList": [m.material_id for _, m, _ in rows],
            **_pressure_states(station, target, previous=previous),
        }
        steps = [stage.step_id for _, _, stage in rows if stage is not None]
        if steps:
            move["StepIDList"] = steps
        if include_jobs:
            move["PJobName"] = [m.pjob_name for _, m, _ in rows]
        return move

    def _append_environment_setup(
        self,
        moves: list[dict],
        station: Any,
        robot_name: str,
        slot_id: int,
        cursor: float,
    ) -> float:
        """按机器人所在侧为 LoadLock 自动补空抽或空充。

        补出的压力转换不依赖来访机器人，从锁自身最早使能时刻（本代起点、
        门、传输、压力与全部槽位释放时刻的最大值）启动，与机器人转位、取放
        并行；返回值取传入游标与转换结束时刻的最大值，保证事务游标不倒退。
        当批量模式已经把 LoadLock 内物料停成 ``unprocessed`` 时，压力转换
        会携带全部待服务物料，使回放校验器与 Machine 投影同时把这些槽位
        标记为已完成；否则保持原有空抽/空充语义。
        """
        if not isinstance(station, LoadLockState):
            return cursor
        required = self._required_loadlock_environment(station, robot_name)
        if station.environment == required:
            return cursor
        service_cursor = max(self.current_time, station.ready_at, *(float(s.busy_until) for s in station.slots.values()))
        rows = [(i, slot.material, self._station_stage(slot.material, station))
                for i, slot in _pending_in_lock(station)]
        if station.door is DoorState.OPEN:
            close_duration = self._durations.door(robot_name, station.name, "pick_complete_time")
            moves.append(dict(MoveType=COMPLETE_MOVE, MoveID=self._next_move_id + len(moves),
                              StartTime=float(service_cursor), EndTime=float(service_cursor + close_duration),
                              ModuleName=station.name, Station=station.name, SlotList=[slot_id], MatIDList=[]))
            service_cursor += close_duration
        end = service_cursor + self._pressure_duration(station, required)
        moves.append(self._pressure_move(station, required, rows, service_cursor, end,
                                         self._next_move_id + len(moves), empty_slot=slot_id, previous=station.environment))
        return max(cursor, end)

    def _environment_change_required(self, station: Any, robot_name: str) -> bool:
        """判断当前 Robot 访问 LoadLock 前是否必须切换压力态。"""
        return isinstance(station, LoadLockState) and station.environment != self._required_loadlock_environment(station, robot_name)

    def _loadlock_pressure_change_blocked(self, station: Any, robot_name: str) -> bool:
        """判断算法是否应禁止为访问 LoadLock 而切换压力态。

        按整锁占用计数，一次切压至多服务两片。
        """
        return (isinstance(station, LoadLockState) and station.occupied_count > MAX_ALGORITHM_PRESSURE_TRANSITION_WAFERS
                and self._environment_change_required(station, robot_name))

    def _append_automatic_service(
        self,
        moves: list[dict],
        stage: Stage,
        station: Any,
        slot_id: int,
        material: MaterialState,
        start: float,
    ) -> None:
        """放片后自动追加加工或带片压力转换。

        Type=Buffer、LoadPort、DummyPort 都是无需内部服务的库存型站点，Place
        完成后即可再次 Pick，不能为状态推进伪造 ProcessMove。标记为 buffer
        stage 的 Heater/Cooler 仍保留直通完成事件；LoadLock 仍需输出压力转换。
        """
        duration = max(float(stage.proc), 0.0)
        if stage.stage_type not in {"process", "buffer", "loadlock"}:
            return
        if is_inventory_station(station):
            return
        if isinstance(station, LoadLockState):
            target = VACUUM if stage.ll_type == "entry" else ATMOSPHERE
            rows = []
            for i, slot in _pending_in_lock(station, moves, exclude_slot=slot_id):
                pending_stage = self._station_stage(slot.material, station)
                if pending_stage is not None:
                    rows.append((i, slot.material, pending_stage))
            rows.append((slot_id, material, stage))
            moves.append(self._pressure_move(station, target, rows, start, start + duration,
                                             self._next_move_id + len(moves), include_jobs=True))
            return
        process_move = dict(MoveType=PROCESS_MOVE, MoveID=self._next_move_id + len(moves),
                            StartTime=float(start), EndTime=float(start + duration), ModuleName=station.name,
                            Station=station.name, SlotList=[slot_id], MatIDList=[material.material_id],
                            PJobName=[material.pjob_name], StepIDList=[stage.step_id], ProcessRecipe=str(stage.process_recipe or ""))
        wafer = self._wafer_by_material.get(material.material_id)
        if wafer is not None and bool(stage.dummy_owner):
            # 合成 Dummy Route 的有载加工必须保留原清洁任务类型；
            # PreWacClean 不能被降成 PreDummyClean，否则平台按原任务名
            # 统计时会把已完成轮次误判为 0。
            specs = _matching_specs(self.task.dummy_clean, stage.dummy_owner, station.name)
            process_move["CleanTaskName"] = next((str(spec.task) for spec in specs if str(spec.task or "")), "PreDummyClean")
            # 每个复合 Dummy Route 的 process stage 对应一条
            # DummyReturnInfo 单趟路线。平台只在最后一条
            # 清洗 ProcessMove 上推进 routeIndex，因此必须显式
            # 标记该趟清洗已完成。
            process_move["IsLastCleanTaskMove"] = True
        moves.append(process_move)

    def _append_deferred_loadlock_service(
        self,
        moves: list[dict],
        station: LoadLockState,
        departing_slot_id: int,
        start: float,
    ) -> None:
        """两片 LoadLock 取走一片后，为剩余停放片追加延迟压力转换。

        压力动作与 Robot 离开后的搬运并行，不推进搬运事务的 ``cursor``；
        但仍进入动作预览和资源日历，保证另一侧 Robot 只能在转换完成后访问。
        """
        pending = _pending_in_lock(station, moves, exclude_slot=departing_slot_id)
        occupied_count = station.occupied_count
        if occupied_count != 2 or len(pending) != 1:
            return
        slot_id, slot = pending[0]
        stage = self._station_stage(slot.material, station)
        if stage is not None and stage.stage_type == "loadlock":
            self._append_automatic_service(moves, stage, station, slot_id, slot.material, start)

    def _close_before_service(self, station, slot_id, material, stage, cursor, *, include_job):
        if station.door is not DoorState.OPEN or is_doorless_station(station.name):
            return cursor
        robot = (stage.in_robot or stage.out_robot) if stage else None
        duration = self._durations.door(str(robot), station.name, "place_complete_time") if robot else 0.0
        fields = {"PJobName": [material.pjob_name]} if include_job else {}
        return self._close_station(station, duration, [slot_id], start=cursor, MatIDList=[material.material_id], **fields)

    def _schedule_pending_batched_loadlock_services(self, station: LoadLockState) -> None:
        """按批量口径为初态 LoadLock 生成一次覆盖全部待服务槽位的压力转换。"""
        pending = _pending_in_lock(station)
        if not pending:
            return
        if self.task.dual_view and len(pending) < self._loadlock_batch_size:
            # 重算可能截在第一对已放入、第二对尚未放入的位置。
            # 半批保持原压力交回策略补片；尾批仍可由普通搬运动作切压。
            return
        cursor = max(
            self.current_time,
            station.ready_at,
            *(float(slot.busy_until) for _, slot in pending),
        )
        if station.door is DoorState.OPEN and not is_doorless_station(station.name):
            slot_id, slot = pending[0]
            stage = self._station_stage(slot.material, station)
            cursor = self._close_before_service(station, slot_id, slot.material, stage, cursor, include_job=False)

        rows = []
        targets = set()
        for slot_id, slot in pending:
            stage = self._station_stage(slot.material, station)
            if stage is not None and stage.stage_type == "loadlock":
                targets.add(VACUUM if stage.ll_type == "entry" else ATMOSPHERE)
                rows.append((slot_id, slot.material, stage))
        if not rows:
            return
        if len(targets) > 1:
            return self._service_pending_slots(station, resume=False)
        target = targets.pop()
        duration = self._pressure_duration(station, target)
        move = self._pressure_move(station, target, rows, cursor, cursor + duration, self._next_move_id)
        self._commit_moves([move])
        self._next_move_id += 1
        for slot_id, slot in pending:
            slot.phase = SlotPhase.COMPLETED
            slot.busy_until = max(slot.busy_until, cursor + duration)
        station.environment = normalize_environment(
            station.environment_aliases,
            move.get("CurState", station.environment),
        )
        station.environment_busy_until = max(station.environment_busy_until, cursor + duration)

    def _pending_slot_stages(self, station):
        for slot_id, slot in station.slots.items():
            material = slot.material
            if material is None or slot.phase is not SlotPhase.UNPROCESSED:
                continue
            stage = self._station_stage(material, station)
            if stage is not None:
                yield slot_id, slot, stage

    def _service_pending_slots(self, station, *, resume):
        for slot_id, slot, stage in self._pending_slot_stages(station):
            cursor = max(self.current_time, station.ready_at, slot.busy_until)
            if resume:
                cursor = self._close_before_service(station, slot_id, slot.material, stage, cursor, include_job=True)
                if isinstance(station, LoadLockState) and station.occupied_count > MAX_ALGORITHM_PRESSURE_TRANSITION_WAFERS:
                    continue
            self._commit_slot_service(station, slot_id, stage, cursor)

    def _schedule_pending_services(self):
        """为非稳定初态中已经放入的物料恢复单槽服务或整锁切压。"""
        for station in self.state.stations.values():
            if self._loadlock_batch_size > 1 and isinstance(station, LoadLockState):
                self._schedule_pending_batched_loadlock_services(station)
            else:
                self._service_pending_slots(station, resume=True)

    def _commit_slot_service(self, station, slot_id, stage, cursor):
        """提交单槽自动服务，同步物料阶段和压力释放时刻。"""
        slot = station.slots[slot_id]
        moves = []
        self._append_automatic_service(moves, stage, station, slot_id, slot.material, cursor)
        self._commit_moves(moves)
        self._next_move_id += len(moves)
        end = max((float(move.get("EndTime") or cursor) for move in moves), default=cursor)
        slot.phase = SlotPhase.COMPLETED
        slot.sync_process(station)
        slot.busy_until = max(slot.busy_until, end)
        if isinstance(station, LoadLockState) and moves:
            station.environment = normalize_environment(
                station.environment_aliases, moves[-1].get("CurState", station.environment),
            )
            station.environment_busy_until = max(station.environment_busy_until, end)

    def _related_robot_type(self, robot_name: str) -> int:
        """返回 MoveList 使用的大气侧或真空侧 Robot 类型。"""
        return RELATED_ROBOT_ATMOSPHERE if robot_name in self._durations.atm_robots else RELATED_ROBOT_VACUUM

    def _required_loadlock_environment(self, station: LoadLockState, robot_name: str) -> str:
        """返回指定 Robot 访问当前 LoadLock 时所需的局部压力侧。

        ``RelatedRobotType`` 是 Robot 的全局分类，无法表达 VTR_1 在 LA 中位于
        真空侧、在 UBR 中又位于抽气来源侧的串联真空腔结构。因此优先使用当前
        LoadLock 的 ``PrePrepareTime`` 映射，旧设备没有映射时再退回全局分类。
        """
        configured = station.environment_aliases.get(robot_name.strip().upper())
        if configured in {ATMOSPHERE, VACUUM}:
            return configured
        return ATMOSPHERE if robot_name in self._durations.atm_robots else VACUUM

    def _commit_moves(self, moves):
        """追加已提交 Move，并维护压力服务的时间线和材料访问索引。"""
        self._moves.extend(moves)
        for move in moves:
            if int(move.get("MoveType", -1)) != PRE_PREPARE_MOVE:
                continue
            name = str(move.get("Station") or move.get("ModuleName") or "")
            key = (float(move.get("EndTime") or 0), int(move.get("MoveID") or 0))
            previous = self._pressure_history_latest.get(name)
            if previous is None or key > previous[0]:
                self._pressure_history_latest[name] = (key, move)
            visits = self._pressure_history_visits.setdefault(name, {})
            for material_id, step_id in zip(move.get("MatIDList") or (), move.get("StepIDList") or ()):
                visit = (material_id, step_id)
                visits[visit] = max(visits.get(visit, key[0]), key[0])

    def _refresh_projected_loadlock_environment(self, station: LoadLockState) -> None:
        """由提交索引刷新整锁环境及当前访问的服务完成状态。"""
        latest = self._pressure_history_latest.get(station.name)
        if latest is None:
            return
        key, last = latest
        station.environment = normalize_environment(
            station.environment_aliases, last.get("CurState") or station.environment)
        station.environment_busy_until = max(
            station.environment_busy_until,
            key[0])
        visits = self._pressure_history_visits.get(station.name, {})
        for slot in station.slots.values():
            if slot.material is None:
                continue
            stage = self._station_stage(slot.material, station)
            if stage is None:
                continue
            finished_at = visits.get((slot.material.material_id, stage.step_id))
            if finished_at is not None:
                slot.phase = SlotPhase.COMPLETED
                slot.busy_until = max(slot.busy_until, finished_at)
                slot.busy_action = ""
