"""Cycle 单片循环策略的路线识别与资源别名映射。

本模块只负责把编译后的 :class:`~src.model.Problem` 解释成单片
LoadLock 循环模板所需的最小事实：锁分工、加工路线类型、``A/B``、``I/O`` 或 ``L`` 压力资源别名、
``PM1``/``PM2``/``PM3`` 加工腔别名、大气/真空机器人身份，以及本策略是否
支持该输入。共享进出锁组支持四种路线，固定分向组开放单节点、串行和并行；
单组进出锁开放单节点、串行和并行；重入共享锁按物理 PM 相位循环，其它锁分工
保留逐片完成加工链的协议；固定 PM 重复环也支持真实双 VAC 桥接。
它不做任何调度决策，也不复制门、压力或机器人物理逻辑。

双腔输入在编译后是逻辑对片视图：一把逻辑锁、一个逻辑调度单元。本策略把
该逻辑单元当成循环模板里的“一片”，瞬时占用仍是每个压力域一个单元，并不
把四片物理晶圆打进同一宏周期。重算时允许非空快照和已裁掉前缀的残留晶圆；
路线形态以仍含完整进出 LoadLock 的参考晶圆为准，残留晶圆的加工链必须对
齐参考加工链后缀。编译会把在制片钉到当前腔，残留候选可以是该工序参考
候选的非空子集，不能因此判成混跑。

判定结果由 :mod:`src.planning.flow` 用来生成宏动作计划，
由 :mod:`src.strategy.controller` 用来匹配原子动作候选。
适用性检查失败时返回 :class:`CycleUnsupported`，调用方必须明确拒绝该输入，
不得清空现场、裁剪约束或扩大 Route 候选后冒充支持。

术语与模板依据文档仓库 ``pages/algorithm/24-cycle.md``。
"""
from __future__ import annotations
import json
from pathlib import Path
from dataclasses import dataclass, field, replace
from typing import Any, List, Mapping, Optional, Sequence, Tuple
from src.model import Problem, Stage, Wafer


# 双共享组使用 A/B，分向组使用 I/O；单组进出使用唯一逻辑压力域 L。
REQUIRED_PRESSURE_DOMAIN_COUNT = 2
LOCK_MODE_SHARED = "shared-bidirectional"
LOCK_MODE_DEDICATED = "dedicated-entry-exit"
LOCK_MODE_SINGLE = "single-bidirectional"

# 一个压力域在任意瞬间最多容纳的物理产品晶圆数。

# LoadLock 交换事务需要在同一次开门内占用两个不同逻辑槽，因此压力域的
# 物理容量必须不小于 2；单片语义由策略保证瞬时占用不超过 1 片。
MINIMUM_PRESSURE_DOMAIN_CAPACITY = 2

# 真空段的 LL 交换与 PM 换片都需要 VAC 临时持有两片，因此 VAC 必须具备
# 两个独立持片位且支持交换。
REQUIRED_VACUUM_HAND_COUNT = 2

# ATM 只做单片取放：取成品、送回原 LP、再取生片、放入锁。一个持片位即可，
# 且全流程不得出现换片。目标设备的 ATM 正是单臂不可换片，因此这里不能沿用
# VAC 的能力要求，否则会在路线规划前就拒绝正确硬件。
REQUIRED_ATMOSPHERE_HAND_COUNT = 1

# ATM 在任意时刻最多持有的产品晶圆数。四段式回补协议依赖这条不变式。

# 四种非重入路线及独立的逐片重入路线。
ROUTE_KIND_SINGLE_NODE = "single-node"
ROUTE_KIND_PARALLEL = "parallel"
ROUTE_KIND_SERIAL = "serial"
ROUTE_KIND_MIXED = "mixed"
ROUTE_KIND_REENTRANT = "reentrant"

# 重算残留晶圆可能已经过了入口 LoadLock；参考路线若缺入口，用该哨兵下标。
MISSING_ENTRY_STAGE_INDEX = -1

# 各路线的典型启动轮数，用于兼容既有两道以内模板测试。实际启动轮数由
# ``CycleTopology.startup_round_count`` 按加工链驻留位数计算。
STARTUP_ROUND_COUNT = {
    ROUTE_KIND_SINGLE_NODE: 2,
    ROUTE_KIND_PARALLEL: 4,
    ROUTE_KIND_SERIAL: 3,
    ROUTE_KIND_MIXED: 4,
}

_LOADLOCK_STATION_TYPE = "loadlock"


