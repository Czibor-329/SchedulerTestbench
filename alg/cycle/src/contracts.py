"""标准 JSON 输入形状和字段校验。"""
from __future__ import annotations

from typing import Any, Mapping, Sequence, TypedDict


class ToolTopologyInput(TypedDict):
    """``init`` 接收的稳定设备能力对象。"""

    Robots: Mapping[str, Mapping[str, Any]]
    Stations: Mapping[str, Mapping[str, Any]]


class RequiredScheduleTaskInput(TypedDict):
    """每次 ``update`` 都必须提供的任务快照。"""

    Materials: Sequence[Mapping[str, Any]]
    ProcessJobs: Sequence[Mapping[str, Any]]
    ControlJobs: Sequence[Mapping[str, Any]]
    ProcessRecipes: Sequence[Mapping[str, Any]]


class ScheduleTaskInput(RequiredScheduleTaskInput, total=False):
    """``update`` 接收的完整任务和可选实时状态对象。"""

    Robots: Mapping[str, Mapping[str, Any]]
    Stations: Mapping[str, Mapping[str, Any]]
    Routes: Mapping[str, Mapping[str, Any]]
    MoveStates: Sequence[Mapping[str, Any]]
    RemoveList: Sequence[int]
    CurrentTime: float


def pressure_transitions(config):
    """依设备顺序读取抽充气的协议标签、方向与原始时长。"""
    for row in config.get("PrePrepareTime") or ():
        if not isinstance(row, Mapping):
            continue
        kind = str(row.get("PrePrepareType") or "").strip().lower()
        if kind.startswith("pump"):
            yield row, "ATM", "VAC"
        elif kind.startswith("vent"):
            yield row, "VAC", "ATM"


def pressure_aliases(transitions):
    aliases = {}
    for row, source, target in transitions:
        for field, side in (("LastItem", source), ("CurrentItem", target)):
            key = str(row.get(field) or "").strip().upper()
            if key:
                aliases[key] = side
    return aliases


def explicit_robot_slots(config: Mapping[str, Any]) -> set[int] | None:
    """解析设备文件中显式声明的 ``Robots.*.Slot`` 可用槽位。

    列表表示具体槽位编号，整数表示从 1 开始的可用槽位数量，映射则沿用
    其键作为槽位编号。字段不存在时返回 ``None``，让旧设备继续由
    ``Capacity`` 与已启用 ``ArmInfo.SlotIDs`` 推导占用上限。
    ``CanMultiTrans`` 只声明 MultiPick/Swap 能力，不增加可持片数。
    """
    if "Slot" not in config:
        return None
    raw_slots = config.get("Slot")
    if isinstance(raw_slots, Mapping):
        candidates = raw_slots.keys()
    elif isinstance(raw_slots, Sequence) and not isinstance(raw_slots, (str, bytes)):
        candidates = raw_slots
    else:
        try:
            slot_count = max(int(raw_slots or 1), 1)
        except (TypeError, ValueError):
            slot_count = 1
        return set(range(1, slot_count + 1))
    slots: set[int] = set()
    for candidate in candidates:
        try:
            slot_id = int(candidate)
        except (TypeError, ValueError):
            continue
        if slot_id >= 1:
            slots.add(slot_id)
    return slots or {1}


def _require_mapping(value: Mapping[str, Any], field: str) -> Mapping[str, Any]:
    """读取必填 object 字段并返回其映射值。"""
    result = value.get(field)
    if not isinstance(result, Mapping):
        raise ValueError(f"{field} 必须是 object")
    return result


def _require_object_list(value: Mapping[str, Any], field: str) -> Sequence[Mapping[str, Any]]:
    """读取必填 object 数组，拒绝缺失、字符串和非 object 元素。"""
    result = value.get(field)
    if not isinstance(result, Sequence) or isinstance(result, (str, bytes)):
        raise ValueError(f"{field} 必须是 object 数组")
    for index, item in enumerate(result):
        if not isinstance(item, Mapping):
            raise ValueError(f"{field}[{index}] 必须是 object")
    return result


def _validate_route(route: Mapping[str, Any], location: str) -> None:
    """要求一条已声明 Route 使用非空标准 RouteSteps。"""
    if "sequence" in route:
        raise ValueError(f"{location} 不再支持 sequence，请提供 RouteSteps")
    route_steps = route.get("RouteSteps")
    if not isinstance(route_steps, Sequence) or isinstance(route_steps, (str, bytes)):
        raise ValueError(f"{location}.RouteSteps 必须是数组")
    if not route_steps:
        raise ValueError(f"{location}.RouteSteps 不能为空")
    for index, step in enumerate(route_steps):
        if not isinstance(step, Mapping):
            raise ValueError(f"{location}.RouteSteps[{index}] 必须是 object")


def validate_tool_topology(value: Mapping[str, Any]) -> None:
    """校验 ``IToolTopo`` 的顶层结构和字典元素类型。"""
    for field in ("Robots", "Stations"):
        entries = _require_mapping(value, field)
        for name, entry in entries.items():
            if not isinstance(entry, Mapping):
                raise ValueError(f"{field}[{name!r}] 必须是 object")


def validate_schedule_task(value: Mapping[str, Any]) -> None:
    """校验 ``IUpdateParams`` 的必填集合及所有已声明 Route。"""
    materials = _require_object_list(value, "Materials")
    process_jobs = _require_object_list(value, "ProcessJobs")
    _require_object_list(value, "ControlJobs")
    _require_object_list(value, "ProcessRecipes")

    routes = value.get("Routes")
    if routes is not None:
        if not isinstance(routes, Mapping):
            raise ValueError("Routes 必须是 object")
        for name, route in routes.items():
            if not isinstance(route, Mapping):
                raise ValueError(f"Routes[{name!r}] 必须是 object")
            _validate_route(route, f"Routes[{name!r}]")

    for index, material in enumerate(materials):
        route = material.get("Route")
        if route is not None:
            if not isinstance(route, Mapping):
                raise ValueError(f"Materials[{index}].Route 必须是 object")
            if "sequence" in route or route.get("Name") or route.get("RouteSteps"):
                _validate_route(route, f"Materials[{index}].Route")

    for index, process_job in enumerate(process_jobs):
        route = process_job.get("OriginRoute")
        if not isinstance(route, Mapping):
            raise ValueError(f"ProcessJobs[{index}].OriginRoute 必须是 object")
        if not str(route.get("Name") or ""):
            raise ValueError(f"ProcessJobs[{index}].OriginRoute.Name 不能为空")
        if "RouteSteps" in route or "sequence" in route:
            _validate_route(route, f"ProcessJobs[{index}].OriginRoute")


def route_prefix(steps):
    """按 PostStepID 把线性 route 步骤排成链（头 = 无前驱）。"""
    by_id = {int(st.get("StepID", i)): st for i, st in enumerate(steps)}
    referenced = {int(nxt) for st in steps for nxt in (st.get("PostStepID") or [])}
    head = next((st for st in steps if int(st.get("StepID", -1)) not in referenced), steps[0])
    chain = []
    cur = head
    seen: set = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        chain.append(cur)
        post = cur.get("PostStepID") or []
        cur = by_id.get(int(post[0])) if post else None
    return chain
