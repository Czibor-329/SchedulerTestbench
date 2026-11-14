"""从冻结 PJob 的前置带片清洁义务读取资源上界所需的 Dummy 通行流量。

MaterialCount 按 PM、PJob 计访问趟数；库存仅决定可达 DummyPort，不决定趟数。
合成直接单真空区的归库往返路线，不读取算法合成结果或 MoveList；多真空区和复杂
条件明确拒绝或放松可选义务。带片清洁与逐趟空腔 WAC 时长同时计入目标 PM。
"""

from collections import Counter
from copy import deepcopy
from dataclasses import replace
from typing import Mapping

from app.backend.theory_capacity.resource_capacity_input import (
    ResourceCapacityInput, ResourceCapacityUnsupported, _linear_steps, _product, _seconds,
)


def _mandatory_tasks(route: Mapping) -> list[tuple[str, dict]]:
    """解析每个 PM 的前置带片任务；正 IdleTime 等条件义务按可能不触发放松。"""
    result = []
    for chamber, conditions in (route.get("PrePJob") or {}).items():
        for condition in conditions:
            orders = {str(row.get("Alias", "")): row for row in condition.get("ExecuteOrder") or []}
            for alias, tasks in (condition.get("CheckConditions") or {}).items():
                for task in tasks:
                    count = _seconds(task.get("MaterialCount", 0), "Dummy MaterialCount")
                    if count <= 0:
                        continue
                    if count.denominator != 1:
                        raise ResourceCapacityUnsupported("INVALID_DUMMY_COUNT", "Dummy MaterialCount 必须为整数趟数")
                    order = orders.get(str(alias), {})
                    variable = str(order.get("StateVariableName") or "")
                    thresholds = order.get("ThresholdValueList") or []
                    if order.get("Conditions") or order.get("Rule") or variable not in ("", "IdleTime"):
                        raise ResourceCapacityUnsupported("UNSUPPORTED_DUMMY_CONDITION", "无法证明复杂 Dummy 条件的必要通行次数")
                    if variable == "IdleTime" and (not thresholds or _seconds(thresholds[0], "Dummy IdleTime Min") > 0):
                        continue
                    result.append((str(chamber), {**task, "MaterialCount": int(count)}))
    return result


def _trip_route(route: Mapping, chamber: str, ports: set[str], problem: ResourceCapacityInput) -> tuple:
    """把产品原始链裁成一趟 DummyPort→指定 PM→DummyPort，保留授权锁和机器人。

同一真空区内删除非目标加工站及其出站 Robot，保留其它中转站；多真空区不能
照搬产品全路线制造并非必需的锁通行，因此拒绝，等待专门的分区通行模型。
    """
    steps = deepcopy(_linear_steps(route))
    robot_names = {visit.get("StationName") for step in steps[1::2] for visit in step.get("Visits", [])}
    if len(robot_names) > 2:
        raise ResourceCapacityUnsupported("UNSUPPORTED_DUMMY_TOPOLOGY", "Dummy 通行上界暂不支持多真空区路线")
    kept, found = [], False
    for index in range(0, len(steps), 2):
        step = steps[index]
        if index in (0, len(steps) - 1):
            step["Visits"] = [{"StationName": name, "MoveTimeOffset": {}} for name in sorted(ports)]
        else:
            visits = step.get("Visits") or []
            match = next((visit for visit in visits if visit.get("StationName") == chamber), None)
            processing = step.get("NeedProcess") or any(
                "process" in str(problem.stations.get(visit.get("StationName"), {}).get("Type", "")).casefold()
                for visit in visits
            )
            if match is not None and not found:
                has_lock = any(str(problem.stations.get(visit.get("StationName"), {}).get("Type", "")).casefold() == "loadlock"
                               for station_step in steps[::2] for visit in station_step.get("Visits", []))
                atmosphere_names = {visit.get("StationName") for visit in steps[1].get("Visits", [])}
                target_robots = {visit.get("StationName") for robot_step in (steps[index - 1], steps[index + 1])
                                 for visit in robot_step.get("Visits", [])}
                if has_lock and target_robots.intersection(atmosphere_names):
                    raise ResourceCapacityUnsupported("UNSUPPORTED_DUMMY_TOPOLOGY", "大气侧目标 PM 不能照搬产品的真空锁旅程")
                step["Visits"], found = [match], True
            elif processing:
                continue
        step["NeedProcess"] = False  # 先建立通行链，目标清洁工时随后由义务配方补入。
        if kept:
            kept.append(steps[index - 1])
        kept.append(step)
    if not found:
        raise ResourceCapacityUnsupported("UNMATCHED_DUMMY_CHAMBER", f"Dummy 目标 {chamber} 不在所属产品路线")
    for index, step in enumerate(kept):
        step["StepID"] = index
        step["PostStepID"] = [index + 1] if index + 1 < len(kept) else []
    return _product({"RouteSteps": kept}, problem.stations, problem.robots, {}, boundary_type="dummyport")


