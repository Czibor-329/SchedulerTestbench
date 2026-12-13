"""Cycle 单片循环策略的宏动作计划生成。

本模块把 :class:`~src.planning.topology.CycleTopology` 展开成
默认两条确定的宏动作队列：真空机器人队列与大气机器人队列。级联展开后
额外保存后区机器人队列，各真实 PM 仍保留独立符号占用。它只描述“谁、在哪个
站点、放入哪片、取出哪片”，不涉及门、移动、压力转换和时间；这些由
:mod:`src.machine.engine` 在动作提交时真实补齐。
共享进出组由本模块生成；固定单进单出组交由 ``pressure`` 独立生成，
两组复用现场占用和沿 Route 的 ATM 单片搬运，不混用锁交替与回补规则。
共享锁重入交由 ``reentry`` 按真实物理 PM 的访问相位循环，并精确预约
先卸后补时的锁供回；其它锁分工保留原逐片完成协议。
编译器合成的 Dummy 趟次也由本模块编排；DummyWAC 在同一 PM 上使用
``Pick 旧片 → LoadLock Swap → 等空腔 WAC → Place 新片`` 的连续交接。

计划规则依据文档仓库 ``pages/algorithm/24-cycle.md``：

- 第 4 节：ATM 初始供片、空锁补片、成品回收并补生片，以及 ATM 服务顺序；
- 第 5 节：单节点、并行、串行、混合四条路线的启动与稳态模板；
- 第 6.2 节：以“每次 VAC 发片推进一轮”统一生成四张模板的循环控制方法；
- 第 6.3 节：Dummy 并行轮转与 DummyWAC 的腔室优先交接；
- 第 7 节：有限批次的小批量裁剪与保守排空收尾。

生成器按模板符号推演腔室占用与机器人持片，因此计划在排程开始前就完整确定。
空机启动与重算共用同一套生成器：重算时先从现场快照种子占用，只把尚未进入
真空的晶圆编进发片队列。:mod:`src.strategy.controller`
只负责把每个宏步骤匹配到 Machine 当前合法的 Pick、Place、Swap 候选，不重新
选择目标。
"""
from __future__ import annotations
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Tuple
from src.twins.snapshot import project_dual_machine_state
from src.model import Problem, Wafer
from src.planning.topology import (
    CycleTopology, LOCK_MODE_DEDICATED, LOCK_MODE_SINGLE, LOCK_MODE_SHARED,
    ROUTE_KIND_REENTRANT, locate_loadlock_stages, station_type, requires_dummy_wac,
)


# 宏步骤的三种操作，与 Machine 的原子动作空间一一对应。
OPERATION_PICK = "pick"
OPERATION_PLACE = "place"
OPERATION_SWAP = "swap"

# 阶段标签。阶段由输入数量与实际状态证据决定，不允许用来解释中段错误。
PHASE_SUPPLY = "supply"
PHASE_STARTUP = "startup"
PHASE_STEADY = "steady"
PHASE_DRAIN = "drain"

# LoadLock 服务原因，对应文档第 4.2、4.3、7.2 节三种 ATM 任务。

# VAC 对某把锁的三种访问语义。
LOADLOCK_ACCESS_PICK = "pick"
LOADLOCK_ACCESS_EXCHANGE = "exchange"
LOADLOCK_ACCESS_DELIVER = "deliver"

# ATM 服务顺序：VAC 第 n 次发片释放的锁，下一次应补入 w[n+2]。
REFILL_FEED_OFFSET = 2

# 初始供片最多装入两把锁各一片。
INITIAL_SUPPLY_LIMIT = 2

