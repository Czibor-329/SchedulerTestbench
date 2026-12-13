"""Cycle 单片循环策略的原子动作选择器。

本模块把 :mod:`src.planning.flow` 生成的宏动作计划执行到
共享物理内核上。策略只看见 Machine 当前合法的 Pick、Place、Swap 候选，从中
挑出与各机器人宏步骤队列队头一致的那一个；门、移动、压力转换、加工时长与资源
互斥仍由 :mod:`src.machine.engine` 负责。

关键约定：

- 默认 ATM/VAC 两条队列，级联增加后区 VAC；每台机器人各有独立的宏步骤游标，互不锁步。每次决策同时考察全部队头，
  选择资源日历上最早可开始的那一个，因此 ATM/压力服务能够与 VAC 的后续
  加工腔动作重叠。
- 游标只在动作真正提交后推进（``on_action_applied``），仅提出请求不推进。
- 原子内核分别提交“从 LoadLock 取生片”与“在加工腔换片”，Swap 要求新片
  已经在手，取片与换片分别提交。
  ATM 是单臂机器人，不得获得等价换片能力。
- 目标 PM 在取出旧片后需要空腔清洁时，内核可能只提供分开的 Pick 与 Place。
  控制器为该宏换片保留分步交接上下文：先提交取旧片，清洁完成后再提交放
  新片，期间不把宏步骤标记为完成，也不插入其它 VAC 产品搬运。
- 队头都不可执行且没有任何候选能解除等待时，抛出
  :class:`CycleTemplateInfeasibleError` 并附带游标与状态证据，不无限空转。
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple
from src.planning.flow import OPERATION_PICK, OPERATION_PLACE, OPERATION_SWAP, PHASE_DRAIN, CyclePlan, CycleStep
from src.planning.topology import LOCK_MODE_DEDICATED, LOCK_MODE_SINGLE
from src.machine.state import SlotPhase
from src.protocol import PRE_PREPARE_MOVE, RobotAction


HANDOFF_NONE = ""
HANDOFF_START = "start"
HANDOFF_FINISH = "finish"

# 清洁交接子阶段：已取出旧片、等待空腔清洁完成后放入新片。
HANDOFF_PHASE_PICKED = "picked-outgoing"


class CycleTemplateInfeasibleError(RuntimeError):
    """固定循环模板在当前输入与物理约束下无法继续推进。

    异常消息包含各机器人的宏步骤游标、队头期望动作与当前候选摘要，
    便于直接定位是加工未完成、压力未就绪还是模板本身不适用。
    """


@dataclass
class _RobotQueue:
    """一台机器人的宏步骤队列与执行游标。"""

    robot: str
    steps: Tuple[CycleStep, ...]
    cursor: int = 0

    @property
    def finished(self) -> bool:
        """队列是否已全部提交。"""
        return self.cursor >= len(self.steps)

    @property
    def head(self) -> Optional[CycleStep]:
        """返回当前待执行的宏步骤。"""
        return None if self.finished else self.steps[self.cursor]


@dataclass
class _Match:
    """已选原子动作，以及提交后需要推进的宏步骤。"""

    action: RobotAction
    step: CycleStep
    handoff: str = HANDOFF_NONE


def _matches(step, action, operation, wafers=None):
    if action.kind != operation:
        return False
    picking = operation == OPERATION_PICK
    station = action.source_station if picking else action.destination_station
    material = step.outgoing if picking else step.incoming
    ids = (step.incoming, step.outgoing) if operation == OPERATION_SWAP else (material,)
    if tuple(action.material_ids or ()) != ids:
        return False
    if str(station or "") == step.station:
        return True
    if wafers is None or operation == OPERATION_SWAP:
        return False
    # ATM 缓冲站可选择同一工序授权的其它空槽。
    stage = wafers[material].stages[int(action.stage_index) + int(not picking)]
    candidates = stage.stations
    return stage.stage_type == "buffer" and step.station in candidates and station in candidates


class CycleSelector:
    """按固定单片循环模板从原子候选中选择动作的策略选择器。

    :param plan: 已生成的宏动作计划。
    """

    # 原子动作模式下驱动层不再叠加公用派工排序；本策略自行保证发片顺序。

    def diagnostics(self):
        return {
            "committedMacroStepCount": self.committed_step_count,
            "mergedPickSwapCount": self.merged_swap_count,
            "cleanHandoffCount": self.clean_handoff_count,
            "cleanHandoffOverlapActionCount": self.clean_handoff_overlap_action_count,
            "singleRobotWaitDecisionCount": self.wait_count,
        }

    def __init__(self, plan: CyclePlan, *, pressure_batch_visits=None) -> None:
        self._plan = plan
        self._pressure_batch_visits = pressure_batch_visits
        topology = plan.topology
        # 角色约束：ATM 是单臂机器人，队列里不允许出现换片，也不允许出现
        # 需要同时持有两片的合并事务。这里在构造时就拒绝，避免计划层的
        # 回归被通用匹配器放行成物理上不可能的动作。
        self._single_arm_robot = str(topology.atmosphere_robot)
        for step in plan.atmosphere_steps:
            if step.operation == OPERATION_SWAP:
                raise CycleTemplateInfeasibleError(
                    f"单臂 ATM {self._single_arm_robot} 的宏计划出现换片步骤："
                    f"{step.describe()}（步骤 {step.index}）"
                )
        queues = {topology.vacuum_robot: plan.vacuum_steps, topology.atmosphere_robot: plan.atmosphere_steps,
                  **plan.additional_robot_steps}
        self._queues = {robot: _RobotQueue(robot, steps) for robot, steps in queues.items()}
        self._pressure_batches = {(lock, frozenset(members)) for lock, members in plan.pressure_batches}
        self._single_slots = set(topology.cascade_bridges)
        if topology.lock_mode == LOCK_MODE_SINGLE:
            self._single_slots.update(topology.pressure_domains)
        self._pending: Optional[_Match] = None
        self._released_feed_round = 0
        self.committed_step_count = 0
        self.merged_swap_count = 0
        self.wait_count = 0
        self.clean_handoff_count = 0
        self.clean_handoff_overlap_action_count = 0
        self._handoffs: Dict[str, CycleStep] = {}

    # ------------------------------------------------------------------ #
    # 诊断
    # ------------------------------------------------------------------ #
    def cursors(self) -> Mapping[str, int]:
        """返回两台机器人的当前宏步骤游标。"""
        return {robot: queue.cursor for robot, queue in self._queues.items()}

    @property
    def unfinished_robots(self) -> Tuple[str, ...]:
        """返回宏步骤尚未执行完的机器人。"""
        return tuple(robot for robot, queue in self._queues.items() if not queue.finished)

    # ------------------------------------------------------------------ #
    # 选择
    # ------------------------------------------------------------------ #
    def _match_queue(
        self,
        queue: _RobotQueue,
        actions: Sequence[Any],
        wafers: Any = None,
    ) -> Optional[_Match]:
        """在候选中寻找与某机器人队头一致的动作。

        依次匹配当前队头与合法原子动作；没有匹配说明该队头
        当前不可执行，应等待相关事件。wafers 为按物料 ID 索引的原始路线，
        仅用于核对 ATM 的 Buffer 候选，不修改固定 PM、锁或原盒目标。
        """
        head = queue.head
        if head is None:
            return None
        if (queue.robot == self._single_arm_robot
                and self._queues[self._plan.topology.vacuum_robot].cursor
                < self._plan.atmosphere_vacuum_releases.get(head.index, 0)):
            # 卸/补服务将空锁留给本轮成品；释放前不能借另一物理槽提前供片。
            return None
        if (self._plan.topology.lock_mode in (LOCK_MODE_DEDICATED, LOCK_MODE_SINGLE)
                and queue.robot == self._single_arm_robot
                and head.phase != PHASE_DRAIN
                and head.feed_round > self._released_feed_round):
            # 下一批供片须等对应 VAC 取空入口已提交。单片模式逐片释放，
            # 双片模式同批共用上一批末片的轮号，不能凭空槽提前混入新批。
            return None
        if queue.robot in self._handoffs:
            operations = [(OPERATION_PLACE, HANDOFF_FINISH)]
        elif head.operation == OPERATION_SWAP and queue.robot != self._single_arm_robot:
            operations = [(OPERATION_SWAP, HANDOFF_NONE), (OPERATION_PICK, HANDOFF_START)]
        else:
            operations = [(head.operation, HANDOFF_NONE)]
        for operation, handoff in operations:
            for action in actions:
                if str(action.robot) == queue.robot and _matches(head, action, operation,
                        wafers if queue.robot == self._single_arm_robot else None):
                    return _Match(action, head, handoff)
        return None

    def choose(self, machine: Any, actions: Sequence[Any]) -> str:
        """从原子候选中返回下一个应提交的 ``action_id``。

        两个队头都可执行时选择最早可开始的那一个，使 ATM、压力服务与 VAC
        的加工腔动作按各自资源日历并行；只有一个可执行时推进它并记一次等待。

        :param machine: 当前 Machine，只读取槽位占用。
        :param actions: 当前合法的 Pick、Place、Swap 候选。
        :return: 选中的原子动作 ID。
        :raises CycleTemplateInfeasibleError: 两个队头都无法推进。
        """
        state = machine.state
        # 单锁和级联桥每次只接收一片。
        if self._single_slots:
            actions = [action for action in actions if not (
                action.kind == OPERATION_PLACE and action.destination_station in self._single_slots
                and any(slot.material is not None for slot in state.stations[action.destination_station].slots.values())
            )]
        if self._plan.loadlock_batch_size > 1:
            actions = self._filter_batch_actions(state, actions, machine._wafer_by_material)
        matches = [m for queue in self._queues.values() if (m := self._match_queue(queue, actions, machine._wafer_by_material))]
        if not matches:
            raise CycleTemplateInfeasibleError(self._infeasible_report(machine, actions))
        if len(matches) < len(self.unfinished_robots):
            self.wait_count += 1
        selected = min(matches, key=lambda m: (m.action.earliest_start, m.action.finish_time, m.action.robot))
        self._pending = selected
        return selected.action.action_id

    def _filter_batch_actions(self, state, actions, wafers):
        """仅放行完整批压力预览；已切压批须取空后才允许同锁新增物料。"""
        domains = self._plan.topology.pressure_domains

        def authorized(move):
            members = frozenset(move.get("MatIDList") or ())
            station = str(move.get("ModuleName") or move.get("Station") or "")
            if move.get("MoveType") != PRE_PREPARE_MOVE or not members or station not in domains:
                return True
            if (station, members) not in self._pressure_batches:
                return False
            if self._pressure_batch_visits is None:
                return True
            # 同一物理 Dummy 的后续单片尾批不能授权当前双片批提前切压。
            visits = frozenset((material, next(stage.step_id
                for stage in wafers[material].stages[state.Materials[material].step_id:]
                if stage.chamber == station)) for material in members)
            return (station, visits) in self._pressure_batch_visits

        allowed = []
        for action in actions:
            if action.destination_station in domains:
                target = state.stations.get(action.destination_station)
                if target is not None and any(slot.material is not None and slot.phase is not SlotPhase.UNPROCESSED
                                              for slot in target.slots.values()):
                    continue
            if all(authorized(move) for move in action.move_preview):
                allowed.append(action)
        # 同一放片若已有合法的满批即刻切压候选，不能选择工期较短的停片
        # 版本；否则压力会拖到另一台机器人之后来取片时才被动触发。
        def place_key(action):
            return action.robot, action.material_ids, action.destination_station, action.destination_slot

        def immediate(action):
            return any(move.get("MoveType") == PRE_PREPARE_MOVE and move.get("MatIDList")
                       and str(move.get("ModuleName") or move.get("Station") or "") == action.destination_station
                       for move in action.move_preview)

        serviced = {place_key(a) for a in allowed if a.kind == OPERATION_PLACE and immediate(a)}
        return [a for a in allowed if a.kind != OPERATION_PLACE or place_key(a) not in serviced or immediate(a)]

    def on_action_applied(self, action: Any) -> None:
        """动作真正提交后推进宏步骤游标。

        仅在提交边界推进，避免把“已提出请求”当成“晶圆已经移动”。
        """
        pending = self._pending
        self._pending = None
        if pending is None:
            return
        if str(action.action_id) != pending.action.action_id:
            raise CycleTemplateInfeasibleError(
                "提交的原子动作与本策略选择的不一致："
                f"期望 {pending.action.action_id}，实际 {action.action_id}"
            )
        robot = pending.action.robot
        queue = self._queues[robot]
        if pending.handoff == HANDOFF_START:
            self._handoffs[robot] = pending.step
            return
        if pending.handoff == HANDOFF_FINISH:
            self._handoffs.pop(robot, None)
            self.clean_handoff_count += 1
        queue.cursor += 1
        self.committed_step_count += 1
        self._release_feed_for_step(pending.step)

    def _release_feed_for_step(self, step: CycleStep) -> None:
        """VAC 取空入口锁后释放对应供片轮，让 ATM 可以补下一批。"""
        if (self._plan.topology.lock_mode in (LOCK_MODE_DEDICATED, LOCK_MODE_SINGLE)
                and step.robot == self._plan.topology.vacuum_robot
                and step.station == self._plan.topology.pressure_domains[0]
                and step.operation == OPERATION_PICK):
            self._released_feed_round = max(self._released_feed_round, step.feed_round)

    # ------------------------------------------------------------------ #
    # 失败报告
    # ------------------------------------------------------------------ #
    def _infeasible_report(self, machine: Any, actions: Sequence[Any]) -> str:
        """生成可复现的推进失败报告。

        报告包含两台机器人的游标、队头期望动作、当前候选摘要和相关物料位置，
        用于区分“等待加工/压力”与“模板在当前约束下不可行”。
        """
        lines = ["单片循环模板无法继续推进："]
        for robot, queue in sorted(self._queues.items()):
            head = queue.head
            lines.append(
                f"  {robot} 游标 {queue.cursor}/{len(queue.steps)}"
                + (f"，期望 {head.describe()}（阶段 {head.phase}，"
                   f"第 {head.feed_round} 轮）" if head is not None else "，已完成")
            )
        lines.append(f"  当前候选 {len(actions)} 个：")
        for action in list(actions)[:12]:
            lines.append(
                f"    {action.robot} {action.kind} 物料 {list(action.material_ids)}"
                f" {action.source_station or '持片'} -> {action.destination_station}"
            )
        for robot, step in self._handoffs.items():
            lines.append(
                f"  {robot} 清洁交接子阶段 {HANDOFF_PHASE_PICKED}："
                f"已取旧片 {step.outgoing}，等待放入 {step.incoming} 到 {step.station}"
            )
        topology = self._plan.topology
        visible = set(topology.pressure_domains) | set(topology.cascade_bridges)
        for name in sorted(visible & machine.state.stations.keys()):
            station = machine.state.stations[name]
            pending, seconds, until = machine._pending_clean_status(station)
            if pending or until > machine.current_time:
                slots = {i: s.material.material_id if s.material is not None else None
                         for i, s in sorted(station.slots.items())}
                lines.append(f"  站点 {name} pending_empty_clean={pending} cleaning_until={until}"
                             f" pending_clean_seconds={seconds} slots={slots}")
        interesting = (mid for queue in self._queues.values() if queue.head
                       for mid in (queue.head.incoming, queue.head.outgoing) if mid is not None)
        for material_id in interesting:
            location = machine.state.located(material_id)
            if location is None:
                continue
            name, slot_id = location.CurrentModuleName, location.SlotID
            kind = "robot" if name in machine.state.robots else "station"
            phase = machine.state.stations[name].slots[slot_id].phase if kind == "station" else None
            if kind == "robot":
                label, ready = "held", machine.state.robots[name].busy_until
            elif name in visible:
                label, ready = phase.value, machine.state.stations[name].slots[slot_id].busy_until
            else:
                continue
            lines.append(f"  物料 {material_id} 位于 {name} 槽 {slot_id}，阶段 {label}，可用时刻 {float(ready)}")
        return "\n".join(lines)