@dataclass(frozen=True)
class CycleUnsupported:
    """本策略不支持该输入时的结构化拒绝结果。

    :param reason: 稳定错误码，便于测试与诊断断言。
    :param detail: 面向使用者的中文原因说明。
    """

    reason: str
    detail: str



_REJECTIONS = json.loads(Path(__file__).with_name("topology_rejections.json").read_text(encoding="utf-8"))


def unsupported(case, *values):
    rule = _REJECTIONS[case]
    return CycleUnsupported(rule["reason"], rule["detail"].format(*values))


@dataclass(frozen=True)
class ProcessNode:
    """路线中的一道加工工序及其固定候选腔。

    :param stage_index: 该工序在晶圆 ``stages`` 中的下标。
    :param chambers: 该工序的候选加工腔，顺序取自 Route 候选顺序，
        决定 ``PM`` 别名编号和固定轮转分配。
    """

    stage_index: int
    chambers: Tuple[str, ...]


@dataclass(frozen=True)
class CycleTopology:
    """单片循环策略所需的路线事实与资源别名映射。

    :param route_kind: 四种非重入形态或独立的 ``reentrant`` 重入形态。
    :param route_name: 该批晶圆共用的路线名。
    :param atmosphere_robot: 大气侧机器人名（文档中的 ``ATM``）。
    :param vacuum_robot: 真空侧机器人名（文档中的 ``VAC``）。
    :param pressure_domains: ``A``、``B`` 别名对应的 LoadLock 站点名。
    :param entry_stage_index: 入口 LoadLock 工序在 ``stages`` 中的下标。
    :param process_nodes: 入口与出口 LoadLock 之间的加工工序序列。
    :param chamber_aliases: ``PM1``/``PM2``/``PM3`` 别名到物理腔的映射。
    :param feed_order: 按输入顺序排列的晶圆，``feed_order[n - 1]`` 即 ``w[n]``。
    :param lock_mode: 共享进出或固定单进单出；与 ``route_kind`` 分别标识两层事实。
    """

    route_kind: str
    route_name: str
    atmosphere_robot: str
    vacuum_robot: str
    pressure_domains: Tuple[str, ...]
    entry_stage_index: int
    process_nodes: Tuple[ProcessNode, ...]
    chamber_aliases: Mapping[str, str]
    feed_order: Tuple[Wafer, ...]
    # 锁分工与加工路线形态分别标识，不能把两组 single-node 等模板混为一组。
    lock_mode: str = LOCK_MODE_SHARED
    assignment_phase: int = 0
    downstream_robot: str = ""
    cascade_bridges: Tuple[str, ...] = ()
    cascade_chamber_robots: Mapping[str, str] = field(default_factory=dict)


    @property
    def startup_round_count(self) -> int:
        """本路线的启动轮数，用于阶段标签复核。"""
        if self.route_kind == ROUTE_KIND_REENTRANT:
            if self.lock_mode == LOCK_MODE_SHARED:
                from src.planning.reentry import identify_reentry_template
                template = identify_reentry_template(self)
                if template is not None:
                    return len(template.startup_depths)
            return 1
        resident_slots = sum(len(node.chambers) for node in self.process_nodes)
        if self.downstream_robot:
            resident_slots += len(self.cascade_bridges)
        return resident_slots + int(self.lock_mode not in (LOCK_MODE_DEDICATED, LOCK_MODE_SINGLE))

    def pressure_domain_alias(self, station: str) -> str:
        """返回压力资源的 ``A``/``B`` 别名；未知站点返回原名。"""
        aliases = ("L",) if self.lock_mode == LOCK_MODE_SINGLE else (("I", "O") if self.lock_mode == LOCK_MODE_DEDICATED else ("A", "B"))
        return dict(zip(self.pressure_domains, aliases)).get(station, str(station))

    def vacuum_process_stages(self, wafer):
        chambers = {str(pm) for node in self.process_nodes for pm in node.chambers}
        return [stage for stage in wafer.stages if stage.stage_type == "process"
                and any(str(name) in chambers for name in stage.stations if name)]

    def feed_lock(self, feed_round: int) -> str:
        """返回 VAC 第 ``feed_round`` 次发片使用的 LoadLock 站点名。

        依据文档第 4.4 节：奇数次使用 ``A``，偶数次使用 ``B``。

        :param feed_round: 从 1 开始的发片轮次。
        """
        if feed_round < 1:
            raise ValueError(f"发片轮次必须从 1 开始，收到 {feed_round}")
        if self.lock_mode in (LOCK_MODE_DEDICATED, LOCK_MODE_SINGLE):
            return self.pressure_domains[0]
        return self.pressure_domains[(feed_round - 1) % REQUIRED_PRESSURE_DOMAIN_COUNT]

    def assigned_chamber(self, feed_ordinal: int, node: ProcessNode) -> str:
        """返回某片晶圆在一道加工工序上的固定加工腔。

        四种路线的固定分配可以统一写成按输入序号对候选腔取模：单节点与
        串行的单候选恒定返回该腔；并行的三候选形成 ``1、4、7…``→``PM1``
        的轮转；混合路线第二道工序的双候选形成奇数片→``PM2``、偶数片→
        ``PM3``。因此本函数即文档第 5 节四张表的固定分配规则。

        :param feed_ordinal: 该晶圆在输入顺序中的编号，从 1 开始。
        :param node: 目标加工工序。
        """
        if feed_ordinal < 1:
            raise ValueError(f"晶圆输入编号必须从 1 开始，收到 {feed_ordinal}")
        return node.chambers[(feed_ordinal - 1 + self.assignment_phase) % len(node.chambers)]