@dataclass
class CycleOccupancy:
    """循环模板在排程起点的符号占用。

    空机启动时 ``feed_wafers`` 等于全部输入晶圆，腔室与持片均为空。
    重算时只把仍待进入真空的晶圆放进 ``feed_wafers``，已在加工腔或真空
    手上的晶圆写入占用，避免 ATM 再去 LoadPort 取已经在机内的片。

    :param chamber_contents: 加工腔到物料 ID 的占用。
    :param node_cursor: 每片下一道真空加工节点的下标。
    :param held_vacuum: VAC 各手槽当前持有的物料；清洁交接中可以同时有两片。
    :param held_robot_by_material: 现场持片所属的真实 VAC，级联恢复不能合并两台机器人的手槽。
    :param held_atmosphere: ATM 当前持有的物料；空手为 ``None``。
    :param feed_wafers: 还需要经 LoadLock 进入真空的晶圆，按发片顺序。
    :param raw_lock_by_material: 已停在入口锁、等待 VAC 取走的生片。
    :param product_by_lock: 已停在出口锁、等待 ATM 取走的成品。
    :param products_by_lock: 各锁内全部成品，分向双片重算不能覆盖其中一片。
    :param serviced_lock_materials: 现场锁内已经完成或已安排压力服务的物料。
    :param occupied_chambers: 物料 ID 到当前加工腔的映射，供固定分配钉腔。
    """

    chamber_contents: Dict[str, Any] = field(default_factory=dict)
    node_cursor: Dict[Any, int] = field(default_factory=dict)
    held_vacuum: Tuple[Any, ...] = ()
    held_robot_by_material: Dict[Any, str] = field(default_factory=dict)
    held_atmosphere: Optional[Any] = None
    feed_wafers: Tuple[Wafer, ...] = ()
    raw_lock_by_material: Dict[Any, str] = field(default_factory=dict)
    products_by_lock: Dict[str, List[Any]] = field(default_factory=dict)
    serviced_lock_materials: set[Any] = field(default_factory=set)
    supply_lock_by_material: Dict[Any, str] = field(default_factory=dict)
    feed_lock_by_material: Dict[Any, str] = field(default_factory=dict)
    delayed_supply: Tuple[Tuple[Any, str], ...] = ()
    occupied_chambers: Dict[Any, str] = field(default_factory=dict)
    wafer_by_material: Dict[Any, Wafer] = field(default_factory=dict)
    ordinal_by_material: Dict[Any, int] = field(default_factory=dict)

    @property
    def product_by_lock(self):
        return {lock: products[-1] for lock, products in self.products_by_lock.items()}

    @property
    def has_in_process_material(self) -> bool:
        """现场是否已有真空侧在制或持片，因而不是空机冷启动。"""
        return bool(self.chamber_contents or self.held_vacuum or self.held_atmosphere is not None
                    or self.raw_lock_by_material or self.products_by_lock)

    def entry_lock_by_material(self) -> Dict[Any, str]:
        """返回待进真空晶圆被循环分配到的入口锁。

        供片锁、延迟供片锁和已停在入口的生片都算入口分配。编译默认腔可能
        与循环相位不同，钉入口时必须用这张表，而不是 Route 上的 ``chamber``。
        """
        return self.feed_lock_by_material | self.supply_lock_by_material | self.raw_lock_by_material


@dataclass(frozen=True)
class CycleStep:
    """一个宏动作步骤。

    :param index: 在所属机器人队列中的序号，从 0 开始，用于游标与诊断定位。
    :param robot: 执行该步骤的机器人名。
    :param phase: 阶段标签（supply/startup/steady/drain）。
    :param feed_round: 关联的 VAC 发片轮次；初始供片为 0。
    :param operation: ``pick``、``place`` 或 ``swap``。
    :param station: 动作发生的站点名。
    :param incoming: 放入 ``station`` 的物料 ID；``pick`` 为 ``None``。
    :param outgoing: 从 ``station`` 取出的物料 ID；``place`` 为 ``None``。
    """

    index: int
    robot: str
    phase: str
    feed_round: int
    operation: str
    station: str
    incoming: Optional[Any]
    outgoing: Optional[Any]

    def describe(self) -> str:
        """返回便于报告的中文动作记号，例如 ``VTR 在 LA 换(3→1)``。"""
        if self.operation == OPERATION_PICK:
            body = f"取{self.outgoing}"
        elif self.operation == OPERATION_PLACE:
            body = f"放{self.incoming}"
        else:
            body = f"换({self.outgoing}→{self.incoming})"
        return f"{self.robot} 在 {self.station} {body}"


@dataclass(frozen=True)
class LoadLockAccess:
    """VAC 一次 LoadLock 访问及其释放的 ATM 服务请求。

    :param feed_round: 访问发生的轮次；收尾出片沿用递增的轮次编号。
    :param station: 被访问的 LoadLock 站点名。
    :param access: ``pick``、``exchange`` 或 ``deliver``。
    :param retrieved: VAC 从锁中取走的生片物料 ID；收尾出片为 ``None``。
    :param delivered: VAC 放入锁中的成品物料 ID；启动取片为 ``None``。
    """

    feed_round: int
    station: str
    access: str
    retrieved: Optional[Any]
    delivered: Optional[Any]


