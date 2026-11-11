"""首页测试筛选标签：从已保存的路径及实际清洁引用生成只读分类。

不修改测试、摘要索引或交换格式；由 HTTP 查询按需返回，前端只持有显示缓存。
通道按路线进出口的逻辑 LoadLock 集合判定，双腔成对锁复用设备解析规则。
"""

from collections.abc import Mapping

from app.backend.theory_capacity.device_input import detect_dual_chamber, paired_loadlock_groups
from app.backend.workspace.repository import (
    WORKSPACE_STORE_PATH, get_workspace_device_overview, get_workspace_test,
)


def _names(value):
    """将清洁引用数组或逗号文本转换为去重名称集合。"""
    values = value if isinstance(value, list) else str(value or "").replace("，", ",").split(",")
    return {str(name).strip() for name in values if str(name).strip()}


def _clean_references(config):
    """收集路线、工序及候选 Visit 中实际使用的清洁引用。"""
    names = set()
    for field in ("prePJobCleanRefs", "postPJobCleanRefs", "postCJobCleanRefs", "beforeCleanRefs", "afterCleanRefs"):
        names.update(_names(config.get(field)))
    stages = config.get("stages") or {}
    for stage in stages.values() if isinstance(stages, Mapping) else stages:
        names.update(_clean_references(stage))
    for visit in config.get("visits") or []:
        names.update(_clean_references(visit))
    return names


def classify_test_filter_tags(test, routes, init, shared_cleans=()):
    """按测试引用的所有 PJob 路线计算三类标签，返回去重列表且不修改输入。

    routes 为设备共享模板，init 为标准设备；shared_cleans 仅作为旧配置的定义来源。
    多路径测试可属于多个通道或路径类型；无有效路线时不猜测类型或标记 noclean。
    """
    stations = init.get("Stations") or {}
    groups = paired_loadlock_groups(init.get("Robots") or {}, stations) if detect_dual_chamber(stations) else {}
    logical_locks = {member: group for group, members in groups.items() for member in members}
    lock_names = {name for name, station in stations.items() if station.get("Type") == "LoadLock"} | set(groups)
    templates = {route.get("name"): route for route in routes}
    cleans = {clean.get("name"): clean for clean in [*shared_cleans, *(test.get("cleans") or [])]}
    tags, references = set(), set()
    has_route = False
    for round_row in test.get("rounds") or []:
        for cjob in round_row.get("cjobs") or []:
            for pjob in cjob.get("pjobs") or []:
                route_name = pjob.get("routeRef")
                route = templates.get(route_name)
                if route is None:
                    continue
                has_route = True
                config = pjob.get("routeConfig")
                if not isinstance(config, Mapping):
                    config = (test.get("routeConfigs") or {}).get(route_name, route)
                references.update(_clean_references(config))

                # 通道取实际路线的进出口集合，不使用设备拥有的锁数量推断。
                locks, processes = [], []
                for stage in route.get("stages") or []:
                    candidates = {str(visit.get("stationName")) for visit in stage.get("visits") or [] if visit.get("stationName")}
                    if candidates and candidates <= lock_names:
                        locks.append({logical_locks.get(name, name) for name in candidates})
                    if stage.get("needProcess") and candidates:
                        processes.append(candidates)
                if len(locks) == 2:
                    incoming, outgoing = locks
                    if incoming == outgoing and len(incoming) == 2:
                        tags.add("shared-bidirectional")
                    elif incoming == outgoing and len(incoming) == 1:
                        tags.add("single-bidirectional")
                    elif len(incoming) == len(outgoing) == 1 and incoming.isdisjoint(outgoing):
                        tags.add("dedicated-entry-exit")

                # 重入优先；多工序中含任意并行候选的非重入路线归为混合。
                if any(left & right for index, left in enumerate(processes) for right in processes[index + 1:]):
                    tags.add("reentrant")
                elif len(processes) == 1:
                    tags.add("single-node" if len(processes[0]) == 1 else "parallel")
                elif processes:
                    tags.add("serial" if all(len(node) == 1 for node in processes) else "mixed")

    clean_aliases = {"postclean": "endclean", "dummyclean": "dummy", "dummywacclean": "dummywac"}
    for name in references:
        clean_type = str(cleans.get(name, {}).get("cleanType") or "").lower()
        if clean_type:
            tags.add(clean_aliases.get(clean_type, clean_type))
    if has_route and not references:
        tags.add("noclean")
    return sorted(tags)


def read_workspace_test_filter_tags(device_id, path=WORKSPACE_STORE_PATH):
    """读取设备已保存测试并返回 ID 到标签列表的映射；不存在的设备沿用仓库错误。"""
    device = get_workspace_device_overview(device_id, path)
    return {
        str(summary["id"]): classify_test_filter_tags(
            get_workspace_test(device_id, str(summary["id"]), path),
            device.get("routes") or [], device.get("device") or {}, device.get("cleans") or [],
        )
        for summary in device.get("tests") or []
    }