def restore_cycle_assignment_phase(
    topology: CycleTopology, occupied_chambers: Mapping[Any, str],
    *, use_planned_assignments: bool = True,
) -> CycleTopology:
    """由现场并行工序在制片恢复轮转，不从新编号重新开轮。

    重算会裁去已回盒片，输入序号随之平移；每个已占用 PM 都给出一个
    候选腔轮转相位锚点。锚点必须一致，否则该现场不属于同一固定轮转。
    适用于三种锁分工的纯并行路线，以及共享锁首道或后道并行的混合路线。
    运行中目标准备动作收窄的单腔承诺随后按同一相位继续消费轮转位置，
    不能只保留当前片目标却让后续晶圆从残余序号零相位重新开始。
    唯一候选腔不提供并行轮转证据。返回独立拓扑，原现场不修改。
    """
    if topology.downstream_robot or topology.route_kind == ROUTE_KIND_REENTRANT:
        from math import lcm

        nodes = topology.process_nodes
        phases = set(range(lcm(*(len(node.chambers) for node in nodes))))
        for index, wafer in enumerate(topology.feed_order):
            chamber = occupied_chambers.get(wafer.mat_id)
            if topology.downstream_robot:
                anchors = [(node, chamber) for node in nodes if chamber in node.chambers]
            elif wafer.stages and (chamber or wafer.already_released):
                # 重访同一 PM 时，必须按剩余工序定位，不能只按物理腔名恢复相位。
                first = wafer.stages[0]
                if not chamber and first.completed_process:
                    chamber = first.chamber
                remaining = wafer.process_stages
                offset = len(nodes) - len(remaining)
                anchors = [(nodes[pos], str(stage.chamber)) for pos, stage in enumerate(remaining, offset)
                           if 0 <= pos < len(nodes)]
                position = offset if first.stage_type == "process" else offset - 1
                if chamber and 0 <= position < len(nodes):
                    anchors.append((nodes[position], chamber))
            else:
                continue
            for node, selected in anchors:
                phases = {phase for phase in phases if node.chambers[(index + phase) % len(node.chambers)] == selected}
        if not phases:
            raise ValueError("级联现场各加工段不符合一致的固定轮转相位" if topology.downstream_robot
                             else "重入现场加工工序不符合固定轮转相位")
        return replace(topology, assignment_phase=min(phases))
    parallel_nodes = [node for node in topology.process_nodes if len(node.chambers) > 1]
    if not parallel_nodes:
        return topology
    chambers = parallel_nodes[0].chambers
    # 已发片的残余路线保留上代选腔，即使所有 PM 暂时都被 Dummy 占用，
    # VAC/入口锁中的产品仍是轮转锚点；不能在清洁交接中重置为零相位。
    anchors = dict(occupied_chambers)
    for wafer in topology.feed_order:
        if wafer.is_dummy:
            continue
        if wafer.mat_id in anchors:
            continue
        if use_planned_assignments and wafer.cycle_parallel_chamber in chambers:
            anchors[wafer.mat_id] = wafer.cycle_parallel_chamber
            continue
        if not wafer.already_released:
            continue
        remaining = wafer.process_stages
        selected = next((stage.chamber for stage in remaining if stage.chamber in chambers), None)
        if selected is not None:
            anchors[wafer.mat_id] = selected
    phases = {
        (chambers.index(anchors[wafer.mat_id]) - index) % len(chambers)
        for index, wafer in enumerate(topology.feed_order)
        if anchors.get(wafer.mat_id) in chambers
    }
    if len(phases) > 1:
        raise ValueError("现场加工腔占用不符合一致的固定轮转相位")
    return replace(topology, assignment_phase=next(iter(phases), 0))


