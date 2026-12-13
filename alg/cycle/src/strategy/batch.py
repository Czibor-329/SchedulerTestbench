"""Cycle 单进单出候选的固定大气收补与两片压力批执行器。

复用算法 Machine 的物理预览、清洁账本和原槽约束；本模块拥有候选策略的
批服务状态。无驻留上限时按连续供片序列跨 PJob 共压，包含尾产品与下一任务 Dummy；不修改设备、
产品 Route 或全局配置，不参与其它锁拓扑。
规则说明见 D:/ct-scheduler-docs/pages/algorithm/32-dedicated-machine-capacity.md。
"""
from __future__ import annotations
from dataclasses import replace
from copy import copy, deepcopy
from src.machine.budget import ActionBudgetShield
from src.model import Durations
from src.machine.engine import Machine
from src.protocol import COMPLETE_MOVE
from src.machine.state import LoadLockState, SlotPhase, is_inventory_station


BATCH_SIZE = 2
TIME_TOLERANCE = 1e-6
PRESSURE_MOVE = 10


def ordered_feed_visits(problem):
    """恢复各 PJob 的 Dummy 轮转前缀，返回逐趟入口工步的稳定顺序。

    物理 Dummy 的编号按 PM 分组，不能作为供片顺序。逐趟用入口 StepID
    区分归库复用；产品目标承诺用于恢复首段相位，不改变物料或其路线。
    """
    from src.planning.dummy import restore_owner_segments
    from src.planning.topology import analyze_cycle_topology, CycleUnsupported
    topology = analyze_cycle_topology(problem)
    if isinstance(topology, CycleUnsupported):
        raise ValueError(topology)
    _, owners = restore_owner_segments(problem, topology, {})
    return tuple((wafer.mat_id, stage.step_id)
        for owner in owners for wafer in owner.feed_order for stage in wafer.stages
        if stage.ll_type == 'entry')