@dataclass(frozen=True)
class CyclePlan:
    """完整的单片循环宏计划。

    :param topology: 生成本计划的路线与别名事实。
    :param vacuum_steps: 真空机器人宏步骤队列。
    :param atmosphere_steps: 大气机器人宏步骤队列。
    :param loadlock_accesses: VAC 的 LoadLock 访问序列，含收尾出片。
    :param startup_rounds: 实际执行的启动轮数。
    :param steady_rounds: 实际执行的稳态轮数。
    :param drain_rounds: 收尾阶段的出片轮数。
    :param loadlock_batch_size: 压力批大小；默认一片，分向模板可为两片。
    :param pressure_batches: 各压力域的有序批成员，控制器据此禁止未满批切压。
    :param additional_robot_steps: 级联等已验证拓扑的附加机器人独立宏队列。
    """

    topology: CycleTopology
    vacuum_steps: Tuple[CycleStep, ...]
    atmosphere_steps: Tuple[CycleStep, ...]
    loadlock_accesses: Tuple[LoadLockAccess, ...]
    startup_rounds: int
    steady_rounds: int
    drain_rounds: int
    loadlock_batch_size: int = 1
    pressure_batches: Tuple[Tuple[str, Tuple[Any, ...]], ...] = ()
    additional_robot_steps: Dict[str, Tuple[CycleStep, ...]] = field(default_factory=dict)
    # 清洁卸/补服务预约锁：ATM 步骤需等待的 VAC 已提交前缀长度。
    atmosphere_vacuum_releases: Dict[int, int] = field(default_factory=dict)

    @classmethod
    def concatenate(cls, topology, plans):
        """拼接宏队列，统一平移各段 ATM 步骤所依赖的 VAC 前缀。"""
        if len(plans) == 1:
            return plans[0]
        vacuum, atmosphere, releases = [], [], {}
        for plan in plans:
            releases.update((atm + len(atmosphere), vac + len(vacuum))
                            for atm, vac in plan.atmosphere_vacuum_releases.items())
            for target, steps in ((vacuum, plan.vacuum_steps), (atmosphere, plan.atmosphere_steps)):
                target.extend(replace(step, index=i) for i, step in enumerate(steps, len(target)))
        return cls(topology, tuple(vacuum), tuple(atmosphere),
                   tuple(access for plan in plans for access in plan.loadlock_accesses),
                   sum(p.startup_rounds for p in plans), sum(p.steady_rounds for p in plans),
                   sum(p.drain_rounds for p in plans), plans[0].loadlock_batch_size,
                   tuple(batch for plan in plans for batch in plan.pressure_batches),
                   atmosphere_vacuum_releases=releases)

    @property
    def wafer_count(self) -> int:
        """本计划覆盖的实际输入晶圆数。"""
        return len(self.topology.feed_order)


class _StepWriter(list[CycleStep]):
    """按物料流向生成宏步骤；外锁访问由同一队列投影，避免重复登记。"""

    def __init__(self, robot: str):
        super().__init__()
        self.robot = robot

    def add(self, phase, feed_round, station, *, incoming=None, outgoing=None):
        if incoming is None and outgoing is None:
            raise ValueError("宏步骤必须包含取片或放片")
        operation = OPERATION_PICK if incoming is None else OPERATION_PLACE if outgoing is None else OPERATION_SWAP
        self.append(CycleStep(len(self), self.robot, phase, feed_round, operation,
                              station, incoming, outgoing))

    def lock_accesses(self, topology):
        kinds = {OPERATION_PICK: LOADLOCK_ACCESS_PICK, OPERATION_PLACE: LOADLOCK_ACCESS_DELIVER,
                 OPERATION_SWAP: LOADLOCK_ACCESS_EXCHANGE}
        return tuple(LoadLockAccess(s.feed_round, s.station, kinds[s.operation], s.outgoing, s.incoming)
                     for s in self if s.station in topology.pressure_domains)


def _material_resolver(problem):
    """先匹配本代物料 ID，再按双腔物理成员回查逻辑代表。"""
    ids = {}
    for wafer in problem.wafers:
        ids.setdefault(str(wafer.mat_id), wafer.mat_id)
    for root, members in ((problem.dual_view or {}).get("pair_members") or {}).items():
        if str(root) in ids:
            for member in members:
                ids.setdefault(str(member), ids[str(root)])
    def resolve(material):
        value = getattr(material, "material_id", material)
        return ids.get(str(value), value)
    return resolve




def assigned_path(wafer, ordinal, topology, *, include_bridges=True, stages=None):
    """按当前选腔恢复加工路径；只有级联产品路径包含内部桥。"""
    stages = topology.vacuum_process_stages(wafer) if stages is None else stages
    if wafer.is_dummy:
        return tuple(str(stage.chamber) for stage in stages)
    nodes = topology.process_nodes
    if topology.downstream_robot:
        if not include_bridges:
            return tuple(node.chambers[0] for node in nodes)
        process = {id(stage) for stage in stages}
        return tuple(str(stage.chamber) for stage in wafer.stages
                     if id(stage) in process or stage.chamber in topology.cascade_bridges)
    offset = max(0, len(nodes) - len(stages))
    path = []
    for index, node in enumerate(nodes):
        selected = str(stages[index - offset].chamber) if index >= offset else None
        path.append(selected if selected in node.chambers else topology.assigned_chamber(ordinal, node))
    return tuple(path)





