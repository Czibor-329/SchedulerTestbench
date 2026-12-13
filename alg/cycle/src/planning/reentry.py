"""重入产品的物理 PM 相位表，不维护运行现场或计算物理时间。

把同腔、首尾回访、重复串行环和双通道四工序识别为确定性启动及循环。
每个相位用各物理 PM 中产品已进入的工序数标识；实际 MatID、清洁和重算
由 reentry_flow 绑定，不能把一次物理 PM 重访解释成额外槽位。
"""
from __future__ import annotations
from src.machine.dispatch import product_fifo
from src.machine.cleaning import counter_key, restore_process_counters
from src.machine.state import MachineState
from src.planning.flow import (
    CyclePlan, _VacuumChain, _StepWriter, _build_atmosphere_plan,
    _supply, _collect, _write_atmosphere_return, PHASE_SUPPLY, PHASE_STARTUP, PHASE_STEADY,
    PHASE_DRAIN,
)
from src.planning.topology import CycleUnsupported, LOCK_MODE_SHARED
import json
from pathlib import Path
from dataclasses import dataclass


FEED = '@feed'
DELIVER = '@deliver'
EXCHANGE = '@exchange'


@dataclass(frozen=True)
class ReentryPhase:
    """一个空手起止相位：前态工序向量、取片源、后续接力站和服务腔序。"""

    signature: tuple[int, ...]
    source: str
    targets: tuple[str, ...]
    service_chambers: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReentryTemplate:
    """已识别的路线族；chambers 顺序决定 signature 的物理资源顺序。"""

    chambers: tuple[str, ...]
    startup_depths: tuple[int, ...]
    phases: tuple[ReentryPhase, ...]
    name: str


_PHASE_TABLE = json.loads(Path(__file__).with_name("reentry_phases.json").read_text(encoding="utf-8"))


def _table_template(groups, assignment_phase):
    # 路线按物理腔首次出现的次序编号；同组内从当前轮转位置绑定腔名。
    chambers = tuple(dict.fromkeys(name for group in groups for name in group))
    shape = [[chambers.index(name) for name in group] for group in groups]
    for name, spec in _PHASE_TABLE.items():
        if shape != spec["route"]:
            continue
        ordered = []
        for group in dict.fromkeys(groups):
            offset = assignment_phase % len(group)
            ordered.extend(group[offset:] + group[:offset])
        def bind(station):
            return ordered[station] if isinstance(station, int) else station
        phases = tuple(ReentryPhase(tuple(signature), bind(source), tuple(map(bind, targets)), tuple(map(bind, service)))
                       for signature, source, targets, service in spec["phases"])
        return ReentryTemplate(tuple(ordered), tuple(spec["startup_depths"]), phases, name)
    return None


