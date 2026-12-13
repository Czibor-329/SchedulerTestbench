"""原子动作的 FIFO 前沿和排空容量预算。"""
from __future__ import annotations
from src.machine.dispatch import _matching_specs, _material_order, product_fifo
from collections import defaultdict
from typing import Any


class DrainBudget:
    """编译静态下一跳，复用小状态排空证书，避免 fork 整台 Machine。"""

    def __init__(self, machine):
        """固定资源、候选槽、手槽容量和产品 FIFO 队列。"""
        self.task = machine.task
        self.wafers = tuple(machine.task.wafers)
        self.offsets = tuple(2 * wafer.resume_stage_index for wafer in self.wafers)
        self.by_material = {w.mat_id: index for index, w in enumerate(self.wafers)}
        self.robot_node = {name: -index - 1 for index, name in enumerate(machine.state.robots)}
        self.capacities = {self.robot_node[name]: len(robot.hands) for name, robot in machine.state.robots.items()}
        self.swap = {self.robot_node[name] for name, robot in machine.state.robots.items() if robot.can_swap}
        self.slots = {(name, slot): index for index, (name, slot) in enumerate(
            (name, slot) for name, station in machine.state.stations.items() for slot in station.slots)}
        self.targets = {}
        self.transports = {}
        self.end = {}
        self.process = {}
        self.dummy = {}
        self.no_swap_departures = set()
        last_visits = {}
        for token, wafer in enumerate(self.wafers):
            is_dummy = wafer.is_dummy
            for stage_index, stage in enumerate(wafer.stages):
                self.end[token, stage_index] = stage_index == len(wafer.stages) - 1 or (
                    stage_index > 0 and (stage.stage_type == "source" or (
                        is_dummy and stage.stage_type == "buffer" and stage.chamber == wafer.stages[0].chamber)))
                self.process[token, stage_index] = stage.stage_type == "process"
                if stage.dummy_owner:
                    self.dummy[token, stage_index] = (stage.dummy_owner, stage.chamber)
                    if _matching_specs(self.task.dummy_wac, stage.dummy_owner, stage.chamber):
                        self.no_swap_departures.add((token, stage_index))
                elif stage.stage_type == "process":
                    key = (wafer.pjob_name, stage.chamber)
                    old = last_visits.get(key)
                    if old is None or (_material_order(wafer), stage_index) > (_material_order(self.wafers[old[0]]), old[1]):
                        last_visits[key] = (token, stage_index)
                if stage_index >= len(wafer.transports):
                    continue
                self.transports[token, stage_index] = self.robot_node[wafer.transports[stage_index]]
                following = wafer.stages[stage_index + 1]
                targets = []
                for name in machine._path_stage_destinations(wafer, following):
                    is_return = following.stage_type == "sink" or (is_dummy and following.chamber == wafer.stages[0].chamber)
                    slots = ((following.slot + 1,) if is_return else
                             following.slot_options_by_chamber.get(name) or (following.slot + 1,))
                    targets.extend(self.slots[name, slot] for slot in slots if (name, slot) in self.slots)
                self.targets[token, stage_index] = tuple(targets)
        if not machine._uses_per_pm_job_boundary():
            for (owner, chamber), visit in last_visits.items():
                if _matching_specs(self.task.post_clean, owner, chamber):
                    self.no_swap_departures.add(visit)
        self.predecessors = {self.by_material[mid]: self.by_material[prior]
                             for mid, prior in machine._action_budget.predecessor.items()}
        self.node_names = {node: name for (name, _), node in self.slots.items()}
        self.loadlock_nodes = {node for (name, _), node in self.slots.items()
                               if machine.state.stations[name].is_load_lock}
        self.cache = {}
        self.safe_states = set()
        self.safe_windows = set()
        classes, self.route_classes = {}, {}
        for token, wafer in enumerate(self.wafers):
            signature = tuple(
                (self.transports[token, index],
                 ("sink",) if self.end[token, index + 1] else self.targets[token, index],
                 self.process[token, index + 1], (token, index + 1) in self.no_swap_departures)
                for index in range(len(wafer.transports))
            )
            self.route_classes[token] = classes.setdefault(signature, len(classes))
        self.product_tokens = set(range(len(self.wafers))) - {token for token, _ in self.dummy}
        self.product_requirements = {token: tuple((self.wafers[token].pjob_name, stage.chamber)
                                                  for stage in self.wafers[token].stages if stage.stage_type == "process")
                                     for token in self.product_tokens}

    def prepare(self, machine):
        """提取本 revision 的在制片、路线进度及不可移动外部占用。"""
        revision = (id(machine), machine.revision, machine.state.revision)
        if getattr(self, "revision", None) == revision:
            return
        self.revision = revision
        positions = []
        progress = {}
        absolute_progress = machine._action_budget.progress(machine)
        blocked_nodes = set()
        blocked_hands = {}
        for material_id, material in machine.state.Materials.items():
            owner, slot = material.CurrentModuleName, material.SlotID
            held = owner in self.robot_node
            if not held and owner not in machine.state.stations:
                continue
            token = self.by_material.get(material_id)
            if token is None:
                if held:
                    node = self.robot_node[owner]
                    blocked_hands[node] = blocked_hands.get(node, 0) + 1
                else:
                    blocked_nodes.add(self.slots[owner, slot])
                continue
            wafer = self.wafers[token]
            half = absolute_progress[material_id] - self.offsets[token]
            index = half // 2
            progress[token] = half
            if not held and ((index == 0 and not wafer.already_released and not wafer.resume_stage_index)
                                      or self.end[token, index]):
                continue
            node = self.robot_node[owner] if held else self.slots[owner, slot]
            positions.append((token, half, node))
        external = (frozenset(blocked_nodes), tuple(sorted(blocked_hands.items())))
        if getattr(self, "external", None) != external:
            self.safe_states.clear()
            self.safe_windows.clear()
        self.external = external
        self.blocked_nodes = blocked_nodes
        self.blocked_hands = blocked_hands
        self.initial = tuple(sorted(positions))
        self.initial_tokens = {token for token, _, _ in self.initial}
        self.progress = progress
        # 只依赖实际未完成的 Dummy 访问；后续另一 PJob 的归库复用不参与本次排空。
        requirements = {}
        for (token, index), owner_pm in self.dummy.items():
            if progress.get(token, 0) <= 2 * index:
                requirements.setdefault(owner_pm, []).append((token, 2 * index + 1))
        self.requirements = requirements
        self.canonical_tokens = {token for token in self.product_tokens
                                 if not any(key in requirements for key in self.product_requirements[token])}
        self.drained_progress = dict(progress)
        for token, half, _ in self.initial:
            index = half // 2 + 1
            while not self.end[token, index]:
                index += 1
            self.drained_progress[token] = 2 * index
        self.cache = {}

    def allows(self, action):
        """投影一个已满足物理条件的候选，查找有限的安全排空证书。"""
        positions = {token: (half, node) for token, half, node in self.initial}
        token = self.by_material[action.material_ids[0]]
        if action.kind == "pick":
            positions[token] = (2 * action.stage_index + 1, self.robot_node[action.robot])
        else:
            index = action.stage_index + 1
            if self.end[token, index]:
                positions.pop(token, None)
            else:
                positions[token] = (2 * index, self.slots[action.destination_station, action.destination_slot])
            for material_id in action.material_ids[1:]:
                other = self.by_material[material_id]
                half = positions[other][0]
                positions[other] = (half + 1, self.robot_node[action.robot])
        state = tuple(sorted((token, half, node) for token, (half, node) in positions.items()))
        return self._drains(state)

    def _certificate_key(self, state):
        """对已完成 Dummy 义务的产品窗口按相对 FIFO 身份复用排空证书。

        原槽回盒各占独立槽，终点不再进入资源环；其余候选槽、Robot、路线
        和前驱关系全部保留在键中。带片清洁窗口仍使用逐状态精确预演。
        """
        if any(token not in self.canonical_tokens for token, _, _ in state):
            return None
        indexes = {token: index for index, (token, _, _) in enumerate(state)}
        keys = []
        for token, half, node in state:
            prior = self.predecessors.get(token)
            if prior in indexes:
                preceding = ("active", indexes[prior])
            elif prior is None or self.progress.get(prior, 0) > 0:
                preceding = ("done",)
            else:
                preceding = ("waiting", self.progress.get(prior, 0))
            keys.append((half, node, self.offsets[token], self.route_classes[token], preceding))
        return tuple(keys)

    def _drains(self, state):
        """按下游优先搜索单调状态图；成功和失败都按完整标识缓存。"""
        if not state or state in self.safe_states:
            return True
        certificate = self._certificate_key(state)
        if certificate is not None and certificate in self.safe_windows:
            return True
        if state not in self.cache:
            self.cache[state] = self._find_drain(state)
            if self.cache[state]:
                self.safe_states.add(state)
                if certificate is not None:
                    self.safe_windows.add(certificate)
        return self.cache[state]

    def _find_drain(self, state):
        by_token = {token: half for token, half, _ in state}
        occupied = {node: index for index, (_, _, node) in enumerate(state) if node >= 0}
        counts = dict(self.blocked_hands)
        for _, _, node in state:
            if node < 0:
                counts[node] = counts.get(node, 0) + 1

        def ordered(token, half, changes=()):
            """半步推进不得新增产品 FIFO 超片，Dummy 不参与产品队列。"""
            prior = self.predecessors.get(token)
            if prior is None:
                return True
            if self.progress.get(prior, 0) + self.offsets[prior] < self.progress.get(token, 0) + self.offsets[token]:
                return True
            for changed, changed_half in changes:
                if changed == prior:
                    return changed_half + self.offsets[prior] >= half + self.offsets[token]
            prior_half = by_token.get(prior)
            if prior_half is None:
                prior_half = (2 * len(self.wafers[prior].stages)
                              if prior in self.initial_tokens or self.progress.get(prior, 0) > 0
                              else self.progress.get(prior, 0))
            return prior_half + self.offsets[prior] >= half + self.offsets[token]

        def clean_ready(token, next_index, node, outgoing=None):
            """产品进 PM 前需完成本腔全部 Dummy 访问，最后一次离腔可由 Swap 完成。"""
            if not self.process[token, next_index] or (token, next_index) in self.dummy:
                return True
            key = (self.wafers[token].pjob_name, self.node_names[node])
            for dummy, required in self.requirements.get(key, ()):
                half = by_token.get(dummy)
                if half is None:
                    if self.drained_progress.get(dummy, 0) < required:
                        return False
                    continue
                if half + (dummy == outgoing) < required:
                    return False
            return True

        def can_swap(robot, destination, reserved_hands):
            if destination in self.loadlock_nodes or robot not in self.swap:
                return False
            other, progress, _ = state[occupied[destination]]
            visit_key = other, progress // 2
            return (counts.get(robot, 0) + reserved_hands < self.capacities[robot]
                    and visit_key not in self.no_swap_departures and self.transports.get(visit_key) == robot)

        def visit(index, half, node, outgoing_index=None, outgoing_node=None):
            """创建只含位置和路线进度的后继，不拷贝路线、物料或 Move。"""
            token = state[index][0]
            successor = list(state)
            successor[index] = (token, half, node)
            if outgoing_index is not None:
                other, old_half, _ = state[outgoing_index]
                successor[outgoing_index] = (other, old_half + 1, outgoing_node)
            if half % 2 == 0 and self.end[token, half // 2]:
                successor.pop(index)
            return self._drains(tuple(successor))

        # 先处理已持片与下游片，可在常见安全状态中线性找到排空证书。
        order = sorted(range(len(state)), key=lambda index: (state[index][1] % 2, state[index][1], -state[index][0]), reverse=True)
        for position in order:
            token, half, node = state[position]
            index = half // 2
            robot = self.transports.get((token, index))
            if robot is None:
                continue
            if half % 2 == 0:
                if counts.get(robot, 0) >= self.capacities[robot] or not ordered(token, half + 1):
                    continue
                # Machine Pick 来自至少一个可完成的搬运参考；最后一只空手
                # 不能被一个下一站全满的独立取片占住。
                if not any(d not in self.blocked_nodes and (d not in occupied or d == node or can_swap(robot, d, 1))
                           for d in self.targets[token, index]):
                    continue
                if visit(position, half + 1, robot):
                    return True
                continue
            for destination in self.targets[token, index]:
                if destination in self.blocked_nodes:
                    continue
                outgoing_index = occupied.get(destination)
                if outgoing_index is None:
                    if ordered(token, half + 1) and clean_ready(token, index + 1, destination) and visit(position, half + 1, destination):
                        return True
                    continue
                if not can_swap(robot, destination, 0):
                    continue
                other, other_half, _ = state[outgoing_index]
                changes = ((token, half + 1), (other, other_half + 1))
                if not all(ordered(item, value, changes) for item, value in changes):
                    continue
                if clean_ready(token, index + 1, destination, other) and visit(position, half + 1, destination, outgoing_index, robot):
                    return True
        return False


class ActionBudgetShield:
    """缓存静态 FIFO 邻接关系，并按当前占用计算原子动作预算。"""

    def __init__(self, task: Any) -> None:
        """按业务队列建立前后片索引；Dummy 清洁资源不参与产品超片比较。"""
        self.wafers = {w.mat_id: w for w in task.wafers}
        self.dummy_materials = {w.mat_id for w in task.wafers if w.is_dummy}
        self._progress_revision = None
        self._progress = {}
        self.end_progress = {w.mat_id: 2 * (w.resume_stage_index + len(w.stages) - 1) for w in task.wafers}
        self.predecessor = {after: before for before, after in product_fifo(task.wafers)}
        self.dummy_visits = defaultdict(list)
        for wafer in task.wafers:
            for index, stage in enumerate(wafer.stages):
                if stage.stage_type == "process" and stage.dummy_owner:
                    self.dummy_visits[stage.dummy_owner].append((wafer.mat_id, index, stage.chamber))

    def primary_allowed(self, material_id: Any, progress: dict) -> bool:
        """在昂贵定时前检查产品前沿及尚未入锁的前置 Dummy 访问。"""
        wafer = self.wafers[material_id]
        previous = self.predecessor.get(material_id)
        if previous is not None and progress[previous] == progress[material_id]:
            return False
        index = progress[material_id] // 2 - wafer.resume_stage_index
        if (material_id not in self.dummy_materials and index == 0 and wafer.resume_stage_index == 0
            and not all(progress[dummy] >= 2 * (self.wafers[dummy].resume_stage_index + visit - 1)
                        for dummy, visit, _ in self.dummy_visits.get(wafer.pjob_name, ()))):
            return False
        return True

    def progress(self, machine: Any) -> dict[Any, int]:
        """用半步整数表示产品路线进度，兼容重算后的裁剪起点。"""
        revision = (id(machine), machine.revision, machine.state.revision)
        if self._progress_revision == revision:
            return self._progress
        result = {mid: self._material_progress(machine, wafer) for mid, wafer in self.wafers.items()}
        self._progress_revision = revision
        self._progress = result
        return result

    @staticmethod
    def _material_progress(machine, wafer):
        material = machine.state.located(wafer.mat_id)
        if material is None:
            return 2 * (wafer.resume_stage_index + len(wafer.stages))
        index = machine._stage_index(wafer, material)
        return 2 * (wafer.resume_stage_index + index) + (material.CurrentModuleName in machine.state.robots)

    def committed(self, machine: Any, material_ids: tuple) -> None:
        """原子提交后只更新实际搬运片；现场重载仍由 revision 失效重建。"""
        if self._progress_revision is None or self._progress_revision[:2] != (id(machine), machine.revision - 1):
            self._progress_revision = None
            return
        for material_id in material_ids:
            wafer = self.wafers.get(material_id)
            material = machine.state.Materials.get(material_id)
            if wafer is None or material is None:
                self._progress_revision = None
                return
            self._progress[material_id] = self._material_progress(machine, wafer)
        self._progress_revision = (id(machine), machine.revision, machine.state.revision)

    def filter(self, machine: Any, actions: list) -> list:
        """在策略读取前过滤动作，返回保留候选并记录稳定拒绝码。"""
        progress = self.progress(machine)
        if not hasattr(self, "drain"):
            self.drain = DrainBudget(machine)
        self.drain.prepare(machine)
        retained = []
        for action in actions:
            changed = {}
            for index, material_id in enumerate(action.material_ids):
                if material_id not in progress:
                    continue
                before = progress[material_id]
                changed[material_id] = (
                    before + 1 if action.kind == "pick" or index > 0
                    else 2 * (self.wafers[material_id].resume_stage_index + action.stage_index + 1)
                )
            overtakes = any(changed.get(prior, progress[prior]) < after and progress[prior] >= progress[mid]
                            for mid, after in changed.items() if (prior := self.predecessor.get(mid)) is not None)
            if overtakes or not self.drain.allows(action):
                continue
            retained.append(action)
        return retained