def collect_cycle_occupancy(
    problem: Problem,
    topology: CycleTopology,
    initial_state: Any = None,
) -> CycleOccupancy:
    """从可选现场快照收集循环模板所需的占用与待发片集合。

    找不到快照位置的晶圆视为仍在 LoadPort，与空机启动一致。双腔快照中的
    物理成员 ID 会映射到逻辑对片代表 ID。

    :param problem: 编译后的调度输入。
    :param topology: 已通过适用性检查的路线事实。
    :param initial_state: 实时现场快照；缺省表示空机。
    """
    occupancy = CycleOccupancy()
    for ordinal, wafer in enumerate(topology.feed_order, start=1):
        occupancy.wafer_by_material[wafer.mat_id] = wafer
        occupancy.ordinal_by_material[wafer.mat_id] = ordinal

    state = project_dual_machine_state(problem, initial_state)
    locations: Dict[Any, Tuple[str, str, str]] = {}
    if state is not None:
        resolve = _material_resolver(problem)
        for station_name, station in (getattr(state, "stations", None) or {}).items():
            kind = station_type(problem, str(station_name)) or str(getattr(station, "station_type", "") or "").casefold()
            if kind in {"processchamber", "multiprocesschamber"}:
                kind = "process"
            for slot in getattr(station, "slots", {}).values():
                raw_material = getattr(slot, "material", None)
                material_id = resolve(raw_material)
                if material_id is None or material_id not in occupancy.wafer_by_material:
                    continue
                phase = getattr(slot, "phase", None)
                phase_name = str(getattr(phase, "value", phase) or "unprocessed").casefold()
                locations[material_id] = (kind, str(station_name), phase_name)
        for robot_name, robot in (getattr(state, "robots", None) or {}).items():
            for held in getattr(robot, "hands", {}).values():
                material_id = resolve(held)
                if material_id is None or material_id not in occupancy.wafer_by_material:
                    continue
                if str(robot_name) in {topology.vacuum_robot, topology.downstream_robot}:
                    occupancy.held_robot_by_material[material_id] = str(robot_name)
                    if material_id not in occupancy.held_vacuum:
                        occupancy.held_vacuum += (material_id,)
                    locations[material_id] = ("vacuum-robot", str(robot_name), "held")
                elif str(robot_name) == topology.atmosphere_robot:
                    occupancy.held_atmosphere = material_id
                    locations[material_id] = ("atmosphere-robot", str(robot_name), "held")

    feed: List[Wafer] = []
    for wafer in topology.feed_order:
        material_id = wafer.mat_id
        kind, station, phase_name = locations.get(material_id, ("loadport", "", "completed"))
        stages = topology.vacuum_process_stages(wafer)
        if topology.downstream_robot and not wafer.is_dummy:
            vacuum = {id(stage) for stage in stages}
            stages = [s for s in wafer.stages if id(s) in vacuum or s.chamber in topology.cascade_bridges]
        node_count = len(stages) if wafer.is_dummy or topology.downstream_robot else len(topology.process_nodes)
        cursor = node_count - len(stages) + int(bool(stages and wafer.stages[0] is stages[0]))
        occupancy.node_cursor[material_id] = cursor
        if kind == "process":
            occupancy.chamber_contents[station] = material_id
            occupancy.occupied_chambers[material_id] = station
            continue
        if kind == "vacuum-robot":
            continue
        if kind == "loadlock":
            if station in topology.cascade_bridges:
                if wafer.is_dummy:
                    occupancy.held_vacuum += (material_id,)
                    occupancy.held_robot_by_material[material_id] = (
                        topology.downstream_robot if station == topology.cascade_bridges[0]
                        else topology.vacuum_robot
                    )
                else:
                    occupancy.chamber_contents[station] = material_id
                continue
            if phase_name != "unprocessed":
                occupancy.serviced_lock_materials.add(material_id)
            # completed 只表示该站服务完成，生片完成 Pump 后同样如此。
            # 必须按剩余加工链区分进片与成品，不能把已抽气生片送回 LP。
            if cursor >= node_count:
                occupancy.products_by_lock.setdefault(station, []).append(material_id)
            else:
                occupancy.raw_lock_by_material[material_id] = station
                feed.append(wafer)
            continue
        if kind == "atmosphere-robot":
            if cursor < node_count:
                # 重算切点可能落在 ATM 已从 LP 取片、尚未放入入口锁的窗口。
                # 必须把该片接回供片集合，但仍保留原输入次序。ATM 可以先把
                # 手中片放进另一空锁，不代表 VAC 可以越过更早已在锁内的生片；
                # 将持片插到队首会在每次补片重算交换相邻两片的 PM Swap 次序。
                feed.append(wafer)
            continue
        # LoadPort、校准器或未知站点：仍由 ATM 送入真空。
        feed.append(wafer)
    # 库存清洁前缀在重算时可能已预取较晚 Dummy，而另一把锁仍有待回收片。
    # 单臂无法持片再回收占锁片，须先接续当前 Dummy；产品 FIFO 不参与重排。
    # 双共享锁均空时仍可按原队列预装两片，保留既有 VAC 发片顺序。
    held_id = occupancy.held_atmosphere
    pending = [wafer for wafer in feed if wafer.mat_id not in occupancy.raw_lock_by_material]
    occupied_locks = set(occupancy.raw_lock_by_material.values()) | set(occupancy.products_by_lock)
    empty_count = len(topology.pressure_domains) - len(occupied_locks)
    held_index = next((index for index, wafer in enumerate(pending) if wafer.mat_id == held_id), None)
    if (held_index is not None and pending[held_index].is_dummy
            and (topology.lock_mode != LOCK_MODE_SHARED or held_index >= empty_count)):
        pending.insert(0, pending.pop(held_index))
        # 已在入口锁内的生片仍先于手持 Dummy，避免堵住已有压力批。
        raw = [wafer for wafer in feed if wafer.mat_id in occupancy.raw_lock_by_material]
        feed = raw + pending
    occupancy.feed_wafers = tuple(feed)
    if topology.lock_mode in (LOCK_MODE_DEDICATED, LOCK_MODE_SINGLE):
        entrance = topology.pressure_domains[0]
        occupancy.feed_lock_by_material = {wafer.mat_id: entrance for wafer in feed}
        return occupancy
    remaining_empty = [lock for lock in topology.pressure_domains if lock not in occupied_locks]
    remaining_product_locks = [lock for lock in topology.pressure_domains if lock in occupancy.products_by_lock]
    initial_supply_locks = remaining_empty + remaining_product_locks
    delayed: List[Tuple[Any, str]] = []
    def committed_entry(wafer):
        entry_index, _ = locate_loadlock_stages(wafer)
        stage = wafer.stages[entry_index] if entry_index is not None else None
        candidates = tuple(stage.stations) if stage is not None else ()
        return candidates[0] if len(candidates) == 1 and candidates[0] in topology.pressure_domains else None

    committed_locks = {wafer.mat_id: committed_entry(wafer) for wafer in feed}
    for wafer in pending:
        committed = committed_locks[wafer.mat_id]
        lock = committed or (initial_supply_locks[0] if initial_supply_locks else None)
        if lock is None:
            break
        occupancy.feed_lock_by_material[wafer.mat_id] = lock
        if lock not in initial_supply_locks:
            continue
        initial_supply_locks.remove(lock)
        if lock in remaining_empty:
            occupancy.supply_lock_by_material[wafer.mat_id] = lock
        else:
            # 只有现场成品占锁后的首片需要延迟初始供片；其余晶圆由
            # VAC 释放锁后正常回补，不能全部标成已经安排的延迟供片。
            delayed.append((wafer.mat_id, lock))

    # 后续生片必须回补到 VAC 先前释放的那把锁。重算现场可能同时
    # 包含“锁内生片 + ATM 已持下一片”，此时不能从待供片下标重新
    # 套 A/B 交替；否则 ATM 会按已释放锁回补，VAC 却去另一把锁取片。
    released_locks: List[str] = []
    explicit_locks = occupancy.raw_lock_by_material | occupancy.feed_lock_by_material
    for index, wafer in enumerate(occupancy.feed_wafers, start=1):
        committed = committed_locks[wafer.mat_id]
        lock = committed or explicit_locks.get(wafer.mat_id)
        if lock is None:
            lock = released_locks.pop(0) if released_locks else topology.feed_lock(index)
        occupancy.feed_lock_by_material[wafer.mat_id] = lock
        released_locks.append(lock)
    occupancy.delayed_supply = tuple(delayed)
    return occupancy