def apply_cycle_chamber_assignments(
    problem: Problem,
    topology: CycleTopology,
    *,
    occupied_chambers: Optional[Mapping[Any, str]] = None,
    assigned_locks: Optional[Mapping[Any, str]] = None,
) -> None:
    """把每片产品晶圆的真空加工工序和入口 LoadLock 钉到模板固定分配。

    内核在存在空腔清洁义务时只允许 ``Stage.chamber`` 作为下一站，不再展开
    ``cands``。并行与混合路线的编译默认腔是候选列表首项；若不按输入序号
    钉死分配，所有晶圆都会被送进 ``PM1``，固定轮转随之失败。候选列表本身
    保留，路线识别仍能读出并行/混合形态。

    重算补片时编译默认入口锁也可能和循环相位不一致：例如下一片应进
    ``A``，Route 却把 ``chamber`` 写成 ``B``。两把锁都在候选里时，必须把
    入口钉到循环分配的那一把，ATM 才能把生片放到 VAC 下一轮要换的锁上。
    出口锁不钉死，收尾和稳态仍按轮次交替交付。

    重算残留晶圆的 ``stages`` 已经裁掉前缀，不能再用参考路线的绝对下标。
    已在机的当前加工腔保持现场占用，只钉尚未执行的后续工序。
    若实时层已因运行中的开门/转位把下一工序候选收窄为单腔，该物理承诺
    优先于模板轮转，不能在这里重新扩回按序号计算的其它腔。

    :param problem: 编译后的调度输入；本函数就地修改其 ``stages``。
    :param topology: 已通过适用性检查的路线事实。
    :param occupied_chambers: 物料 ID 到当前占用加工腔的映射；缺省表示空机。
    :param assigned_locks: 待进真空晶圆到入口 LoadLock 的映射；缺省不改锁。
    """
    del problem
    occupied = dict(occupied_chambers or {})
    assigned = dict(assigned_locks or {})
    node_count = len(topology.process_nodes)
    parallel = next((node.chambers for node in topology.process_nodes if len(node.chambers) > 1), ())
    ordinal = 0
    for wafer in topology.feed_order:
        # Dummy 单趟已经由投影阶段钉到目标 PM；这里仅让它占用轮转序号，
        # 不能再按产品 ProcessNode 覆写其固定腔室。重算时仅剩归库的尾段
        # 已在此前消费过相位，不得把当前 PM 和后续产品整体再平移一位。
        if wafer.is_dummy:
            if any(stage.stage_type == "process" for stage in wafer.stages):
                ordinal += 1
            continue
        ordinal += 1
        lock = assigned.get(wafer.mat_id)
        if lock:
            entry_index, _exit_index = locate_loadlock_stages(wafer)
            if entry_index is not None:
                stage = wafer.stages[entry_index]
                if str(lock) in _stage_candidates(stage):
                    stage.chamber = str(lock)
        stages = topology.vacuum_process_stages(wafer)
        offset = max(0, node_count - len(stages))
        current = occupied.get(wafer.mat_id)
        for stage, node in zip(stages, topology.process_nodes[offset:]):
            candidates = _stage_candidates(stage)
            if stage is wafer.stages[0] and current in node.chambers:
                stage.chamber = current
            elif len(candidates) == 1 and candidates[0] in node.chambers:
                stage.chamber = candidates[0]
            else:
                stage.chamber = topology.assigned_chamber(ordinal, node)
        if parallel and topology.route_kind != ROUTE_KIND_REENTRANT:
            selected = next((stage.chamber for stage in stages if stage.chamber in parallel), None)
            if selected is not None:
                wafer.cycle_parallel_chamber = selected


def station_type(problem: Problem, station: str) -> str:
    """返回站点类型的小写形式，未知站点返回空串。"""
    chamber = problem.chambers.get(str(station))
    return str(chamber.type).casefold() if chamber is not None else ""


def _stage_candidates(stage: Stage) -> Tuple[str, ...]:
    """返回工序的候选站点；无显式候选时退回已分配腔。"""
    return tuple(dict.fromkeys(str(name) for name in stage.cands or () if name)) or (str(stage.chamber),)