def read_dummy_capacity_flows(context: Mapping, problem: ResourceCapacityInput,
                             product_instances: Mapping) -> tuple[Counter, list[dict]]:
    """返回必要趟数 Counter 与可解释义务，重复 update/PJob 不重复收费且不修改输入。

优先使用 ProcessJobs.OriginRoute，旧冻结输入缺少 ProcessJobs 时取同 PJob 首份完整
产品路线。仅处理有有效产品的 PJob；物理 Dummy 复用、NeedSchedule 与现场位置不改变
静态通行次数。重复 PJob 的清洁定义变化时拒绝，不把最后一次快照当成新任务。
    """
    routes = {}
    for (job, _), route in product_instances.items():
        routes.setdefault(job, route)
    declared, inventory = {}, {}
    for update in context.get("updates") or []:
        for material in update.get("Materials") or []:
            port = str(material.get("SrcPortName") or "")
            if str(problem.stations.get(port, {}).get("Type", "")).casefold() == "dummyport":
                inventory.setdefault((port, str(material.get("ID"))), material)
        for job in update.get("ProcessJobs") or []:
            name, origin = str(job.get("JobName") or ""), job.get("OriginRoute") or {}
            if name not in routes:
                continue
            if name in declared and declared[name].get("PrePJob") != origin.get("PrePJob"):
                raise ResourceCapacityUnsupported("DYNAMIC_DUMMY_OBLIGATION", "同一 PJob 的 Dummy 清洁义务发生变化")
            declared.setdefault(name, origin)
    flows, obligations = Counter(), []
    for name, route in routes.items():
        origin = declared.get(name, route)
        for chamber, task in _mandatory_tasks(origin):
            ports = {str(material["SrcPortName"]) for material in inventory.values()
                     if not material.get("AccessiblePM") or chamber in material["AccessiblePM"]}
            if not ports:
                raise ResourceCapacityUnsupported("MISSING_DUMMY_INVENTORY", f"{chamber} 缺少可达 DummyPort 库存")
            trip = _trip_route(origin, chamber, ports, problem)
            from app.backend.theory_capacity.chamber_resource_load import recipe_seconds
            clean_seconds = recipe_seconds(problem.recipes, chamber, task.get("CleanRecipe"))
            if task.get("EmptyCleanRecipeAfterMaterial"):
                clean_seconds += recipe_seconds(problem.recipes, chamber, task["EmptyCleanRecipeAfterMaterial"])
            trip = tuple(tuple(replace(option, process_seconds=clean_seconds) if option.station == chamber else option
                               for option in stage) for stage in trip)
            count = task["MaterialCount"]
            flows[trip] += count
            obligations.append({"pjob": name, "chamber": chamber, "task": str(task.get("TaskName") or ""),
                                "requiredTrips": count, "dummyPorts": sorted(ports),
                                "hasEmptyWac": bool(task.get("EmptyCleanRecipeAfterMaterial"))})
    return flows, obligations