def _write_atmosphere_return(writer, wafer, phase, feed_round):
    """从已持片的位置沿返程经过中间站点，最后放回物料原槽。"""
    _, exit_index = locate_loadlock_stages(wafer)
    for index in range((exit_index or 0) + 1, len(wafer.stages)):
        station = str(wafer.stages[index].chamber)
        writer.add(phase, feed_round, station, incoming=wafer.mat_id)
        if index < len(wafer.stages) - 1:
            writer.add(phase, feed_round, station, outgoing=wafer.mat_id)


def _supply(writer, wafer, lock, phase, number, *, holding=False):
    """沿入口路线取片、经过校准等中间站点，再放入本轮授权锁。"""
    entry, _ = locate_loadlock_stages(wafer)
    if entry is not None:
        if not holding:
            writer.add(phase, number, str(wafer.stages[0].chamber), outgoing=wafer.mat_id)
        for stage in wafer.stages[1:entry]:
            writer.add(phase, number, str(stage.chamber), incoming=wafer.mat_id)
            writer.add(phase, number, str(stage.chamber), outgoing=wafer.mat_id)
    writer.add(phase, number, lock, incoming=wafer.mat_id)


def _collect(writer, wafer, lock, phase, number):
    writer.add(phase, number, lock, outgoing=wafer.mat_id)
    _write_atmosphere_return(writer, wafer, phase, number)


