"""路线候选生成及 Pick/Place/Swap 原子提交。"""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Optional, Sequence, Tuple

from src.machine.dispatch import _matching_specs
from src.machine.state import DoorState, LoadLockState, SlotPhase, is_doorless_station
from src.model import Stage, Wafer
from src.protocol import (
    COMPLETE_MOVE,
    FIRST_SLOT_ID,
    PICK_MOVE,
    PLACE_MOVE,
    PRE_TRANS_MOVE,
    PREPARE_MOVE,
    PROCESS_MOVE,
    RELATED_ACTION_PICK,
    RELATED_ACTION_PLACE,
    RELATED_ACTION_SWAP,
    SWAP_MOVE,
    TIME_TOLERANCE,
    RobotAction,
    _copy_move,
    _delay_moves,
    _freeze_move,
    cleaning_fields,
)


class MachineTransport:
    """路线候选生成及 Pick/Place/Swap 原子提交。"""

    def _path_stage_destinations(self, wafer: Wafer, following: Stage) -> list[str]:
        """返回当前 Route 下一站的候选站点名。"""
        if following.stage_type == "process" and self._fixed_process_destination_required(wafer, following):
            return [str(following.chamber)]
        return list(dict.fromkeys(map(str, following.stations)))

    def _has_output_slot(self, stage, source_station, source_slot):
        slot_id = int(stage.slot) + FIRST_SLOT_ID
        for name in stage.stations:
            station = self.state.stations.get(str(name))
            if station is None or slot_id not in station.slots:
                continue
            if station.slots[slot_id].material is None or (str(name), slot_id) == (source_station, source_slot):
                return True
        return False

    def _swap_cleaning(self, wafer, following, outgoing, outgoing_index, destination, source):
        """返回换片间的空腔清洁义务；无法交接时返回 None。"""
        stage = outgoing.stages[outgoing_index]
        job = outgoing.pjob_name
        if stage.dummy_owner and _matching_specs(self.task.dummy_wac, stage.dummy_owner, destination):
            return None
        post = ()
        if self._remaining_process_visits.get((job, destination), 0) <= int(not stage.completed_process):
            post = _matching_specs(self.task.post_clean, job, destination)
        if post and not self._uses_per_pm_job_boundary():
            return None

        obligations = []
        material = self.state.Materials[outgoing.mat_id]
        periodic = self._periodic_clean_due_stage(material, destination)
        if periodic is not None:
            obligations.append((float(periodic.clean_time), str(periodic.clean_recipe or ""),
                                str(periodic.clean_task or "WacClean"), job))
        obligations.extend((float(spec.time), str(spec.recipe or ""), str(spec.task or "PostClean"), job)
                           for spec in post)
        if following.stage_type == "process" and self._pre_clean_required(wafer.pjob_name, destination):
            obligations.extend((float(spec.time), str(spec.recipe or ""), str(spec.task or "PreClean"), wafer.pjob_name)
                               for spec in _matching_specs(self.task.pre_clean, wafer.pjob_name, destination))
        if obligations and wafer.route_name in self._reentrant_route_flows:
            next_stage = outgoing.stages[outgoing_index + 1] if outgoing_index + 1 < len(outgoing.stages) else None
            if (not source or next_stage is None or next_stage.stage_type != "process"
                    or source not in map(str, next_stage.stations)):
                return None
        return obligations

    def _plan_transfers(self) -> list[RobotAction]:
        """枚举原子动作所需的源端取片参考和持片后的完整搬运候选。"""
        actions: list[RobotAction] = []
        progress = self._action_budget.progress(self)
        for material_id, wafer in self._ordered_wafers:
            if progress[material_id] >= self._action_budget.end_progress[material_id]:
                continue
            material = self.state.located(material_id)
            if material is None:
                continue
            owner_name, slot_id = material.CurrentModuleName, material.SlotID
            held = owner_name in self.state.robots
            if not self._action_budget.primary_allowed(material_id, progress):
                continue
            stage_index = self._stage_index(wafer, material, owner_name)
            if stage_index >= len(wafer.stages) - 1:
                continue
            robot_name = str(wafer.transports[stage_index])
            following = wafer.stages[stage_index + 1]
            if not held:
                station = self.state.stations[owner_name]
                ready = station.slots[slot_id].phase is SlotPhase.COMPLETED
                if not ready and not (isinstance(station, LoadLockState)
                                      and self._environment_change_required(station, robot_name)):
                    continue
                release = (stage_index == 0 and not wafer.already_released
                           or owner_name == "DummyPort" and material_id in self._action_budget.dummy_materials)
                if release and self._release_is_blocked(wafer):
                    continue
                if (following.stage_type == "loadlock" and following.ll_type == "entry"
                        and self._single_arm_entry_wip_limit_reached(wafer, stage_index)):
                    continue
            robot = self.state.resolve_robot(robot_name)
            if robot is None or (held and owner_name != robot.name):
                continue
            source_station = robot.position if held else owner_name
            source_slot = None if held else slot_id
            destinations = self._path_stage_destinations(wafer, following)
            for destination in destinations:
                target_slot_id = int(following.slot) + FIRST_SLOT_ID
                target = self.state.stations.get(str(destination))
                if target is None:
                    continue
                target_slot = target.slots.get(target_slot_id)
                # 默认槽被占用时，先选 Route 授权的另一空槽再构造完整预览。
                # 只在成功预览后复制槽位会漏掉“默认槽占用、第二槽可用”的候选。
                if (
                    (following.stage_type == "loadlock" and not getattr(self, "_single_wafer_loadlock", False)
                     or following.stage_type == "process")
                    and target_slot is not None and target_slot.material is not None
                ):
                    target_slot_id = next((
                        int(slot_id)
                        for slot_id in following.slot_options_by_chamber.get(str(destination), ())
                        if int(slot_id) in target.slots and target.slots[int(slot_id)].material is None
                    ), target_slot_id)
                    target_slot = target.slots.get(target_slot_id)
                if target_slot is None:
                    continue
                if (held
                    and following.stage_type == "process" and not following.dummy_owner):
                    pending_dummy = self._remaining_dummy_process_visits.get((wafer.pjob_name, str(destination)), 0)
                    outgoing_dummy = target_slot.material
                    finishing_dummy = 0
                    if outgoing_dummy is not None:
                        dummy_wafer = self._wafer_by_material.get(outgoing_dummy.material_id)
                        if dummy_wafer is not None:
                            dummy_index = self._stage_index(dummy_wafer, outgoing_dummy, str(destination))
                            finishing_dummy = int(dummy_wafer.stages[dummy_index].dummy_owner == wafer.pjob_name)
                    if pending_dummy > finishing_dummy:
                        continue
                if (following.stage_type == "process" and (float(following.residency) > 0 or float(following.qtime) > 0)
                        and stage_index + 2 < len(wafer.stages)
                        and not self._has_output_slot(wafer.stages[stage_index + 2], source_station, source_slot)):
                    # 有限驻留或 Q-time 要求下游已有空位，或由本次取片腾出。
                    continue
                if robot.scope and (destination not in robot.scope or source_station and source_station not in robot.scope):
                    continue
                robot_slot = slot_id if held else robot.empty_hand(source_station, destination)
                if robot_slot is None or not robot.reaches(int(robot_slot), destination):
                    continue
                swap_material = target_slot.material
                receive_robot_slot = None
                clean_between_swap = ()
                if swap_material is not None and int(swap_material.material_id) == int(material.material_id):
                    swap_material = None
                if swap_material is not None:
                    outgoing = self._wafer_by_material.get(swap_material.material_id)
                    if outgoing is None or not robot.can_swap or target_slot.phase is not SlotPhase.COMPLETED:
                        continue
                    outgoing_index = self._stage_index(outgoing, swap_material, destination)
                    if (outgoing.is_dummy
                            and destination == outgoing.stages[0].chamber and self._release_is_blocked(outgoing)):
                        continue
                    if outgoing_index >= len(outgoing.transports) or outgoing.transports[outgoing_index] != robot.name:
                        continue
                    clean_between_swap = self._swap_cleaning(wafer, following, outgoing, outgoing_index, destination, source_station)
                    if clean_between_swap is None:
                        continue
                    receive_robot_slot = robot.empty_hand(destination, exclude=int(robot_slot))
                    if receive_robot_slot is None:
                        continue
                occupied = sum(slot.material is not None for slot in target.slots.values())
                defer_loadlock_service = (swap_material is None and isinstance(target, LoadLockState)
                                          and (self._loadlock_batch_size > 1 or occupied > int(target_slot.material is not None)))
                transfer = dict(wafer=wafer, stage_index=stage_index, robot=robot, robot_slot=int(robot_slot),
                                destination=target, destination_slot=target_slot_id, material=material)
                normal = dict(**transfer, swap_material=swap_material, receive_robot_slot=receive_robot_slot,
                              clean_between_swap=tuple(clean_between_swap))
                action = self._preview_transfer(**normal, defer_loadlock_service=defer_loadlock_service)
                if action is not None:
                    actions.append(action)
                if held and action is not None and defer_loadlock_service and occupied + 1 == self._loadlock_batch_size:
                    # 满批既可立即切压，也可等待搭片。
                    serviced = [_copy_move(move) for move in action.move_preview]
                    self._append_automatic_service(serviced, following, target, target_slot_id, material, float(action.finish_time))
                    finish = max((float(move.get("EndTime") or action.finish_time) for move in serviced),
                                 default=float(action.finish_time))
                    actions.append(replace(action, action_id=f"{action.action_id}:immediate-destination-service",
                                           kind="transfer", finish_time=finish, move_preview=tuple(serviced)))
                source_state = self.state.stations.get(source_station)
                if not held and action is not None and isinstance(source_state, LoadLockState) and source_state.occupied_count == 2:
                    deferred = self._preview_transfer(**normal, defer_loadlock_service=defer_loadlock_service,
                                                      defer_source_loadlock_service=True)
                    if deferred is not None:
                        actions.append(deferred)
                if swap_material is not None:
                    if held and isinstance(target, LoadLockState) and self._loadlock_batch_size > 1:
                        # 同槽 Swap 也可保持压力等待搭片；不能只给“放空槽并取
                        # 另一槽”的交换提供停片版本，否则满锁时会漏掉合法解围。
                        parked_swap = self._preview_transfer(**normal, defer_loadlock_service=True)
                        if parked_swap is not None:
                            actions.append(replace(parked_swap, kind="swap"))
                    continue
                if not held or not self._allow_loadlock_exchange:
                    continue
                exchange_partner = self._loadlock_exchange_partner(wafer=wafer, stage_index=stage_index,
                    robot_name=robot.name, destination=target, destination_slot=target_slot_id)
                if exchange_partner is None:
                    continue
                exchange_slot, exchange_material = exchange_partner
                if len(robot.hands) == 1 and self._next_transfer_target_blocked(exchange_material, material):
                    continue
                exchange_receive_robot_slot = (
                    robot.empty_hand(destination, exclude=int(robot_slot))
                    if robot.can_swap else None
                )
                if robot.can_swap and exchange_receive_robot_slot is None:
                    continue
                # 批量锁同时提供切压和保持当前压力的动作。
                for defer in ((False, True) if self._loadlock_batch_size > 1 else (False,)):
                    exchange = self._preview_transfer(**transfer, receive_robot_slot=exchange_receive_robot_slot,
                        exchange_material=exchange_material, exchange_slot=exchange_slot, defer_loadlock_service=defer)
                    if exchange is not None:
                        actions.append(exchange)
        actions = self._expand_destination_slot_actions(actions)
        return sorted(actions, key=lambda a: (a.earliest_start, a.finish_time, a.robot, a.wafer_id,
                                              a.destination_station, a.destination_slot))

    def _expand_destination_slot_actions(self, actions: Sequence[RobotAction]) -> list[RobotAction]:
        """展开 Route 为目标站声明的等价空槽位候选。

        编译后的 ``Stage.slot`` 只保存一个兼容默认槽位；多槽 Visit 的完整
        允许集合保存在 ``slot_options_by_chamber``。完整搬运已经按默认槽位
        通过全部时序和死锁检查后，这里为同一空闲目标站槽复制该预览，使
        原子 Place/Swap 与拓扑回放不会把 LA#2、LB#2 漏报为不可达。
        """
        expanded = list(actions)
        for action in actions:
            wafer = self._wafer_by_material.get(action.material_ids[0])
            following_index = int(action.stage_index) + 1
            if wafer is None or following_index >= len(wafer.stages):
                continue
            following = wafer.stages[following_index]
            # 回盒槽由物料原槽固定。Route 列出的 LP 可达槽不是可任选的
            # 目的地，不能复制出占用其它产品返程槽的 Place 候选。
            if following.stage_type == "sink":
                continue
            destination = str(action.destination_station)
            allowed_slots = following.slot_options_by_chamber.get(destination, ())
            if len(allowed_slots) <= 1:
                continue
            target = self.state.stations.get(destination)
            if target is None:
                continue
            for slot_id in allowed_slots:
                slot_id = int(slot_id)
                if slot_id == int(action.destination_slot):
                    continue
                target_slot = target.slots.get(slot_id)
                if (
                    target_slot is None
                    or target_slot.material is not None
                    or float(target_slot.busy_until) > float(action.earliest_start)
                ):
                    continue
                preview = []
                changed = False
                for move in action.move_preview:
                    row = _copy_move(move)
                    if (destination in (row.get("Station"), row.get("ModuleName"))
                            or destination in (row.get("DestStationList") or ())):
                        for field in ("SlotList", "DestSlotList"):
                            values = row.get(field)
                            if isinstance(values, list) and any(int(v) == action.destination_slot for v in values):
                                row[field] = [slot_id if int(v) == action.destination_slot else v for v in values]
                                changed = True
                    preview.append(_freeze_move(row))
                if changed:
                    expanded.append(replace(action, action_id=f"{action.action_id}:destination-slot-{slot_id}",
                                            destination_slot=slot_id, move_preview=tuple(preview)))
        return expanded

    def get_actions(self) -> Tuple[RobotAction, ...]:
        """返回当前合法的 Pick、Place 与 Swap 原子动作。

        对仍在站点中的晶圆，只暴露不绑定目标站的 Pick；晶圆进入 Robot
        手槽后，下一决策才暴露 Machine 已完整验证的 Place/Swap。多个完整
        搬运候选共享同一源晶圆时会折叠成一个 Pick，避免目标站信息泄漏到
        Pick 决策。
        """
        primitive_actions = []
        pick_references = {}
        for transfer in self._plan_transfers():
            if transfer.pick_preview_range is not None:
                key = (transfer.robot, transfer.material_ids[0], transfer.source_station, transfer.source_slot)
                previous = pick_references.get(key)
                if previous is None or self._primitive_pick_reference_key(transfer) < self._primitive_pick_reference_key(previous):
                    pick_references[key] = transfer
                continue
            # 单臂跨槽交换由 Place + Pick 组成，仍须一次提交。
            is_swap = transfer.kind in {"ll_exchange", "clean_swap"} or any(
                move["MoveType"] == SWAP_MOVE for move in transfer.move_preview)
            kind = "swap" if is_swap else "place"
            primitive_actions.append(replace(transfer,
                action_id=f"r{self.revision}:primitive:{kind}:{transfer.action_id}",
                actor=self._primitive_actor(transfer.robot), kind=kind, transfer_kind=transfer.kind,
                move_preview=tuple(_freeze_move(move) for move in transfer.move_preview)))
        primitive_actions.extend(self._preview_primitive_pick(ref) for ref in pick_references.values())
        primitive_actions.sort(key=lambda a: (a.earliest_start, a.finish_time, a.actor, a.robot, a.wafer_id,
                                              a.kind, str(a.destination_station or ""), int(a.destination_slot or 0)))
        primitive_actions = self._action_budget.filter(self, primitive_actions)
        self._current_actions = {
            action.action_id: action for action in primitive_actions
        }
        return tuple(primitive_actions)

    def apply_action(self, action_id: str) -> RobotAction:
        """提交当前版本的原子动作，并更新资源、清洁账本和候选版本。"""
        action = self._current_actions[action_id]
        transfer = action.kind != "pick"
        clean_end = self._schedule_action_pre_clean(action) if transfer else None
        moves = [_copy_move(move) for move in action.move_preview]
        for move in moves:
            move["MoveID"] = self._next_move_id
            self._next_move_id += 1
        if clean_end is not None and moves:
            first_start = min(float(move.get("StartTime") or self.current_time) for move in moves)
            _delay_moves(moves, max(0.0, clean_end - first_start))
        self._commit_moves(moves)
        if transfer:
            self._apply_projected_action(action, moves)
            self._schedule_swap_cleaning(action)
        else:
            self._apply_projected_pick(action, moves)
            # Pick 只触发主片离腔；目标腔的换片尚未提交。
            self._schedule_departure_cleaning(
                self._wafer_by_material[action.material_ids[0]], action.stage_index, action.source_station,
            )
        self.revision += 1
        self._action_budget.committed(self, action.material_ids)
        self._current_actions = {}
        return action

    def _primitive_actor(self, robot_name: str) -> str:
        """按 Robot 是否可达 LoadPort 返回大气端或真空端 Actor。"""
        return "atmosphere" if robot_name in self._durations.atm_robots else "vacuum"

    @staticmethod
    def _primitive_pick_reference_key(action: RobotAction) -> tuple[float, float, str, int]:
        """按源端最早 Pick 选择目标无关的原子 Pick 定时参考。

        同一源片可能有多个目标搬运候选。原子 Pick 不承诺目标，因此不能用
        完整事务的 ``finish_time`` 选择参考；否则较快结束但较晚释放的目标会
        把 Pick 推迟，并连带阻塞另一个已经空闲的目标。先比较源 Pick 时刻，
        再用完整完工时刻和目标信息稳定排序。重算切在持片窗口时由 Cycle
        占用恢复继续该片，不再依赖推迟 Pick 来规避跨代持片。
        """
        material_id = action.material_ids[0]
        times = (m["StartTime"] if m.get("StartTime") is not None else action.earliest_start
                 for m in action.move_preview if int(m.get("MoveType", -1)) == PICK_MOVE
                 and material_id in (m.get("MatIDList") or ()))
        return (min(map(float, times), default=float(action.earliest_start)),
                float(action.finish_time), str(action.destination_station), int(action.destination_slot))


    def _preview_primitive_pick(self, reference: RobotAction) -> RobotAction:
        """取片只提交已经求好 JIT 时刻的源侧动作，目的端服务留给下一次决策。"""
        start, end = reference.pick_preview_range
        moves = tuple(_freeze_move(move) for move in reference.move_preview[start:end])
        earliest = min(float(move["StartTime"] or self.current_time) for move in moves)
        material = reference.material_ids[0]
        return replace(reference,
            action_id=(f"r{self.revision}:primitive:pick:{reference.robot}:"
                       f"{reference.source_station}:{reference.source_slot}:{material}:"
                       f"{reference.destination_station}:{reference.destination_slot}"),
            kind="pick", actor=self._primitive_actor(reference.robot),
            material_ids=(material,), robot_slots=reference.robot_slots[:1],
            earliest_start=earliest, finish_time=max(float(m["EndTime"] or earliest) for m in moves),
            move_preview=moves, pick_preview_range=None)

    def _preview_transfer(self, *, wafer, stage_index, robot, robot_slot, material, destination, destination_slot,
                          defer_loadlock_service, swap_material=None, receive_robot_slot=None,
                          exchange_material=None, exchange_slot=None, defer_source_loadlock_service=False,
                          clean_between_swap=()) -> Optional[RobotAction]:
        """在隔离资源日历上计算搬运意图，必要时嵌入空腔清洁换片。"""
        robot_name = robot.name
        destination_station = destination.name
        already_held = material.CurrentModuleName == robot_name
        source_station = robot.position if already_held else material.CurrentModuleName
        source_slot = None if already_held else material.SlotID
        following = wafer.stages[stage_index + 1]
        transport_step_id = wafer.transport_step(stage_index)
        moves: list[dict] = []
        destination_environment_changed = self._environment_change_required(destination, robot_name)
        if self._loadlock_pressure_change_blocked(destination, robot_name):
            return None
        ready_at = max(destination.ready_at, float(destination.slots[destination_slot].busy_until),
                       float(destination.slots[exchange_slot].busy_until) if exchange_slot is not None else 0.0)
        # 空锁可在源端取片前独立切压，即便零耗时也要保留该事件。
        if (not already_held and destination_environment_changed and source_station != destination_station
                and not destination.occupied_count):
            self._append_environment_setup(moves, destination, robot_name, destination_slot, max(self.current_time, ready_at))
        source_move_start = len(moves)
        cursor = max(self.current_time, float(robot.busy_until))
        first_start = None
        robot_position = robot.position

        def emit(move_type: int, start: float, end: float, **fields: Any) -> None:
            """向预览追加协议 Move，并记录事务首个起点。"""
            nonlocal first_start
            if first_start is None:
                first_start = start
            moves.append(dict(MoveType=move_type, MoveID=self._next_move_id + len(moves),
                              StartTime=float(start), EndTime=float(end), **fields))

        def approach(start, duration, source, target, slot, carried):
            end = start + duration
            emit(PRE_TRANS_MOVE, start, end, ModuleName=robot_name, Robot=robot_name,
                 RobotSlotList=[robot_slot], SlotList=[slot], SrcStationList=[source], DestStationList=[target],
                 MatIDList=[m.material_id for m in carried], **({"PJobName": [m.pjob_name for m in carried]} if carried else {}))
            return end

        def close(start, station, slots, materials, *, after_pick):
            if is_doorless_station(station):
                return start
            field = "pick_complete_time" if after_pick else "place_complete_time"
            end = start + self._durations.door(robot_name, station, field)
            emit(COMPLETE_MOVE, start, end, ModuleName=station, Station=station, SlotList=slots,
                 MatIDList=[m.material_id for m in materials], PJobName=[m.pjob_name for m in materials])
            return end

        def pick(start, station, slot, hand, picked, step_id):
            end = start + self._durations.handling(robot_name, station, pick=True)
            emit(
                PICK_MOVE, start, end,
                ModuleName=robot_name, Robot=robot_name, RobotSlotList=[hand],
                SrcStationList=[station], SrcSlotList=[slot],
                MatIDList=[picked.material_id], PJobName=[picked.pjob_name],
                **({"StepIDList": [step_id]} if step_id is not None else {}),
            )
            return end

        def prepare(start, duration, station, slot, related_action):
            end = start + duration
            emit(
                PREPARE_MOVE, start, end,
                ModuleName=station, Station=station, SlotList=[slot],
                MatIDList=[material.material_id], PJobName=[material.pjob_name],
                RelatedActionType=related_action, RelatedRobotType=self._related_robot_type(robot_name),
            )
            return end

        if not already_held:
            source = self.state.stations[source_station]
            source_state = source.slots[source_slot]
            source_cursor = max(self.current_time, float(source_state.busy_until), source.ready_at)
            robot_cursor = cursor
            first_start = max(robot_cursor, source_cursor)
            if robot_position and (robot_position != source_station or any(robot.hands.values())):
                duration = self._durations.move(robot_name, robot_position, source_station, int(any(robot.hands.values())))
                robot_cursor = approach(robot_cursor, duration, robot_position, source_station, source_slot, ())
            source_environment_changed = self._environment_change_required(source, robot_name)
            if self._loadlock_pressure_change_blocked(source, robot_name):
                return None
            source_cursor = self._append_environment_setup(moves, source, robot_name, source_slot, source_cursor)
            if not is_doorless_station(source_station) and (source.door is DoorState.CLOSED or source_environment_changed):
                duration = self._durations.door(robot_name, source_station, "pick_prepare_time")
                source_cursor = prepare(source_cursor, duration, source_station, source_slot, RELATED_ACTION_PICK)
            cursor = max(robot_cursor, source_cursor)
            pick_index = len(moves)
            cursor = pick(cursor, source_station, source_slot, robot_slot, material, transport_step_id)
            source_close_end = close(cursor, source_station, [source_slot], [material], after_pick=True)
            if isinstance(source, LoadLockState) and not defer_source_loadlock_service:
                self._append_deferred_loadlock_service(moves, source, source_slot, source_close_end)
            robot_position = source_station

        source_move_end = len(moves)
        # 同站换槽会在一个完整搬运预览中先 Pick、关门，再从同一站点
        # Prepare 并 Place/Swap。状态快照里的目标资源日历尚未包含本事务
        # 刚生成的关门动作，因此必须显式把关门结束作为第二段的下界。
        same_station_release = source_close_end if not already_held and source_station == destination_station else 0.0
        setup_end = max((float(m.get("EndTime") or 0.0) for m in moves[:source_move_start]), default=0.0)
        destination_ready_time = max(ready_at, same_station_release, setup_end)
        approach_required = bool(robot_position and robot_position != destination_station)
        destination_approach_duration = self._durations.move(robot_name, robot_position, destination_station, 1) if approach_required else 0.0
        if (not already_held and source_station != destination_station and moves
                and not clean_between_swap and destination_ready_time > cursor):
            # 只移动源端事务，令已持片的转位在目标释放时抵达。
            just_in_time_delay = max(0.0, destination_ready_time - (cursor + destination_approach_duration))
            source_stage = wafer.stages[stage_index]
            if source_stage.stage_type == "process" and source_stage.residency > 0:
                deadline = float(source_state.busy_until) + float(source_stage.residency)
                just_in_time_delay = min(just_in_time_delay, max(0.0, deadline - moves[pick_index]["StartTime"]))
            _delay_moves(moves[source_move_start:], just_in_time_delay)
            cursor += just_in_time_delay
        if not already_held and len(robot.hands) == 1:
            # 单臂不能先取片再等待目标腔清洁完成，否则唯一手槽会长期占用，
            # 阻断其它搬运并形成循环等待。多槽腔室任一槽仍在执行清洁时，
            # 都视为整腔处于清洁状态；把源站事务推迟到清洁结束再 Pick。
            destination_cleaning_until = max(self.current_time, destination.cleaning_until)
            cleaning_delay = max(0.0, destination_cleaning_until - moves[pick_index]["StartTime"])
            _delay_moves(moves[source_move_start:], cleaning_delay)
            cursor += cleaning_delay
        if not already_held:
            # 原子 Pick 只需源段和目标释放引出的 JIT 下界，不必生成随后丢弃
            # 的 Place、Process 和返压 Move；落位将在下一 revision 重新定时。
            return RobotAction(
                action_id=f"r{self.revision}:pick-reference:{wafer.wid}:{destination_station}:{destination_slot}",
                kind="pick_reference", robot=robot_name, material_ids=(material.material_id,),
                source_station=source_station, source_slot=source_slot,
                destination_station=destination_station, destination_slot=destination_slot,
                robot_slots=(robot_slot,), earliest_start=first_start if first_start is not None else cursor,
                finish_time=max(cursor + destination_approach_duration, destination_ready_time),
                move_preview=tuple(moves), wafer_id=wafer.wid, stage_index=stage_index,
                pick_preview_range=(source_move_start, source_move_end),
            )
        destination_approach_start = cursor
        if approach_required:
            cursor = approach(cursor, destination_approach_duration, robot_position, destination_station,
                              destination_slot, [material])
        cursor = max(cursor, destination_ready_time)
        cursor = self._append_environment_setup(moves, destination, robot_name, destination_slot, cursor)
        direct_swap = swap_material is not None or (exchange_material is not None and receive_robot_slot is not None)
        place_then_pick = exchange_material is not None and receive_robot_slot is None
        if not is_doorless_station(destination_station) and (destination.door is DoorState.CLOSED or destination_environment_changed):
            field = "pick_prepare_time" if direct_swap else "place_prepare_time"
            duration = self._durations.door(robot_name, destination_station, field)
            prepare_start = cursor
            if approach_required and not destination_environment_changed:
                prepare_start = max(destination_ready_time, destination_approach_start, cursor - duration)
            action_type = RELATED_ACTION_SWAP if direct_swap else RELATED_ACTION_PLACE
            cursor = max(cursor, prepare(prepare_start, duration, destination_station, destination_slot, action_type))
        outgoing = exchange_material if exchange_material is not None else swap_material
        outgoing_step = None
        outgoing_stage = None
        if outgoing is not None:
            outgoing_wafer = self._wafer_by_material.get(outgoing.material_id)
            if outgoing_wafer is not None:
                index = self._stage_index(outgoing_wafer, outgoing, destination_station)
                outgoing_stage = outgoing_wafer.stages[index]
                outgoing_step = outgoing_wafer.transport_step(index)
        if clean_between_swap:
            if swap_material is None or receive_robot_slot is None:
                return None
            step = outgoing_step if outgoing_stage is not None else swap_material.step_id
            cursor = pick(cursor, destination_station, destination_slot, receive_robot_slot, swap_material, step)
            cursor = close(cursor, destination_station, [destination_slot], [swap_material], after_pick=True)
            for clean_duration, recipe, clean_task_name, pjob_name in clean_between_swap:
                emit(PROCESS_MOVE, cursor, cursor + float(clean_duration),
                     **cleaning_fields(destination_station, destination_slot, recipe, clean_task_name, pjob_name))
                cursor += float(clean_duration)
            if not is_doorless_station(destination_station):
                duration = self._durations.door(robot_name, destination_station, "place_prepare_time")
                cursor = prepare(cursor, duration, destination_station, destination_slot, RELATED_ACTION_PLACE)
        if clean_between_swap or not direct_swap:
            duration = self._durations.handling(robot_name, destination_station, pick=False)
            emit(PLACE_MOVE, cursor, cursor + duration, ModuleName=robot_name, Robot=robot_name,
                 RobotSlotList=[robot_slot], SlotList=[destination_slot], DestStationList=[destination_station],
                 DestSlotList=[destination_slot], MatIDList=[material.material_id], PJobName=[material.pjob_name],
                 StepIDList=[following.step_id])
            cursor += duration
            if place_then_pick and not clean_between_swap:
                if exchange_slot is None:
                    return None
                cursor = pick(cursor, destination_station, exchange_slot, robot_slot, exchange_material, outgoing_step)
        else:
            station_send_slot = exchange_slot if exchange_material is not None else destination_slot
            if receive_robot_slot is None or station_send_slot is None or outgoing is None:
                return None
            receive_step_id = outgoing_step
            if receive_step_id is None:
                receive_step_id = outgoing_stage.step_id if outgoing_stage is not None else outgoing.step_id
            duration = (self._durations.handling(robot_name, destination_station, pick=True)
                        + self._durations.move(robot_name, destination_station, destination_station, 1)
                        + self._durations.handling(robot_name, destination_station, pick=False))
            emit(SWAP_MOVE, cursor, cursor + duration, ModuleName=robot_name, Robot=robot_name, SwapMode=0,
                 SlotList=[destination_slot, station_send_slot], StationList=[destination_station] * 2,
                 MatIDList=[outgoing.material_id, material.material_id], PJobName=[outgoing.pjob_name, material.pjob_name],
                 StepIDList=[receive_step_id, following.step_id], RecvMatStepIDList=[receive_step_id], SendMatStepIDList=[following.step_id],
                 StnRecvSlotList=[destination_slot], StnSendSlotList=[station_send_slot],
                 RecvMatList=[outgoing.material_id], SendMatList=[material.material_id],
                 RecvSlotList=[receive_robot_slot], SendSlotList=[robot_slot])
            cursor += duration
        slots = [destination_slot]
        materials = [material]
        if exchange_material is not None:
            slots.append(exchange_slot)
            materials.append(exchange_material)
        cursor = close(cursor, destination_station, slots, materials, after_pick=place_then_pick)
        transfer_finish = cursor
        if not defer_loadlock_service:
            self._append_automatic_service(moves, following, destination, destination_slot, material, cursor)
        staging_ready_time = self._reentrant_staging_ready_time(wafer, following, destination_station)
        def ready():
            return max((float(m.get("EndTime") or transfer_finish) for m in moves), default=float(transfer_finish))
        projected_ready_time = ready()
        staging_delay = max(0.0, staging_ready_time - projected_ready_time)
        if staging_delay > TIME_TOLERANCE:
            _delay_moves(moves, staging_delay)
            transfer_finish += staging_delay
            projected_ready_time = ready()
        action_id = (f"r{self.revision}:w{wafer.wid}:s{stage_index}:{robot_name}:"
                     f"{source_station or 'held'}:{destination_station}:{destination_slot}")
        if exchange_material is not None:
            action_id += f":exchange:{exchange_material.material_id}"
        if isinstance(destination, LoadLockState) and not defer_loadlock_service:
            action_id += ":immediate-destination-service"
        if defer_source_loadlock_service:
            action_id += ":defer-source-service"
        if exchange_material is not None:
            kind = "ll_exchange"
        elif defer_loadlock_service:
            kind = "ll_park"
        elif swap_material is not None:
            kind = "clean_swap" if clean_between_swap else "swap"
        else:
            kind = "held_place"
        return RobotAction(
            action_id=action_id, kind=kind, robot=robot_name, wafer_id=wafer.wid,
            material_ids=(material.material_id, outgoing.material_id) if outgoing else (material.material_id,),
            source_station=source_station, source_slot=source_slot,
            destination_station=destination_station, destination_slot=destination_slot,
            robot_slots=(robot_slot, receive_robot_slot) if receive_robot_slot is not None else (robot_slot,),
            earliest_start=float(first_start) if first_start is not None else self.current_time,
            finish_time=projected_ready_time, move_preview=tuple(moves),
            stage_index=stage_index,
        )