def requires_dummy_wac(wafer: Wafer, chamber: str, problem: Problem) -> bool:
    """按该趟加工腔与产品归属判断空腔 WAC，避免其它 PM 的配置改变普通 Dummy 交接。"""
    return any(
        (stage.stage_type == "process" or stage.completed_process)
        and stage.chamber == chamber and stage.dummy_owner
        and any(chamber in spec.visits and
                (not spec.pjob_name or spec.pjob_name == stage.dummy_owner)
                for spec in problem.dummy_wac)
        for stage in wafer.stages
    )


def _product_wafers(problem: Problem) -> List[Wafer]:
    """返回按输入顺序排列的产品晶圆，不把 Dummy 复合路线用于形态识别。

    ``wid`` 是编译层给出的全局发片优先序，因此直接按它排序即可复现
    业务发片顺序，不需要策略自行重排 Job。
    """
    return sorted(
        (wafer for wafer in problem.wafers if not wafer.is_dummy),
        key=lambda wafer: int(wafer.wid),
    )


def _reject_cleaning_and_timing(problem: Problem) -> Optional[CycleUnsupported]:
    """拒绝尚未接入精确定时复核的驻留与 Q-time。

    这里区分两类边界，不能合并成一个“清洁不支持”：

    - **已承接**：PreClean、PostClean 与产品周期 WacClean 都是不带片的空腔
      清洁，义务由 Machine 的清洁账本权威判定，策略只需按其候选推进；
      双腔逻辑对片在编译后与单片模板同构，每个压力域仍只容纳一个逻辑单元。
    - **已承接**：Dummy 带片清洁与 DummyWAC 由编译器合成物料，Cycle 将其
      投影为产品前缀并复用同一循环；空腔段仍由 Machine 权威执行。
    - **仍不支持**：驻留上限与 Q-time，它们需要精确定时复核，必须明确
      报告而不是悄悄放宽。
    """
    has_dummy_material = any(wafer.is_dummy for wafer in problem.wafers)
    if (problem.dummy_clean or problem.dummy_wac) and not has_dummy_material:
        return unsupported('dummy-cleaning-not-supported')
    if any(float(stage.residency) >= 0 or float(stage.qtime) >= 0
           for wafer in problem.wafers for stage in wafer.stages):
        from src.planning.limits import find_impossible_time_limit

        impossible = find_impossible_time_limit(problem)
        if impossible is not None:
            return CycleUnsupported(impossible.reason, impossible.detail)
    for wafer in problem.wafers:
        for stage in wafer.stages:
            if float(stage.residency) >= 0.0:
                return unsupported('residency-not-supported', wafer.mat_id)
            if float(stage.qtime) >= 0.0:
                return unsupported('qtime-not-supported', wafer.mat_id)
    return None


def _is_internal_cascade_bridge(wafer: Wafer, stage: Stage) -> bool:
    """按相邻机器人角色区分内部桥，外锁即使命名 UBR/DBR 也不误判。"""
    atmosphere = str(wafer.transports[-1]) if wafer.transports else ""
    incoming, outgoing = str(stage.in_robot), str(stage.out_robot)
    return bool(incoming and outgoing and incoming != outgoing
                and atmosphere not in {incoming, outgoing}
                and set(stage.stations) <= {"UBR", "DBR"})


def locate_loadlock_stages(wafer: Wafer) -> Tuple[Optional[int], Optional[int]]:
    """返回晶圆路线中入口与出口 LoadLock 工序的下标。"""
    entry_index: Optional[int] = None
    exit_index: Optional[int] = None
    for index, stage in enumerate(wafer.stages):
        if stage.stage_type != _LOADLOCK_STATION_TYPE:
            continue
        # 内部级联桥不是大气供片/回盒的外锁；裁剪到前区 PM 后也不可误作完整路线。
        if _is_internal_cascade_bridge(wafer, stage):
            continue
        if stage.ll_type == "entry" and entry_index is None:
            entry_index = index
        elif stage.ll_type == "exit":
            exit_index = index
    return entry_index, exit_index