class _VacuumChain:
    """共享锁和分向锁共用的 PM 交接：腔内占用、下一工序、现场恢复和排空。"""

    def __init__(self, topology, occupancy, *, include_bridges=True):
        self.topology, self.occupancy = topology, occupancy
        self.contents = dict(occupancy.chamber_contents)
        self.cursors = dict(occupancy.node_cursor)
        self.remaining_stages = {mid: topology.vacuum_process_stages(wafer)
                                 for mid, wafer in occupancy.wafer_by_material.items()}
        self.paths = {mid: assigned_path(wafer, occupancy.ordinal_by_material[mid], topology,
                                        include_bridges=include_bridges, stages=self.remaining_stages[mid])
                      for mid, wafer in occupancy.wafer_by_material.items()}
        self.steps = _StepWriter(topology.vacuum_robot)

    def finished(self, material):
        return self.cursors[material] >= len(self.paths[material])

    def target(self, material):
        return self.paths[material][self.cursors[material]]

    def advance(self, material, phase, number, on_swap=None):
        """沿固定路线放片或换片，返回留在手上的成品；遇到空腔则空手结束。"""
        while material is not None and not self.finished(material):
            chamber = self.target(material)
            previous = self.contents.get(chamber)
            self.steps.add(phase, number, chamber, incoming=material, outgoing=previous)
            self.contents[chamber] = material
            self.cursors[material] += 1
            if on_swap and previous is not None:
                on_swap(chamber, material, previous)
            material = previous
        return material

    def resume_order(self):
        held = list(self.occupancy.held_vacuum)
        while len(held) > 1:
            material = next((mid for mid in held if not self.finished(mid)
                             and self.target(mid) not in self.contents), None)
            if material is None and self.topology.downstream_robot:
                from src.planning.cascade import select_cascade_resume_material
                material = select_cascade_resume_material(self.topology, self.occupancy, held,
                                                          self.contents, self.cursors, self.paths)
            if material is None:
                raise ValueError("VAC 双持片现场没有可接续的空加工腔，不能丢弃任一持片")
            yield material
            held.remove(material)
        yield from held

    def drain_pick(self, number):
        # 级联末片 Dummy 须等上游产品接续，不能按自身单工序长度提前排空。
        candidates = self.contents.items()
        if self.topology.downstream_robot:
            wafers = self.occupancy.wafer_by_material
            candidates = [(pm, mid) for pm, mid in candidates if not wafers[mid].is_dummy or not any(
                not wafers[other].is_dummy and pm in self.paths[other][self.cursors[other]:]
                for other in self.contents.values() if other != mid)]
        chamber, material = max(candidates, key=lambda row: (self.cursors[row[1]], -self.occupancy.ordinal_by_material[row[1]]))
        del self.contents[chamber]
        self.steps.add(PHASE_DRAIN, number, chamber, outgoing=material)
        return material


