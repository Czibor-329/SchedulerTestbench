"""Cycle 发片偏序、重入路线边界和清洁规格匹配。"""
from __future__ import annotations
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, Sequence, Tuple
from src.model import Wafer
from dataclasses import dataclass
from src.model import Problem


NORMAL_LOT_JOB_TYPE = 0


SMART_TASK_MODE = 0


CONCURRENT_TASK_MODE = 3


def _material_order(wafer: Wafer) -> tuple[int, int]:
    """返回稳定的 Material ID 顺序键。"""
    return int(wafer.mat_id), int(wafer.wid)


def product_fifo(wafers):
    """按产品所属 CJob、PJob 和路线生成相邻物料对，排除跨趟复用的 Dummy。"""
    groups = defaultdict(list)
    for wafer in wafers:
        if not wafer.is_dummy:
            groups[wafer.cjob_id, wafer.pjob_name, wafer.route_name].append(wafer)
    for group in groups.values():
        group.sort(key=_material_order)
        yield from ((left.mat_id, right.mat_id) for left, right in zip(group, group[1:]))


def _freeze_mapping(values: Dict[Any, Any]) -> tuple[tuple[str, str], ...]:
    """把 Route 中的映射字段转换为可比较的稳定签名。"""
    return tuple(sorted((str(key), repr(value)) for key, value in values.items()))


def _route_signature(wafer: Wafer) -> tuple[tuple[Any, ...], ...]:
    """返回忽略 LoadPort 槽位分配的内部加工路径签名。"""
    stages: list[tuple[Any, ...]] = []
    for stage in wafer.stages[1:-1]:
        stations = tuple(stage.cands) if stage.cands else (str(stage.chamber),)
        stages.append((str(stage.stage_type), stations, float(stage.proc), str(stage.in_robot), str(stage.out_robot),
                       float(stage.residency), str(stage.ll_type), float(stage.clean_time), int(stage.clean_trigger),
                       str(stage.clean_recipe), str(stage.clean_task), float(stage.qtime), str(stage.process_recipe),
                       *map(_freeze_mapping, (stage.process_recipe_by_chamber, stage.process_time_by_chamber,
                                              stage.residency_by_chamber, stage.qtime_by_chamber,
                                              stage.slot_options_by_chamber, stage.move_time_offsets))))
    return tuple(stages)


def _effective_clean_signature(
    specs: Sequence[Any],
    pjob_name: str,
    process_stations: Iterable[str],
) -> tuple[tuple[str, tuple[tuple[float, str, str], ...]], ...]:
    """按与运行时一致的 owner 优先规则提取 PJob 的有效清洁配置。"""
    return tuple((station, tuple(sorted((float(spec.time), str(spec.recipe), str(spec.task))
                                        for spec in _matching_specs(specs, pjob_name, station))))
                 for station in sorted(set(process_stations)))


def _pjob_equivalence_signature(
    rows: Sequence[Wafer],
    *,
    pre_clean: Sequence[Any],
    post_clean: Sequence[Any],
    dummy_wac: Sequence[Any],
) -> tuple[Any, ...]:
    """返回用于判定两个 PJob 是否可按整批优先处理的工艺签名。"""
    pjob_name = str(rows[0].pjob_name)
    stations = _process_resources(rows)
    routes = tuple(sorted({_route_signature(wafer) for wafer in rows}, key=repr))
    return (routes, *(_effective_clean_signature(specs, pjob_name, stations)
                      for specs in (pre_clean, post_clean, dummy_wac)))


def _process_resources(rows: Iterable[Wafer]) -> frozenset[str]:
    """返回一组晶圆 Route 可能占用的加工腔集合。"""
    return frozenset(str(name) for wafer in rows for stage in wafer.stages if stage.stage_type == "process"
                     for name in (stage.stations))