def _classify_route_kind(process_nodes: Sequence[ProcessNode]) -> Optional[str]:
    """先识别跨工序候选交叠，再按工序数和候选腔数判定非重入形态。

    单节点与并行都只有一道加工工序，区别在候选腔数量；串行与混合都有
    多道工序。两道及以上且每道只有一个候选腔时属于串行；混合目前只
    包括两道工序中的后道并行，或首道两腔、后道单腔。三道及以上只开放
    纯串行，不放宽为多层并行或混合路线。存在物理 PM 重复时走独立重入模板。
    """
    seen: set[str] = set()
    for node in process_nodes:
        if seen.intersection(node.chambers):
            return ROUTE_KIND_REENTRANT
        seen.update(node.chambers)
    sizes = tuple(len(node.chambers) for node in process_nodes)
    if len(sizes) == 1:
        return ROUTE_KIND_SINGLE_NODE if sizes == (1,) else ROUTE_KIND_PARALLEL
    if sizes and all(size == 1 for size in sizes):
        return ROUTE_KIND_SERIAL
    if len(sizes) == 2 and (sizes[0] == 1 or sizes == (2, 1)):
        return ROUTE_KIND_MIXED
    return None


def _compatible_route_signature(wafer: Wafer) -> Tuple[Any, ...]:
    """返回用于判定“同一兼容路线”的真空与校准形态，忽略实例化路线名。

    平台会把同一 Route 模板按 CJob/PJob 克隆成 ``PM1/PM2/PM3__1.C1.P1`` 这类
    实例名。名称不同不等于路线混跑；真正会破坏固定 PM 分配的是加工链形态
    不同。LoadPort 来源口可以不同，因此 source/sink 站点名不进入签名。
    """
    tokens: List[Any] = []
    for stage in wafer.stages:
        stage_type = str(stage.stage_type)
        if stage_type in {"source", "sink"}:
            continue
        if stage_type == _LOADLOCK_STATION_TYPE:
            candidates = _stage_candidates(stage)
            if _is_internal_cascade_bridge(wafer, stage):
                candidates = ("UBR", "DBR")
            tokens.append((stage_type, str(stage.ll_type), candidates))
            continue
        tokens.append((stage_type, _stage_candidates(stage)))
    return tuple(tokens)


def _process_chain(wafer: Wafer) -> Tuple[Tuple[str, ...], ...]:
    """返回晶圆剩余加工工序的候选腔序列，供重算残留晶圆做后缀核对。"""
    return tuple(
        _stage_candidates(stage)
        for stage in wafer.stages
        if stage.stage_type == "process"
    )


def _is_process_chain_suffix(remaining, reference):
    return len(remaining) <= len(reference) and all(left and set(left).issubset(right)
        for left, right in zip(reversed(remaining), reversed(reference)))


def _infer_robot_roles(
    wafer: Wafer,
    entry_index: Optional[int],
    exit_index: int,
) -> Tuple[str, str]:
    """从参考晶圆的搬运链识别 ATM 与 VAC。

    完整进出循环用入口 LoadLock 两侧的 hop；重算残留若已过入口，则加工 hop
    归 VAC，通往 sink 的 hop 归 ATM。
    """
    transports = wafer.transports
    if entry_index is not None and 0 < entry_index < len(transports):
        return str(transports[entry_index - 1]), str(transports[entry_index])
    if not transports:
        return "", ""
    hops = list(zip(transports, wafer.stages, wafer.stages[1:]))
    vacuum = next((robot for robot, stage, target in hops
                   if "process" in (stage.stage_type, target.stage_type)), transports[0])
    atmosphere = next((robot for index, (robot, _, target) in reversed(list(enumerate(hops)))
                       if target.stage_type == "sink" or index >= exit_index), transports[-1])
    return str(atmosphere), str(vacuum)



def _collect_process_nodes(
    wafer: Wafer,
    entry_index: Optional[int],
    exit_index: int,
) -> List[ProcessNode] | CycleUnsupported:
    """收集入口与出口 LoadLock 之间的加工工序；缺入口时收集出口前的剩余加工。"""
    start = entry_index + 1 if entry_index is not None else 0
    process_nodes: List[ProcessNode] = []
    for index in range(start, exit_index):
        stage = wafer.stages[index]
        if stage.stage_type == "process":
            process_nodes.append(ProcessNode(index, _stage_candidates(stage)))
            continue
        if stage.stage_type in {"source", _LOADLOCK_STATION_TYPE}:
            continue
        return unsupported('unsupported-intermediate-stage', stage.stage_type)
    return process_nodes