def _build_shared_plan(
    topology: CycleTopology,
    occupancy: CycleOccupancy,
    problem: Optional[Problem] = None,
) -> CyclePlan:
    """生成 VAC 宏步骤队列与 LoadLock 访问序列。

    实现文档第 6.2 节的循环控制方法：每次发片推进一轮，轮内按固定分配
    依次访问加工腔；换出的旧片若仍需加工就继续送往它的下一腔，若已完成
    全部工序就留在机器人手上，等下一轮在 LoadLock 换片时送出。晶圆发完后
    进入第 7.2 节的保守排空收尾。

    由 VAC 锁访问生成配套 ATM 队列。
    """
    chain = _VacuumChain(topology, occupancy)
    writer = chain.steps
    held_product = None
    for material in chain.resume_order():
        held_product = chain.advance(material, PHASE_STARTUP, 0)
    startup_rounds = 0

    feed_wafers = occupancy.feed_wafers
    # 发片轮：启动轮 VAC 空手取片，稳态轮在锁上完成换片。
    # 重算时成品占用的锁不能再当成发片锁，ATM 初始供片指定的锁必须一致。
    for feed_round, wafer in enumerate(feed_wafers, start=1):
        lock = (
            occupancy.raw_lock_by_material.get(wafer.mat_id)
            or occupancy.feed_lock_by_material.get(wafer.mat_id)
            or occupancy.supply_lock_by_material.get(wafer.mat_id)
            or topology.feed_lock(feed_round)
        )
        raw_material = wafer.mat_id
        if problem is not None and problem.dummy_wac and held_product is None and not chain.finished(raw_material):
            target_chamber = chain.target(raw_material)
            target_occupant = chain.contents.get(target_chamber)
            occupant_wafer = occupancy.wafer_by_material.get(target_occupant)
            if (
                target_occupant is not None
                and occupant_wafer is not None
                and requires_dummy_wac(occupant_wafer, target_chamber, problem)
            ):
                # DummyWAC 不能沿普通的“先从锁取新片、再进 PM 换片”路径。
                # 先把旧 Dummy 取出触发空腔 WAC，再到当前供片锁用旧片换取
                # 新片；新片可以是下一轮 Dummy，也可以是首片产品，并在
                # VAC 手上等待该腔 WAC 完成后再放入。
                phase = PHASE_STEADY
                writer.add(phase, feed_round, target_chamber, outgoing=target_occupant)
                writer.add(phase, feed_round, lock, incoming=target_occupant, outgoing=raw_material)
                writer.add(phase, feed_round, target_chamber, incoming=raw_material)
                chain.cursors[raw_material] += 1
                chain.contents[target_chamber] = raw_material
                continue
        phase = PHASE_STARTUP if held_product is None else PHASE_STEADY
        startup_rounds += int(held_product is None)
        writer.add(phase, feed_round, lock, incoming=held_product, outgoing=raw_material)
        held_product = chain.advance(raw_material, phase, feed_round)

    # 收尾：不再有生片可换，按保守顺序先送出成品，再把最推进的半成品继续
    # 走完剩余工序。每次只移动一片，避免持满机械手后堵住回程通路。
    # 出片锁沿用发片相位继续交替，但只在真正出片时前进，否则收尾会把所有
    # 成品送进同一把锁，人为串行化充气与 ATM 取片。
    drain_rounds = 0
    while held_product is not None or chain.contents:
        if held_product is not None:
            lock_cursor = len(feed_wafers) + drain_rounds + 1
            lock = topology.feed_lock(lock_cursor)
            writer.add(PHASE_DRAIN, lock_cursor, lock, incoming=held_product)
            drain_rounds += 1
            held_product = None
            continue
        drain_round = len(feed_wafers) + drain_rounds + 1
        material = chain.drain_pick(drain_round)
        held_product = chain.advance(material, PHASE_DRAIN, drain_round)

    accesses = writer.lock_accesses(topology)
    atmosphere = _build_atmosphere_plan(topology, accesses, occupancy)
    return CyclePlan(topology, tuple(writer), atmosphere, accesses, startup_rounds, len(feed_wafers) - startup_rounds, drain_rounds)