def identify_reentry_template(topology):
    """从参考 PM 候选生成相位表；未开放形态返回 None，保留原逐片协议。"""
    groups = tuple(tuple(node.chambers) for node in topology.process_nodes)
    fixed = _table_template(groups, topology.assignment_phase)
    if fixed is not None or not groups:
        return fixed
    if all(len(group) == 1 for group in groups):
        route = tuple(group[0] for group in groups)
        chambers = tuple(dict.fromkeys(route))
        count = len(chambers)
        if count == 1:
            return None
        repetitions, remainder = divmod(len(route), count)
        if remainder or repetitions < 2 or route != chambers * repetitions:
            return None
        phases = []
        # 每次取一片打破资源环，沿被换出片下一工序回到真实空槽。
        for index in range((repetitions - 1) * count):
            signature = tuple(position + 1 + count * ((index + count - 1 - position) // count)
                              for position in range(count))
            source = (index - 1) % count
            targets = tuple(chambers[(source + offset) % count] for offset in range(1, count + 1))
            phases.append(ReentryPhase(signature, chambers[source], targets))
        final_signature = tuple(position + 1 + count * (repetitions - 1) for position in range(count))
        phases.append(ReentryPhase(final_signature, FEED, (*chambers, DELIVER), chambers))
        for index in range(1, count):
            signature = tuple(position + 1 + (count * (repetitions - 1) if position >= index else 0)
                              for position in range(count))
            source = index if index < count - 1 else 0
            targets = ((*chambers[index + 1:], EXCHANGE, *chambers[:index + 1])
                       if index < count - 1 else (*chambers[1:], EXCHANGE, chambers[0]))
            phases.append(ReentryPhase(signature, chambers[source], tuple(targets), chambers))
        return ReentryTemplate(chambers, tuple(range(count, 0, -1)), tuple(phases), 'repeated-ring')
    return None


class ReentryFlowError(ValueError):
    """现场或宏链不能保持工序、容量、FIFO 与可排空边界。"""


class ReentryFlow(_VacuumChain):
    """把已识别的循环相位绑定为一条确定性 VAC 队列。"""

    def __init__(self, topology, occupancy, template, problem=None, initial_state=None):
        """读取参考路线和现场，建立独立符号游标，不修改调用方状态。"""
        super().__init__(topology, occupancy, include_bridges=False)
        self.template, self.problem = template, problem
        self.phases = {phase.signature: phase for phase in reversed(template.phases)}
        self.entry_locks = occupancy.entry_lock_by_material()
        self.wafers = occupancy.wafer_by_material
        self.stages = {}
        self.held = list(occupancy.held_vacuum)
        self.feed = list(occupancy.feed_wafers)
        self.feed_position = 0
        self.phase = PHASE_STARTUP
        self.last_lock = topology.pressure_domains[0]
        self.startup = self.steady = self.drain_count = 0
        self.counts = (restore_process_counters(problem, MachineState.from_sources(problem, initial_state))
                       if problem is not None else {})
        for material, wafer in self.wafers.items():
            remaining = self.remaining_stages[material]
            length = len(self.paths[material])
            offset = length - len(remaining)
            self.stages.update(((material, offset + index), stage) for index, stage in enumerate(remaining))
            first = wafer.stages[0] if wafer.stages else None
            if topology.downstream_robot and not wafer.is_dummy:
                # 桥不是 PM 访问；本流程只生成 PM 链，由 cascade 按真实机器人插桥。
                self.cursors[material] = offset + int(bool(first and first.stage_type == 'process' and remaining and first is remaining[0]))
            if first and first.completed_process and str(first.chamber) in self.paths[material] and offset:
                self.stages[material, offset - 1] = first
        for bridge in topology.cascade_bridges:
            material = self.contents.pop(bridge, None)
            if material is not None and material not in self.held:
                self.held.append(material)
        active = set(self.contents.values()) | set(self.held)
        waiting = {wafer.mat_id for wafer in self.feed}
        self.progress = {material: (2 * self.cursors[material] + int(material in self.held)
                         if material in active else 0 if material in waiting else 2 * len(self.paths[material]) + 2)
                         for material in self.wafers}
        self.neighbours = [(a, b) for a, b in product_fifo(self.wafers.values()) if self.progress[a] >= self.progress[b]]

    def add(self, station, incoming=None, outgoing=None):
        """写入动作前核对没有新增产品超片。"""
        if any(self.progress[a] < self.progress[b] for a, b in self.neighbours):
            raise ReentryFlowError('reentry-fifo-conflict')
        self.steps.add(self.phase, self.feed_position, station, incoming=incoming, outgoing=outgoing)

    def exit_visit(self, station, material):
        """按实际离腔访问更新用于选择 U 分支的 WAC 计数，清洁执行仍交 Machine。"""
        stage = self.stages.get((material, self.cursors[material] - 1))
        if self.problem is None or stage is None or stage.dummy_owner:
            return
        key = counter_key(self.problem, station, self.wafers[material].pjob_name)
        value = self.counts.get(key, 0) + 1
        self.counts[key] = 0 if stage.clean_trigger > 0 and value >= stage.clean_trigger else value

    def pick(self, station):
        """从 PM 取已有片；之后仅允许继续当前持片事务。"""
        if self.held or station not in self.contents:
            raise ReentryFlowError('reentry-pick-state')
        material = self.contents.pop(station)
        self.exit_visit(station, material)
        self.held.append(material)
        self.progress[material] += 1
        self.add(station, outgoing=material)

    def advance(self, station):
        """把持片送入它的下一工序；空腔 Place，满腔 Swap 并继续旧片。"""
        if len(self.held) != 1:
            raise ReentryFlowError('reentry-carried-state')
        material = self.held[0]
        if self.finished(material) or self.target(material) != station:
            raise ReentryFlowError('reentry-next-visit-mismatch')
        previous = self.contents.get(station)
        if previous == material:
            raise ReentryFlowError('reentry-self-swap')
        if previous is not None:
            self.exit_visit(station, previous)
            self.progress[previous] += 1
        self.cursors[material] += 1
        self.progress[material] = 2 * self.cursors[material]
        self.contents[station] = material
        self.held = [] if previous is None else [previous]
        self.add(station, incoming=material, outgoing=previous)

    def take_feed(self, exchange=False):
        """按原发片队列取下一片，或以已完成成品换下一生片。"""
        if self.feed_position >= len(self.feed):
            raise ReentryFlowError('reentry-no-next-wafer')
        wafer = self.feed[self.feed_position]
        material = wafer.mat_id
        delivered = self.held[0] if exchange and len(self.held) == 1 else None
        if bool(self.held) != exchange or (exchange and self.cursors[delivered] != len(self.paths[delivered])):
            raise ReentryFlowError('reentry-exchange-state')
        self.feed_position += 1
        lock = self.entry_locks.get(material) or self.topology.feed_lock(self.feed_position)
        self.last_lock = lock
        self.held = [material]
        self.progress[material] = 2 * self.cursors[material] + 1
        if delivered is not None:
            self.progress[delivered] += 1
        self.add(lock, incoming=delivered, outgoing=material)
        if self.phase == PHASE_STARTUP:
            self.startup += 1
        else:
            self.steady += 1

    def deliver(self):
        """最终访问结束的持片进入授权回程锁；不把中间片当作成品。"""
        if len(self.held) != 1:
            raise ReentryFlowError('reentry-deliver-state')
        material = self.held[0]
        if self.cursors[material] != len(self.paths[material]):
            raise ReentryFlowError('reentry-unfinished-delivery')
        raw = self.occupancy.raw_lock_by_material
        consumed = {wafer.mat_id for wafer in self.feed[:self.feed_position]}
        occupied = {lock for item, lock in raw.items() if item not in consumed}
        held_atmosphere = self.occupancy.held_atmosphere
        if held_atmosphere is not None and held_atmosphere not in consumed:
            reserved = self.entry_locks.get(held_atmosphere)
            if reserved is not None:
                # ATM 已持生片必须先 Place；不能把新成品送入它的预约锁，
                # 否则单臂既不能取成品，也不能安置手中的生片。
                occupied.add(reserved)
        lock = next((candidate for candidate in (self.last_lock, *self.topology.pressure_domains)
                     if candidate not in occupied), None)
        if lock is None:
            raise ReentryFlowError('reentry-return-lock-unavailable')
        self.held.clear()
        self.progress[material] += 1
        self.add(lock, incoming=material)
        self.drain_count += int(self.phase == PHASE_DRAIN)

    def carried_chain(self):
        """持片沿自己的真实工序接力，直到空位或合法成品出口。"""
        while self.held:
            material = self.held[0]
            if self.finished(material):
                self.deliver()
            else:
                self.advance(self.target(material))

    def attempt(self, action, *args, only=None):
        """试运行一段宏动作，失败时还原所有游标、计数与队列。"""
        mutable = ("contents", "cursors", "progress", "held", "counts")
        saved = {name: getattr(self, name).copy() for name in mutable}
        for name in ("feed_position", "last_lock", "startup", "steady", "drain_count"):
            saved[name] = getattr(self, name)
        length = len(self.steps)
        try:
            action(*args)
        except ReentryFlowError as error:
            vars(self).update(saved)
            del self.steps[length:]
            if only is not None and str(error) != only:
                raise
            return False
        return True

    def residents(self):
        return sorted(self.contents, key=lambda pm: self.occupancy.ordinal_by_material[self.contents[pm]])

    def pick_chain(self, station):
        self.pick(station)
        self.carried_chain()

    def run_phase(self, phase):
        """按相位表执行一条完整宏链；物理节点只接受真实下一工序。"""
        if phase.source == FEED:
            self.take_feed()
        else:
            self.pick(phase.source)
        for target in phase.targets:
            if target == DELIVER:
                self.deliver()
            elif target == EXCHANGE:
                self.take_feed(exchange=True)
            else:
                self.advance(target)

    def needs_unload(self, phase):
        """在服务取片前判断 WAC 到期和跨 PJob 清洁，选择等价 U 后态。"""
        if not phase.service_chambers or self.problem is None:
            return False
        incoming = self.wafers[self.feed[self.feed_position].mat_id].pjob_name
        for station in phase.service_chambers:
            material = self.contents[station]
            wafer = self.wafers[material]
            stage = self.stages.get((material, self.cursors[material] - 1))
            key = counter_key(self.problem, station, wafer.pjob_name)
            if stage and stage.clean_trigger > 0 and self.counts.get(key, 0) + 1 >= stage.clean_trigger:
                return True
            if self.job_handoff(station, wafer.pjob_name, incoming):
                return True
        return False

    def job_handoff(self, station, prior, incoming):
        return self.problem is not None and prior != incoming and any(
            station in spec.visits and spec.pjob_name in ("", prior, incoming)
            for specs in (self.problem.pre_clean, self.problem.post_clean, self.problem.dummy_clean, self.problem.dummy_wac)
            for spec in specs)

    def unload_service(self, phase):
        """先交付末腔成品，再由后向前补空腔，最后取新片，保持原服务后态。"""
        chambers = phase.service_chambers
        self.pick(chambers[-1])
        self.deliver()
        for index in range(len(chambers) - 2, -1, -1):
            self.pick(chambers[index])
            self.advance(chambers[index + 1])
        self.take_feed()
        self.advance(chambers[0])

    def drain(self):
        """停止供片，逐次提交最早且整链有落点的 FIFO 排空事务。"""
        self.phase = PHASE_DRAIN
        self.carried_chain()
        while self.contents:
            if not any(self.attempt(self.pick_chain, station) for station in self.residents()):
                raise ReentryFlowError('reentry-snapshot-no-drain-chain')

    def fill_partial(self):
        """用已存在的空位恢复周期，避免先交付占住 ATM 已持新片的目标锁。"""
        wafer = self.feed[self.feed_position]
        material = wafer.mat_id
        first = self.target(material)
        conflicts = any(first in self.paths[mid][self.cursors[mid]:]
                        and self.job_handoff(first, self.wafers[mid].pjob_name, wafer.pjob_name)
                        for mid in self.contents.values())
        if first not in self.contents and not conflicts:
            self.take_feed()
            self.advance(first)
            return True
        def refill(station, target):
            self.pick(station)
            if target is None:
                self.take_feed(exchange=True)
            self.advance(first if target is None else target)

        for station in self.residents():
            old_id = self.contents[station]
            target = None if self.finished(old_id) else self.target(old_id)
            eligible = target not in self.contents if target is not None else station == first and not conflicts
            if eligible and self.attempt(refill, station, target):
                return True
        return False

    def build(self):
        """恢复持片，绑定启动/稳态/尾段并生成 ATM 预约，返回不可变 CyclePlan。"""
        # 空腔清洁切点的双持片先放回唯一可准入的空目标，再接另一片。
        while len(self.held) > 1:
            placeable = next((material for material in self.held
                              if not self.finished(material) and self.target(material) not in self.contents), None)
            if placeable is None:
                raise ReentryFlowError('reentry-snapshot-no-clean-handoff')
            other = [material for material in self.held if material != placeable]
            self.held = [placeable]
            self.advance(self.target(placeable))
            self.held = other
        if (self.held and self.feed_position < len(self.feed)
                and self.finished(self.held[0])):
            def exchange_and_deliver():
                self.take_feed(exchange=True)
                self.carried_chain()
            self.attempt(exchange_and_deliver)
        self.carried_chain()
        # Dummy 的每趟归库保留原协议，完成前缀后才形成产品 PM 相位。
        while self.feed_position < len(self.feed) and self.feed[self.feed_position].is_dummy:
            if self.contents:
                self.drain()
            self.phase = PHASE_STARTUP
            self.take_feed()
            self.carried_chain()
            self.drain()
        while self.feed_position < len(self.feed):
            signature = tuple(self.cursors.get(self.contents.get(station), 0) for station in self.template.chambers)
            phase = self.phases.get(signature)
            if phase is not None:
                self.phase = PHASE_STEADY
                if self.needs_unload(phase):
                    self.unload_service(phase)
                elif not self.attempt(self.run_phase, phase, only='reentry-no-next-wafer'):
                    self.drain()
                continue
            if self.contents:
                if self.fill_partial():
                    continue
                self.drain()
            # 较早片到更下游驻点；小批量只创建真实存在的驻片。
            self.phase = PHASE_STARTUP
            for depth in self.template.startup_depths:
                if self.feed_position >= len(self.feed):
                    break
                material = self.feed[self.feed_position].mat_id
                self.take_feed()
                for index in range(depth):
                    if index:
                        self.pick(self.paths[material][index - 1])
                    self.advance(self.paths[material][index])
        self.drain()
        accesses = self.steps.lock_accesses(self.topology)
        access_releases = [step.index + 1 for step in self.steps if step.station in self.topology.pressure_domains]
        atmosphere, releases = build_reentry_atmosphere(
            self.topology, self.occupancy, accesses, access_releases,
        )
        return CyclePlan(self.topology, tuple(self.steps), atmosphere, accesses,
                         self.startup, self.steady, self.drain_count, atmosphere_vacuum_releases=releases)


def build_reentry_atmosphere(topology, occupancy, accesses, access_releases):
    """按每锁访问后继生成 ATM 队列及 VAC 前缀屏障，不改变调用方现场。"""
    writer = _StepWriter(topology.atmosphere_robot)
    releases = {}
    wafers = occupancy.wafer_by_material
    supplied = set(occupancy.raw_lock_by_material)
    feed_order = [wafer.mat_id for wafer in occupancy.feed_wafers]
    pending = []
    successors = {}
    first = {}
    previous = {}
    for index, access in enumerate(accesses):
        if access.station in previous:
            successors[previous[access.station]] = index
        else:
            first[access.station] = index
        previous[access.station] = index

    def supply(material, lock, release):
        """仅在下一次 VAC 访问确实取此片时供片，并等待上一锁事务释放。"""
        if material is None or material in supplied:
            return
        pending.append((material, lock, release))
        while pending:
            ready = next((item for item in pending
                          if item[0] == occupancy.held_atmosphere
                          or not set(feed_order[:feed_order.index(item[0])]) - supplied), None)
            if ready is None:
                break
            material, lock, release = ready
            pending.remove(ready)
            begin = len(writer)
            _supply(writer, wafers[material], lock, PHASE_SUPPLY, 0,
                    holding=occupancy.held_atmosphere == material)
            for index in range(begin, len(writer)):
                releases[index] = release
            supplied.add(material)

    def collect(material, lock, release):
        """回收实际成品或 Dummy，使用该物料自己的原库存返回链。"""
        begin = len(writer)
        _collect(writer, wafers[material], lock, PHASE_DRAIN, 0)
        for index in range(begin, len(writer)):
            releases[index] = release

    held = occupancy.held_atmosphere
    if held is not None and held not in feed_order:
        _write_atmosphere_return(writer, wafers[held], phase=PHASE_DRAIN, feed_round=0)
    # 已持新片先安置，避免 ATM 拿着它再去 Pick 另一片；VAC 发片序不变。
    initial = sorted(first.items(), key=lambda item: accesses[item[1]].retrieved != held)
    for lock, index in initial:
        for product in occupancy.products_by_lock.get(lock, ()):
            collect(product, lock, 0)
        supply(accesses[index].retrieved, lock, 0)
    for lock, products in occupancy.products_by_lock.items():
        if lock not in first:
            for product in products:
                collect(product, lock, 0)
    for index, access in enumerate(accesses):
        release = access_releases[index]
        if access.delivered is not None:
            collect(access.delivered, access.station, release)
        successor = successors.get(index)
        if successor is not None:
            supply(accesses[successor].retrieved, access.station, release)
    if pending:
        raise ValueError('重入 ATM 供片缺少可满足 FIFO 的锁访问前驱')
    return tuple(writer), releases


def validate_reentry_occupancy(occupancy, topology=None):
    """按已开放模板核对真空现场边界，返回结构化拒绝或 None。

    已开放相位的现场交由完整链检查；其它协议仍限制为一个 PM/VAC 物料。
    各真实机器人最多双持片，不能用模板准入绕过物理容量。
    """
    active = set(occupancy.chamber_contents.values()) | set(occupancy.held_vacuum)
    if topology is not None and topology.lock_mode == LOCK_MODE_SHARED:
        if identify_reentry_template(topology) is not None:
            robots = 2 if topology.downstream_robot else 1
            if len(occupancy.held_vacuum) <= 2 * robots:
                return None
            return CycleUnsupported('reentry-snapshot-not-supported', '重入现场超出真实 VAC 双臂持片容量。')
    if len(active) > 1:
        return CycleUnsupported(
            "reentry-snapshot-not-supported",
            "重入逐片循环只接续至多一个真空在制单元；"
            f"当前 PM/VAC 共有 {len(active)} 个，不能直接套用该模板。",
        )
    return None


def build_reentry_plan(topology, occupancy, *, loadlock_batch_size=1, problem=None, initial_state=None):
    """为已开放的共享锁相位生成多片循环，其它输入保持明确的逐片边界。"""
    template = identify_reentry_template(topology)
    if template is not None and topology.lock_mode == LOCK_MODE_SHARED:
        return ReentryFlow(topology, occupancy, template, problem, initial_state).build()
    # 其它锁分工沿实际工序逐片完成。
    rejection = validate_reentry_occupancy(occupancy)
    if rejection is not None:
        raise ValueError(f"[{rejection.reason}] {rejection.detail}")
    chain = _VacuumChain(topology, occupancy)
    vacuum = chain.steps
    shared = topology.lock_mode == LOCK_MODE_SHARED
    entry_locks = occupancy.entry_lock_by_material()
    startup = steady = drain = 0

    def finish(material, phase, number):
        """持片从下一工序逐站 Place/Pick；重访同腔也执行独立加工访问。"""
        while not chain.finished(material):
            chamber = chain.target(material)
            vacuum.add(phase, number, chamber, incoming=material)
            vacuum.add(phase, number, chamber, outgoing=material)
            chain.cursors[material] += 1
        return material

    def deliver(material, number, phase=PHASE_DRAIN):
        """成品进入授权出口锁，记录 ATM 回收所需的锁访问。"""
        nonlocal drain
        lock = topology.feed_lock(number) if shared else topology.pressure_domains[-1]
        vacuum.add(phase, number, lock, incoming=material)
        drain += int(phase == PHASE_DRAIN)

    # 当前 PM 访问已在游标内；只取出一次，再完成真正的剩余工序。
    held_product = next(iter(occupancy.held_vacuum), None)
    for chamber, material in occupancy.chamber_contents.items():
        vacuum.add(PHASE_STARTUP, 0, chamber, outgoing=material)
        held_product = material
    if held_product is not None:
        held_product = finish(held_product, PHASE_STARTUP, 0)
        if not shared:
            deliver(held_product, 0)
            held_product = None

    # 共享锁上轮成品换取本轮生片；其它锁组每轮直接送出口。
    for number, wafer in enumerate(occupancy.feed_wafers, start=1):
        lock = entry_locks.get(wafer.mat_id) or topology.feed_lock(number)
        exchange = shared and held_product is not None
        phase = PHASE_STARTUP if number == 1 and not exchange else PHASE_STEADY
        startup += int(phase == PHASE_STARTUP)
        steady += int(phase == PHASE_STEADY)
        vacuum.add(phase, number, lock, incoming=held_product if exchange else None, outgoing=wafer.mat_id)
        held_product = finish(wafer.mat_id, phase, number)
        if not shared:
            deliver(held_product, number, phase)
            held_product = None
    if held_product is not None:
        deliver(held_product, len(occupancy.feed_wafers) + 1)

    accesses = vacuum.lock_accesses(topology)
    if shared:
        atmosphere = _build_atmosphere_plan(topology, tuple(accesses), occupancy)
        batches = ()
    else:
        from src.planning.pressure import build_dedicated_atmosphere_plan

        atmosphere, batches = build_dedicated_atmosphere_plan(
            topology, occupancy, accesses, loadlock_batch_size=loadlock_batch_size,
        )
    return CyclePlan(
        topology, tuple(vacuum), atmosphere, tuple(accesses), startup, steady, drain,
        loadlock_batch_size=loadlock_batch_size,
        pressure_batches=batches,
    )