def _shared_resource_components(pjob_groups: Iterable[list[Wafer]]) -> list[list[Wafer]]:
    """按加工资源相交关系合并同优先级 PJob。"""
    components: list[tuple[set[str], list[Wafer]]] = []
    for rows in pjob_groups:
        resources = set(_process_resources(rows))
        # 精简测试或旧任务可能没有加工阶段；此时保守地延续全局前沿。
        matching = [i for i, (group, _) in enumerate(components)
                    if not resources or not group or not resources.isdisjoint(group)]
        if not matching:
            components.append((resources, list(rows)))
            continue
        first = matching[0]
        components[first][0].update(resources)
        components[first][1].extend(rows)
        for index in reversed(matching[1:]):
            merged_resources, merged_rows = components.pop(index)
            components[first][0].update(merged_resources)
            components[first][1].extend(merged_rows)
    return [rows for _, rows in components]


def release_predecessors(
    wafers: Iterable[Wafer],
    *,
    pre_clean: Sequence[Any] = (),
    post_clean: Sequence[Any] = (),
    dummy_wac: Sequence[Any] = (),
) -> Dict[int, Tuple[int, ...]]:
    """返回每片未发晶圆在离开 LoadPort 前必须已发出的晶圆。

    参数:
        wafers: 当前问题中的晶圆集合。

    返回:
        ``wid -> predecessor wids``。同一 CJob、同一 PJob Priority 层中，共享
        加工腔的 PJob 按全局数值 Material ID 串成发片前沿；资源完全独立的
        PJob 分别保持自己的 FIFO。非 Concurrent NormalLot 中，低优先级 CJob
        的每个优先级层首片还会等待更高优先级 CJob 的各层末片离开 LoadPort。
        PJob 跨优先级的完工准入由 Machine 的任务约束检查保证。
    """
    def job_key(wafer):
        return wafer.cjob_id, wafer.pjob_name

    def signature(rows):
        return _pjob_equivalence_signature(rows, pre_clean=pre_clean, post_clean=post_clean, dummy_wac=dummy_wac)

    all_jobs = defaultdict(list)
    pending = defaultdict(list)
    for wafer in wafers:
        if wafer.is_dummy:
            continue
        key = job_key(wafer)
        all_jobs[key].append(wafer)
        if not wafer.already_released:
            pending[key].append(wafer)

    predecessors = defaultdict(set)
    def link(previous, current):
        predecessors[int(current.wid)].add(int(previous.wid))

    equivalent = defaultdict(list)
    layers = defaultdict(lambda: defaultdict(list))
    for (cjob, _), rows in pending.items():
        rows.sort(key=_material_order)
        for previous, current in zip(rows, rows[1:]):
            link(previous, current)
        head = rows[0]
        if int(head.task_mode) == CONCURRENT_TASK_MODE:
            scope = int(head.cjob_job_type), int(head.cjob_priority), int(head.pjob_priority)
            equivalent[scope, signature(rows)].append(rows)
        if cjob:
            layers[cjob][int(head.pjob_priority)].append(rows)

    batched = set()
    for batches in equivalent.values():
        if len(batches) > 1:
            batches.sort(key=lambda rows: _material_order(rows[0]))
            batched.update(job_key(rows[0]) for rows in batches)
            for previous, current in zip(batches, batches[1:]):
                link(previous[-1], current[0])

    # NormalLot 跨盒只需连接优先层的首尾；层内共享资源的晶圆已有 FIFO。
    normal = defaultdict(list)
    for priorities in layers.values():
        by_priority = []
        for priority in sorted(priorities):
            layer = []
            for component in _shared_resource_components(priorities[priority]):
                frontier = sorted(component, key=_material_order)
                layer.extend(frontier)
                for previous, current in zip(frontier, frontier[1:]):
                    if job_key(previous) not in batched and job_key(current) not in batched:
                        link(previous, current)
            by_priority.append(sorted(layer, key=_material_order))
        head = by_priority[0][0]
        if int(head.cjob_job_type) == NORMAL_LOT_JOB_TYPE and int(head.task_mode) != CONCURRENT_TASK_MODE:
            normal[int(head.cjob_priority)].extend(by_priority)
    tails = set()
    for priority in sorted(normal):
        for rows in normal[priority]:
            predecessors[int(rows[0].wid)].update(tails)
        tails.update(int(rows[-1].wid) for rows in normal[priority])

    # Smart 等价盒以完整任务比较，以尚未发出的部分连接硬边。
    cjobs = defaultdict(list)
    for (cjob, _), rows in all_jobs.items():
        if cjob:
            cjobs[cjob].append(rows)
    smart = sorted(cjobs.values(), key=lambda groups: min(_material_order(w) for rows in groups for w in rows))
    previous_boxes = defaultdict(list)
    for groups in smart:
        head = groups[0][0]
        if int(head.cjob_job_type) != NORMAL_LOT_JOB_TYPE or int(head.task_mode) != SMART_TASK_MODE:
            continue
        tasks = []
        for rows in groups:
            compiled = {w.dispatch_task_signature for w in rows}
            task = ("compiled", tuple(sorted(compiled))) if all(compiled) else ("internal", signature(rows))
            tasks.append((int(rows[0].pjob_priority), task))
        key = int(head.cjob_priority), tuple(sorted(tasks, key=repr))
        resources = _process_resources(w for rows in groups for w in rows)
        waiting = [pending[job_key(rows[0])] for rows in groups if job_key(rows[0]) in pending]
        for previous_resources, previous_tails in previous_boxes[key]:
            if not resources.isdisjoint(previous_resources):
                for rows in waiting:
                    predecessors[int(rows[0].wid)].update(previous_tails)
        previous_boxes[key].append((resources, [int(rows[-1].wid) for rows in waiting]))
    return {wid: tuple(sorted(blockers)) for wid, blockers in predecessors.items() if blockers}