def _build_atmosphere_plan(
    topology: CycleTopology,
    accesses: Tuple[LoadLockAccess, ...],
    occupancy: CycleOccupancy,
) -> Tuple[CycleStep, ...]:
    """生成 ATM 宏步骤队列。

    先按文档第 4.1 节装入 ``w[1]``→``A``、``w[2]``→``B``；随后按 VAC 的锁
    释放顺序逐项建立服务任务：启动取片释放的空锁补入 ``w[n+2]``，稳态换片
    释放的锁按四段式协议先取回成品、送回原 LP、再取生片补入，没有后续生片
    时只把成品送回原 LP。队列严格串行，且任意时刻 ATM 最多持有一片。

    重算时先给空锁做初始供片，让 VAC 能立刻发片；随后把锁中成品回收和
    对应的延迟供片编进主 ATM 队列，再按 VAC 锁释放顺序做四段式回补。
    两把锁都空且 ATM 已持初始供片中的后一片时，先放持片再取较早片；
    只调整 ATM 的物理准备次序，不调整 VAC 发片次序及每片对应的锁。
    已经停在入口锁里的生片不再从 LoadPort 取第二次。锁中成品不得留在旁路
    队列里跳步执行：单臂一旦先取走延迟生片，就无法再去取锁里的成品。

    ATM 是单臂机器人，本函数不得生成 ``swap``、合并的 Pick+Swap 或任何
    需要同时持有两片的等价事务。

    :param accesses: VAC 的 LoadLock 访问序列。
    :param occupancy: 排程起点的现场占用。
    """
    writer = _StepWriter(topology.atmosphere_robot)
    feed_order = occupancy.feed_wafers
    feed_count = len(feed_order)
    wafer_by_material = occupancy.wafer_by_material
    already_raw = set(occupancy.raw_lock_by_material)
    already_scheduled = already_raw | set(occupancy.supply_lock_by_material) | {
        material_id for material_id, _ in occupancy.delayed_supply
    }

    held = occupancy.held_atmosphere
    if held is not None:
        wafer = wafer_by_material[held]
        if wafer not in feed_order:
            _write_atmosphere_return(writer, wafer, PHASE_DRAIN, 0)

    # ATM 已持的生片先落位；VAC 发片顺序不变。
    pending = [wafer for wafer in feed_order if wafer.mat_id not in already_raw]
    for wafer in sorted(pending[:INITIAL_SUPPLY_LIMIT], key=lambda w: w.mat_id != held):
        lock = occupancy.supply_lock_by_material.get(wafer.mat_id)
        if lock is not None:
            _supply(writer, wafer, lock, PHASE_SUPPLY, 0, holding=held == wafer.mat_id)

    for lock, product in occupancy.product_by_lock.items():
        _collect(writer, wafer_by_material[product], lock, PHASE_DRAIN, 0)
        for material, target in occupancy.delayed_supply:
            if target == lock:
                _supply(writer, wafer_by_material[material], lock, PHASE_SUPPLY, 0)

    for access in accesses:
        number, lock = access.feed_round, access.station
        first = number + REFILL_FEED_OFFSET - 1
        refill = next((feed_order[i] for i in range(first, feed_count)
                       if feed_order[i].mat_id not in already_scheduled), None)
        if refill is not None:
            already_scheduled.add(refill.mat_id)
        phase = (PHASE_STARTUP if access.access == LOADLOCK_ACCESS_PICK else
                 PHASE_STEADY if access.access == LOADLOCK_ACCESS_EXCHANGE and refill is not None else PHASE_DRAIN)
        if access.delivered is not None:
            _collect(writer, wafer_by_material[access.delivered], lock, phase, number)
        if refill is not None and access.access != LOADLOCK_ACCESS_DELIVER:
            _supply(writer, refill, lock, phase, number)

    return tuple(writer)


def build_cycle_plan(
    topology: CycleTopology,
    *,
    problem: Optional[Problem] = None,
    initial_state: Any = None,
    occupancy: Optional[CycleOccupancy] = None,
    loadlock_batch_size: int = 1, clean_overlap=None,
) -> CyclePlan:
    """生成单片循环策略的完整宏动作计划。

    :param topology: 已通过适用性检查的路线与别名事实。
    :param problem: 编译后的调度输入；重算占用投影需要站点类型与双腔视图。
    :param initial_state: 可选现场快照；空机启动可省略。
    :param occupancy: 预先收集的占用；缺省时由 ``problem`` 与快照现场收集。
    :param loadlock_batch_size: 分向锁采用的压力批大小，不修改共享锁模板。
    :return: 含 VAC/ATM 两条宏步骤队列与 LoadLock 访问序列的计划。
    """
    if occupancy is None:
        if problem is not None:
            occupancy = collect_cycle_occupancy(problem, topology, initial_state)
        else:
            feed = topology.feed_order
            occupancy = CycleOccupancy(feed_wafers=feed, wafer_by_material={w.mat_id: w for w in feed},
                                       ordinal_by_material={w.mat_id: i for i, w in enumerate(feed, 1)},
                                       node_cursor={w.mat_id: 0 for w in feed})
    opts = dict(problem=problem, initial_state=initial_state, loadlock_batch_size=loadlock_batch_size)
    if topology.route_kind == ROUTE_KIND_REENTRANT:
        from src.planning.reentry import build_reentry_plan
        return build_reentry_plan(topology, occupancy, **opts)
    if topology.lock_mode in (LOCK_MODE_DEDICATED, LOCK_MODE_SINGLE):
        from src.planning.pressure import build_dedicated_plan
        return build_dedicated_plan(topology, occupancy, clean_overlap=clean_overlap, **opts)
    return _build_shared_plan(topology, occupancy, problem)