def analyze_cycle_topology(
    problem: Problem,
    *,
    initial_state: Any = None,
) -> CycleTopology | CycleUnsupported:
    """识别单片循环模板所需的路线类型与资源别名。

    检查顺序为：基准工艺前提 → 单一兼容路线 → 入口/出口 LoadLock →
    三种锁分工及相应压力域容量 → 机器人持片与交换能力 → 加工工序形态。
    任一项不成立都返回带稳定错误码的 :class:`CycleUnsupported`。
    非空快照不在此拒绝；计划层按现场占用续编模板。

    :param problem: 编译后的调度输入。
    :param initial_state: 可选的实时现场快照；本函数不再据此拒绝输入。
    :return: 成功时返回 :class:`CycleTopology`，否则返回 :class:`CycleUnsupported`。
    """
    del initial_state
    wafers = _product_wafers(problem)
    if not wafers:
        # N=0 不是不支持，而是没有可发的晶圆；由计划层生成空计划。
        return unsupported('empty-input')

    rejection = _reject_cleaning_and_timing(problem)
    if rejection is not None:
        return rejection

    # 单一兼容路线：四张模板按同一真空加工形态定义。平台会为每个 CJob
    # 克隆 Route 实例名，因此不能用 ``route_name`` 字符串判断混跑。
    # 重算残留晶圆会裁掉已完成前缀，签名与新任务完整路线不同；完整进出
    # 循环的晶圆必须同形态，残留加工链必须对齐参考加工链后缀。
    bounds = {id(wafer): locate_loadlock_stages(wafer) for wafer in wafers}
    complete_wafers = []
    residual_wafers = []
    for wafer in wafers:
        entry, exit_ = bounds[id(wafer)]
        if entry is not None and exit_ is not None and 0 < entry < exit_:
            complete_wafers.append(wafer)
        else:
            residual_wafers.append(wafer)
    if complete_wafers and all(
        any(_is_internal_cascade_bridge(wafer, stage) for stage in wafer.stages)
        for wafer in complete_wafers
    ):
        # 同一加工链可混用共享锁与分向锁授权，整批只采用双方都授权的方向。
        # 不扩展任何 Route 候选；其它加工/校准差异仍由下面的签名检查拒绝。
        for direction in (0, 1):
            stages = [wafer.stages[bounds[id(wafer)][direction]]
                      for wafer in complete_wafers]
            common = set.intersection(*(set(_stage_candidates(stage)) for stage in stages))
            if common:
                for stage in stages:
                    stage.cands = [name for name in _stage_candidates(stage) if name in common]
                    if stage.chamber not in common:
                        stage.chamber = stage.cands[0]
    reference_pool = complete_wafers or wafers
    signatures = {_compatible_route_signature(wafer) for wafer in reference_pool}
    if len(signatures) != 1:
        return unsupported('mixed-shapes', len(signatures))
    reference = max(reference_pool, key=lambda w: (len(w.stages), len(_process_chain(w)), -int(w.wid)))
    reference_process = _process_chain(reference)
    for wafer in residual_wafers:
        if not _is_process_chain_suffix(_process_chain(wafer), reference_process):
            return unsupported('residual-route', wafer.mat_id)

    entry_index, exit_index = bounds[id(reference)]
    if exit_index is None:
        return unsupported('missing-loadlock-stage')
    if entry_index is not None and exit_index <= entry_index:
        return unsupported('invalid-loadlock-order')

    exit_candidates = _stage_candidates(reference.stages[exit_index])
    entry_candidates = () if entry_index is None else _stage_candidates(reference.stages[entry_index])
    shared = exit_candidates if entry_index is None else tuple(name for name in entry_candidates if name in exit_candidates)
    lock_mode = LOCK_MODE_SHARED
    if len(entry_candidates) == len(exit_candidates) == 1 and not shared:
        lock_mode = LOCK_MODE_DEDICATED
        pressure_domains = (entry_candidates[0], exit_candidates[0])
    elif len(exit_candidates) == 1 and (entry_candidates == exit_candidates or entry_index is None):
        lock_mode = LOCK_MODE_SINGLE
        pressure_domains = exit_candidates
    elif len(shared) == REQUIRED_PRESSURE_DOMAIN_COUNT:
        pressure_domains = (shared[0], shared[1])
    else:
        return unsupported('separate-entry-exit-locks', list(entry_candidates), list(exit_candidates))
    # 别名按输入路线固定；共享锁保持候选顺序，分向锁保持入口、出口顺序。
    for station in pressure_domains:
        chamber = problem.chambers.get(station)
        if chamber is None or str(chamber.type).casefold() != _LOADLOCK_STATION_TYPE:
            return unsupported('invalid-pressure-domain', station)
        minimum_capacity = 1 if lock_mode != LOCK_MODE_SHARED else MINIMUM_PRESSURE_DOMAIN_CAPACITY
        if int(chamber.capacity) < minimum_capacity:
            return CycleUnsupported(
                "invalid-pressure-domain-capacity" if lock_mode != LOCK_MODE_SHARED
                else "loadlock-swap-unreachable",
                f"LoadLock {station} 的容量为 {chamber.capacity}，"
                f"该锁分工至少需要 {minimum_capacity} 个逻辑槽。",
            )

    atmosphere_robot, vacuum_robot = _infer_robot_roles(reference, entry_index, exit_index)
    if not atmosphere_robot or not vacuum_robot:
        return unsupported('missing-roles')
    if atmosphere_robot == vacuum_robot:
        return unsupported('single-robot-not-supported')
    # 两台机器人的能力要求不同，必须分开检查。VAC 要在 LoadLock 与加工腔
    # 换片，ATM 只做单片取放，把 Swap 当成 ATM 的准入条件会拒绝正确硬件。
    for robot_name in (atmosphere_robot, vacuum_robot):
        if problem.robots.get(robot_name) is None:
            return unsupported('missing-robot', robot_name)
    vacuum = problem.robots[vacuum_robot]
    if int(vacuum.capacity) < REQUIRED_VACUUM_HAND_COUNT:
        return unsupported('vacuum-hand-count', vacuum_robot, vacuum.capacity)
    if not bool(vacuum.can_swap) or bool(vacuum.disable_swap):
        return unsupported('vacuum-swap', vacuum_robot)
    atmosphere = problem.robots[atmosphere_robot]
    if int(atmosphere.capacity) < REQUIRED_ATMOSPHERE_HAND_COUNT:
        return unsupported('atmosphere-hand-missing', atmosphere_robot)

    process_nodes = _collect_process_nodes(reference, entry_index, exit_index)
    if isinstance(process_nodes, CycleUnsupported):
        return process_nodes
    route_kind = _classify_route_kind(process_nodes)
    from src.planning.cascade import analyze_cascade_segment

    cascade = analyze_cascade_segment(problem, reference, atmosphere_robot, vacuum_robot, process_nodes, entry_index, exit_index)
    if isinstance(cascade, CycleUnsupported):
        return cascade
    if cascade and route_kind is None:
        route_kind = ROUTE_KIND_MIXED
    if route_kind is None:
        return unsupported('unsupported-route-shape', len(process_nodes))
    if lock_mode == LOCK_MODE_SINGLE and route_kind not in (ROUTE_KIND_SINGLE_NODE, ROUTE_KIND_SERIAL, ROUTE_KIND_PARALLEL, ROUTE_KIND_REENTRANT):
        return unsupported('single-lock-route-not-yet-supported')
    if lock_mode == LOCK_MODE_DEDICATED and route_kind == ROUTE_KIND_MIXED and not cascade:
        return unsupported('dedicated-route-not-yet-supported')
    # 单集群仍要求唯一 VAC；级联由专用分析器核对三个机器人和两座分向桥。
    for index in range(entry_index or 0, min(exit_index, len(reference.transports))):
        robot = reference.transports[index]
        if cascade or str(robot) == vacuum_robot:
            continue
        if entry_index is not None or any(stage.stage_type == "process" for stage in reference.stages[index:index + 2]):
            return unsupported('vacuum-transport-inconsistent', index, robot, vacuum_robot)

    # 仍含完整进出循环的晶圆必须与参考路线同构；已裁前缀的残留晶圆只核
    # 对加工链后缀，不要求工序数和下标一致。
    for wafer in complete_wafers:
        if len(wafer.stages) != len(reference.stages):
            return unsupported('stage-count', wafer.mat_id)
        wafer_entry, wafer_exit = bounds[id(wafer)]
        if wafer_entry != entry_index or wafer_exit != exit_index:
            return unsupported('lock-stage-position', wafer.mat_id)

    chamber_names = dict.fromkeys(pm for node in process_nodes for pm in node.chambers)
    return CycleTopology(
        route_kind=route_kind,
        route_name=str(reference.route_name),
        atmosphere_robot=atmosphere_robot,
        vacuum_robot=vacuum_robot,
        pressure_domains=pressure_domains,
        entry_stage_index=(
            entry_index if entry_index is not None else MISSING_ENTRY_STAGE_INDEX
        ),
        process_nodes=tuple(process_nodes),
        chamber_aliases={f"PM{i}": name for i, name in enumerate(chamber_names, 1)},
        feed_order=tuple(wafers),
        lock_mode=lock_mode,
        **cascade,
    )