@dataclass(frozen=True)
class ReentrantRouteFlow:
    """描述一条重入路线的边界、加工容量和重复访问工序。"""

    entry_stage_index: int
    process_capacity: int


def _build_route_flow(problem: Problem, wafer: Wafer) -> ReentrantRouteFlow | None:
    """从一片代表晶圆构建重入真空段；普通路线返回 ``None``。"""
    locks = [(index, stage.ll_type) for index, stage in enumerate(wafer.stages) if stage.stage_type == "loadlock"]
    entry_index = next((i for i, direction in locks if direction == "entry"), None)
    if entry_index is None:
        return None
    exit_index = next((i for i, direction in locks if i > entry_index and direction == "exit"), None)
    if exit_index is None:
        return None

    visits = Counter(name for stage in wafer.stages[entry_index + 1:exit_index]
                     if stage.stage_type == "process" for name in set(stage.stations) if name in problem.chambers)
    if any(count > 1 for count in visits.values()):
        capacity = sum(max(int(problem.chambers[name].capacity), 1) for name in visits)
        return ReentrantRouteFlow(entry_index, capacity)
    return None


def build_reentrant_route_flows(problem: Problem) -> Dict[str, ReentrantRouteFlow]:
    """按 Route 名返回设备拓扑可证明的重入真空段容量。"""
    flows: Dict[str, ReentrantRouteFlow] = {}
    visited_routes: set[str] = set()
    for wafer in problem.wafers:
        if wafer.route_name in visited_routes:
            continue
        visited_routes.add(wafer.route_name)
        flow = _build_route_flow(problem, wafer)
        if flow is not None:
            flows[wafer.route_name] = flow
    return flows


def _matching_specs(specs, pjob_name: str, chamber: str):
    """返回指定 PJob/PM 的清洁规格，优先使用带 owner 的新格式。"""
    matches = [spec for spec in specs if chamber in spec.visits]
    exact = [spec for spec in matches if spec.pjob_name == pjob_name]
    return exact or [spec for spec in matches if not spec.pjob_name]