class DedicatedServiceMachine(Machine):
    """持有确定性大气批队列，并在原始候选上实施两片压力规则。"""

    def __init__(self, *args, **kwargs):
        """从真实快照恢复两片批；不额外创建物料或扩大路线。"""
        self.atmosphere_batch = None
        self.atmosphere_remaining = 0
        self.continuous_entry_pick = False
        super().__init__(*args, allow_loadlock_exchange=False,
                         loadlock_batch_size=BATCH_SIZE, **kwargs)
        # 压力批按实际供片相邻关系组成；PJob 是清洁归属，不是切压边界。
        self._cross_pjob_pressure_batches = not any(
            stage.residency >= 0 for wafer in self.task.wafers for stage in wafer.stages)
        self._allow_dummy_owner_preload = self._cross_pjob_pressure_batches
        self.feed_visits = ordered_feed_visits(self.task) if (
            self._action_budget.dummy_materials) else ()
        self._feed_ranks = {visit: index for index, visit in enumerate(self.feed_visits)}

        # 每一工步所属的最近入口访问只由静态路线决定；fork 可共享 StepID 索引。
        self._entry_steps = {}
        for wafer in self.task.wafers:
            entry = next((stage.step_id for stage in wafer.stages if stage.ll_type == 'entry'), None)
            for index, stage in enumerate(wafer.stages):
                if stage.ll_type == 'entry':
                    entry = stage.step_id
                self._entry_steps[wafer.mat_id, index] = entry

    def fork(self, *, include_history: bool):
        """隔离候选的现场、清洁计数和预算；短时前瞻复用只读的任务索引。"""
        branch = copy(self)
        branch.state = self.state.clone(share_input_metadata=True)
        branch.task = deepcopy(self.task) if include_history else self.task
        branch._durations = Durations(branch.task) if include_history else self._durations
        branch._index_wafers()
        branch._action_budget = ActionBudgetShield(branch.task)
        branch._moves = deepcopy(self._moves) if include_history else []
        for name in ("_pressure_history_latest", "_pressure_history_visits"):
            setattr(branch, name, deepcopy(getattr(self, name)) if include_history else {})
        branch._current_actions = {}
        branch._allow_dummy_owner_preload = False
        # 分支共享只读索引，单独复制推进时会修改的计数与清洁集合。
        for name in ("_process_visits", "_remaining_process_visits", "_remaining_pjob_process_visits",
                     "_remaining_dummy_process_visits", "_pre_cleaned", "_post_cleaned"):
            setattr(branch, name, getattr(self, name).copy())
        return branch

    def feed_rank(self, action):
        """按当前趟入口工步排序，避免同批双持片落腔时再次打乱轮转。"""
        wafer = self._wafer_by_material[action.material_ids[0]]
        entry = self._entry_steps.get((wafer.mat_id, action.stage_index))
        return self._feed_ranks.get((wafer.mat_id, entry), action.wafer_id)

    def _feed_allowed(self, action):
        """只让下一趟离开库存或入口；在途对准和归库不受新发片屏障影响。"""
        if not self.feed_visits or action.kind != 'pick':
            return True
        wafer = self._wafer_by_material[action.material_ids[0]]
        current = action.stage_index
        if action.actor == 'atmosphere':
            if wafer.stages[current].stage_type not in ('source', 'buffer'):
                return True
            pending = lambda index, entry: index < entry
        elif wafer.stages[current].ll_type == 'entry':
            pending = lambda index, entry: index <= entry
        else:
            return True
        for material, step_id in self.feed_visits:
            other = self._wafer_by_material[material]
            entry = next(index for index, stage in enumerate(other.stages)
                         if stage.ll_type == 'entry' and stage.step_id == step_id)
            location = self.state.located(material)
            if location is None:
                continue
            index = self._stage_index(other, location)
            if (action.actor == 'vacuum' and index == entry
                    and location.CurrentModuleName != other.stages[entry].chamber):
                # 第一片已离锁但尚未落腔时，逻辑工步仍停在入口；不能再挡住第二取。
                continue
            if pending(index, entry):
                return material == wafer.mat_id and current <= entry
        return True

    def _preview_primitive_pick(self, reference_action):
        """双臂 backward 首取保留入口真空门，第二次取空后再关门。"""
        action = super()._preview_primitive_pick(reference_action)
        source = self.state.stations[action.source_station]
        robot = self.state.resolve_robot(action.robot)
        if (self.continuous_entry_pick and action.actor == 'vacuum'
                and isinstance(source, LoadLockState) and not any(robot.hands.values())
                and source.occupied_count == BATCH_SIZE):
            moves = tuple(move for move in action.move_preview
                if not (move.get('MoveType') == COMPLETE_MOVE and move.get('Station') == source.name))
            action = replace(action, move_preview=moves,
                finish_time=max(move['EndTime'] for move in moves))
        return action

    def _schedule_pending_batched_loadlock_services(self, station):
        """快照中的未切压半批先保留，由后续固定批规则补齐或收尾。"""
        pending = sum(s.material is not None and s.phase is SlotPhase.UNPROCESSED
                      for s in station.slots.values())
        if pending < BATCH_SIZE:
            return
        super()._schedule_pending_batched_loadlock_services(station)

    def _cohort(self, wafer, index):
        """返回压力搭批范围；跨任务共压不改变逐趟清洁归属和真实发片守卫。"""
        stage = wafer.stages[index]
        owner = stage.dummy_owner
        if not owner and stage.ll_type == 'exit':
            owner = next((previous.dummy_owner for previous in reversed(wafer.stages[:index])
                          if previous.dummy_owner), '')
        if not owner:
            for following in wafer.stages[index:]:
                if following.dummy_owner:
                    owner = following.dummy_owner
                    break
                if following.stage_type == 'source' and following is not stage:
                    break
        return ('continuous-feed',) if self._cross_pjob_pressure_batches else owner or wafer.pjob_name

    def _has_batch_partner(self, material_id, station_name, owner=None):
        """检查同搭批范围内是否还有物理片需要本锁服务，识别合法单片尾批。"""
        wafer = self._wafer_by_material[material_id]
        material = self.state.Materials[material_id]
        index = self._stage_index(wafer, material, material.CurrentModuleName)
        owner = owner or self._cohort(wafer, index)
        next_feed = None
        visits = getattr(self, 'feed_visits', ())
        if visits:
            entry = self._entry_steps.get((material_id, index))
            rank = self._feed_ranks.get((material_id, entry))
            if rank is not None and rank + 1 < len(visits):
                next_feed = visits[rank + 1]
        for other_id, other in self._wafer_by_material.items():
            if other_id == material_id:
                continue
            location = self.state.located(other_id)
            if location is None:
                continue
            current = self._stage_index(other, location)
            for next_index in range(current, len(other.stages)):
                stage = other.stages[next_index]
                if (stage.stage_type == 'loadlock' and station_name in (stage.stations)
                        and self._cohort(other, next_index) == owner
                        and (next_index > current or location.CurrentModuleName == station_name)):
                    if visits and stage.ll_type == 'entry' and (other_id, stage.step_id) != next_feed:
                        # 不能越过待归库的下一趟，拿更后的产品凑满当前 Dummy 半批。
                        continue
                    if visits or material_id in self._action_budget.dummy_materials:
                        # 物理 Dummy 必须先归库才能开始下一趟；不能用仍在回程的
                        # 未来趟次凑当前半批，否则大气完成半批与回库互相等待。
                        prefix = other.stages[current:next_index]
                        if stage.ll_type == 'entry':
                            if any(s.stage_type == 'loadlock' or (s.out_robot and
                                   self._primitive_actor(s.out_robot) == 'vacuum') for s in prefix):
                                continue
                            source = self.state.stations.get(location.CurrentModuleName)
                            if source is not None and is_inventory_station(source) and self._release_is_blocked(other):
                                continue
                        elif any(s.out_robot and self._primitive_actor(s.out_robot) == 'atmosphere' for s in prefix):
                            continue
                        if (stage.ll_type == 'exit' and isinstance(self.state.stations.get(location.CurrentModuleName), LoadLockState)
                                and self.state.stations[location.CurrentModuleName].slots[location.SlotID].phase is SlotPhase.UNPROCESSED):
                            continue
                    return True
        return False

    def _batch_allowed(self, action):
        """禁止已切压批混入新片、半批提前切压及满批停片。"""
        destination = self.state.stations.get(action.destination_station)
        if action.kind == 'place' and isinstance(destination, LoadLockState):
            occupied = [slot for slot in destination.slots.values() if slot.material is not None]
            if any(slot.phase is not SlotPhase.UNPROCESSED for slot in occupied):
                return False
            incoming = self._wafer_by_material[action.material_ids[0]]
            incoming_stage = incoming.stages[action.stage_index + 1]
            incoming_owner = self._cohort(incoming, action.stage_index + 1)
            for slot in occupied:
                previous = self._wafer_by_material[slot.material.material_id]
                previous_index = self._stage_index(previous, slot.material, destination.name)
                previous_direction = previous.stages[previous_index].ll_type
                if (self._cohort(previous, previous_index) != incoming_owner or
                        previous_direction and previous_direction != incoming_stage.ll_type):
                    return False
            if len(occupied) + 1 == BATCH_SIZE:
                return any(m.get('MoveType') == PRESSURE_MOVE and m.get('Station') == destination.name
                           and len(m.get('MatIDList') or []) == BATCH_SIZE for m in action.move_preview)
        for move in action.move_preview:
            members = move.get('MatIDList') or []
            if move.get('MoveType') == PRESSURE_MOVE and len(members) == 1:
                if self._has_batch_partner(members[0], move.get('Station')):
                    return False
        return True

    def _atmosphere_service(self, action):
        """识别大气动作所属的供片或归库批，覆盖 Aligner 中间停靠。"""
        wafer = self._wafer_by_material[action.material_ids[0]]
        index = action.stage_index
        for position in range(index, len(wafer.stages)):
            stage = wafer.stages[position]
            if stage.stage_type == 'loadlock':
                return ('return' if stage.ll_type == 'exit' else 'feed',
                        str(stage.chamber), self._cohort(wafer, position))
            if position > index and stage.stage_type in ('source', 'sink'):
                break
        source = self.state.stations.get(action.source_station)
        if isinstance(source, LoadLockState):
            return ('return', source.name, self._cohort(wafer, index))
        return self.atmosphere_batch or ('return', '', wafer.pjob_name)

    def eligible_actions(self, *, vacuum_filter=None):
        """按当前现场返回固定大气队头或可搜索真空候选。

        返回值引用当前 revision 的合法动作；枚举会更新 Machine 的候选缓存，
        不提交动作。独立资源的开始时刻允许重叠。
        """
        actions = [a for a in self.get_actions() if self._batch_allowed(a) and self._feed_allowed(a)]
        # 两序列只比较服务次序，不能重新选择原模板已承诺的并行加工腔。
        actions = [a for a in actions if not (
            a.actor == 'vacuum' and a.kind in ('place', 'swap')
            and self._wafer_by_material[a.material_ids[0]].cycle_parallel_chamber
            and self._wafer_by_material[a.material_ids[0]].stages[a.stage_index + 1].stage_type == 'process'
            and a.destination_station != self._wafer_by_material[a.material_ids[0]].stages[a.stage_index + 1].chamber
        )]
        atmosphere = [a for a in actions if a.actor == 'atmosphere']
        vacuum = [a for a in actions if a.actor == 'vacuum']
        if vacuum_filter is not None:
            # 先排除序列族不使用的真空服务，再决定独立大气时间线的先后。
            # 否则一个已被禁用的 Swap 会阻挡实际可执行的大气服务。
            vacuum = list(vacuum_filter(vacuum))
        allowed_atmosphere = []
        for action in atmosphere:
            service = self._atmosphere_service(action)
            if service[0] == 'feed':
                inlet = self.state.stations[service[1]]
                occupied = [slot for slot in inlet.slots.values() if slot.material is not None]
                if len(occupied) >= BATCH_SIZE or any(s.phase is not SlotPhase.UNPROCESSED for s in occupied):
                    # Aligner 之前也检查最终入口，避免提前持片堵住出口回收。
                    continue
                if any(self._cohort(self._wafer_by_material[s.material.material_id],
                       self._stage_index(self._wafer_by_material[s.material.material_id], s.material, inlet.name)) != service[2]
                       for s in occupied):
                    continue
            allowed_atmosphere.append(action)
        atmosphere = allowed_atmosphere
        if atmosphere:
            held = {m.material_id for r in self.state.robots.values()
                    if self._primitive_actor(r.name) == 'atmosphere'
                    for m in r.hands.values() if m is not None}
            if held:
                atmosphere = [a for a in atmosphere if a.material_ids[0] in held]
            elif self.atmosphere_batch and self.atmosphere_remaining:
                matching = [a for a in atmosphere if self._atmosphere_service(a) == self.atmosphere_batch]
                if matching:
                    atmosphere = matching
                else:
                    # 本批剩余片尚在真空侧时，不改选其它大气批。
                    atmosphere = []
        head = min(atmosphere, key=lambda a: (a.earliest_start,
                   self._atmosphere_service(a)[0] != 'return', a.wafer_id,
                   a.finish_time, a.destination_slot or 0), default=None)
        if head is not None and (not vacuum or head.earliest_start <= min(a.earliest_start for a in vacuum) + TIME_TOLERANCE):
            return (head,)
        if vacuum:
            # 槽位对称候选只保留同一动作身份中最早的一项；动作次序仍全部参与选择。
            return tuple(vacuum)
        return (head,) if head else ()

    def apply_action(self, action_id):
        """提交物理动作，并在真正完成大气搬运后推进固定服务批。"""
        action = self._current_actions[action_id]
        service = self._atmosphere_service(action) if action.actor == 'atmosphere' else None
        if service and (self.atmosphere_batch is None or self.atmosphere_remaining == 0):
            self.atmosphere_batch = service
            pressure_lock = self.state.stations.get(service[1])
            occupied = sum(s.material is not None for s in pressure_lock.slots.values()) if pressure_lock else 0
            self.atmosphere_remaining = BATCH_SIZE - occupied if service[0] == 'feed' else max(1, occupied)
        result = super().apply_action(action_id)
        if service:
            station = self.state.stations.get(action.destination_station)
            finished = action.kind == 'place' and (
                isinstance(station, LoadLockState) or
                (station is not None and station.station_type in ('LoadPort', 'DummyPort')))
            if finished:
                self.atmosphere_remaining -= 1
                if (self.atmosphere_remaining and isinstance(station, LoadLockState)
                        and not self._has_batch_partner(action.material_ids[0], station.name)):
                    self.atmosphere_remaining = 0
                if self.atmosphere_remaining and service[0] == 'return':
                    # 归库后按原出口判断该任务是否仍有下一片，合法尾批不占住大气队列。
                    if not self._has_batch_partner(action.material_ids[0], service[1], service[2]):
                        self.atmosphere_remaining = 0
                if self.atmosphere_remaining == 0:
                    self.atmosphere_batch = None
        return result
