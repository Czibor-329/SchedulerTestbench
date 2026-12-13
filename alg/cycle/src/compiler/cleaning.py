"""按产品 Route 的真实机器人和站点授权裁剪级联 Dummy 的分区旅程。

只删除不含目标 PM 的真空区往返，不新增 Visit 或机器人。裁剪后的每段
搬运仍须由拓扑 Pick/Place 授权支持；后区保留 UBR 进、DBR 出。该模块
只用于 Cycle 编译配置，标准 DummyReturnInfo 使用裁剪后的真实单趟路线。
"""
from __future__ import annotations
from src.contracts import route_prefix

from copy import deepcopy
from typing import Any, Dict, List, Mapping, Optional, Sequence


def cascade_dummy_visit_order(route, robots, specs):
    """按级联产品的 PM 访问顺序交错分配库存，保证复合路线与供片顺序一致。

    返回 (PM, 零基清洁次数)；单集群保留原分组次序，不改变其它策略的库存分配。
    只分配真实库存的访问次数，不增加物理片或改变 AccessiblePM。
    """
    steps = route.get("RouteSteps") or []
    used_robots = {str(visit.get("StationName")) for step in steps
                   for visit in step.get("Visits", []) if str(visit.get("StationName")) in robots}
    if len(used_robots) < 3:
        return [(pm, ordinal) for pm, spec in specs.items()
                for ordinal in range(int(spec["material_count"]))]
    chambers = list(dict.fromkeys(str(visit.get("StationName")) for step in steps
                                 if step.get("NeedProcess") for visit in step.get("Visits", [])
                                 if str(visit.get("StationName")) in specs))
    chambers.extend(pm for pm in specs if pm not in chambers)
    return [(pm, ordinal) for ordinal in range(max(int(spec["material_count"]) for spec in specs.values()))
            for pm in chambers if ordinal < int(specs[pm]["material_count"])]


def partition_dummy_chain(chain, stations, robots):
    """保留单趟目标所在真空区；拒绝缺少 Route 或拓扑授权的快捷连接。

    参数为已删除非目标 PM 的单趟链及标准设备拓扑；返回独立步骤列表，
    归库边界与目标清洁 recipe 保持原值，不修改输入设备或产品 Route。
    """
    chain = deepcopy(chain)
    robot_names = set(robots)

    def names(step):
        """读取原 Route 的授权访问集合。"""
        return [str(visit.get("StationName") or "") for visit in step.get("Visits", [])]

    def robot_name(step):
        """读取唯一机器人，不把站点名或多机器人候选当成已确定连接。"""
        values = names(step)
        return values[0] if len(values) == 1 and values[0] in robot_names else None

    target = next((step for step in chain if step.get("NeedProcess")), None)
    if target is None:
        raise ValueError("cascade-dummy-route-authority: 单趟 Dummy 缺少目标 PM")
    ordered_robots = list(dict.fromkeys(filter(None, map(robot_name, chain))))
    if len(ordered_robots) < 3:
        return chain
    atmosphere, front = ordered_robots[:2]
    # 非目标 PM 已删除。相同真空机器人之间只剩 LoadLock 和另一机器人
    # 时，该段是非目标区往返；直接连接到保留下来的原站点仍须拓扑授权。
    cursor = 0
    while cursor < len(chain):
        robot = robot_name(chain[cursor])
        if robot and robot != atmosphere:
            last = cursor
            for end in range(cursor + 1, len(chain)):
                if chain[end] is target or chain[end].get("NeedProcess"):
                    break
                if robot_name(chain[end]) == robot:
                    middle = chain[cursor + 1:end]
                    if middle and all(robot_name(step) not in {None, atmosphere}
                        or all(str(stations.get(name, {}).get("Type", "")).lower() == "loadlock"
                               for name in names(step)) for step in middle):
                        last = end
            if last > cursor:
                del chain[cursor + 1:last + 1]
        cursor += 1

    for index, step in enumerate(chain):
        if robot_name(step) or index == 0 or index + 1 == len(chain):
            continue
        incoming = robot_name(chain[index - 1])
        outgoing = robot_name(chain[index + 1])
        if incoming and outgoing and incoming != outgoing and atmosphere not in {incoming, outgoing}:
            bridge = "UBR" if incoming == front else "DBR"
            visits = [visit for visit in step.get("Visits", []) if str(visit.get("StationName")) == bridge]
            if not visits:
                raise ValueError(f"cascade-dummy-route-authority: 原 Route 未授权 {incoming}→{bridge}→{outgoing}")
            step["Visits"] = visits

    for index, step in enumerate(chain):
        robot = robot_name(step)
        if not robot:
            continue
        if index == 0 or index + 1 == len(chain):
            raise ValueError("cascade-dummy-route-authority: 搬运缺少源站或目标站")
        topology = robots[robot]
        pick = topology.get("PickTime") or {}
        place = topology.get("PlaceTime") or {}
        sources, destinations = names(chain[index - 1]), names(chain[index + 1])
        if any(source not in pick for source in sources) or any(destination not in place for destination in destinations):
            raise ValueError(f"cascade-dummy-route-authority: {robot} 未授权 {sources}→{destinations}")
    return chain


DEFAULT_DUMMY_SLOT_ID = 1

# --------------------------------------------------------------------------- #
# 清洁条件解析（接口 CleanCondition 条件树）
# --------------------------------------------------------------------------- #
def _flatten_clean_conditions(
    conditions: Optional[Sequence[Mapping[str, Any]]],
) -> List[Dict[str, Any]]:
    """IList<CleanCondition> 拍平为任务列表。threshold 取同 alias 的 ThresholdValueList[0]。"""
    out: List[Dict[str, Any]] = []
    for cond in conditions or []:
        if not isinstance(cond, Mapping):
            continue
        order_by_alias = {
            str(oc.get("Alias") or ""): oc
            for oc in (cond.get("ExecuteOrder") or []) if isinstance(oc, Mapping)
        }
        for alias, tasks in (cond.get("CheckConditions") or {}).items():
            oc = order_by_alias.get(str(alias), {})
            thr_list = oc.get("ThresholdValueList") or []
            threshold = float(thr_list[0]) if thr_list else None
            for t in tasks or []:
                if not isinstance(t, Mapping):
                    continue
                out.append({
                    "task": str(t.get("TaskName") or ""),
                    "recipe": str(t.get("CleanRecipe") or ""),
                    "material_count": int(t.get("MaterialCount") or 0),
                    "empty_recipe": str(t.get("EmptyCleanRecipeAfterMaterial") or ""),
                    "state_variable": str(oc.get("StateVariableName") or ""),
                    "threshold": threshold,
                })
    return out


def _wac_from_afterout(conditions):
    return next(((s["recipe"], int(s["threshold"]), s["task"]) for s in _flatten_clean_conditions(conditions)
                 if s["recipe"] and s["state_variable"] not in ("", "IdleTime")
                 and s["threshold"] is not None and s["threshold"] >= 1), None)


def _pjob_clean_table(
    raw: Optional[Mapping[str, Any]], *, with_material: bool,
) -> Dict[str, Dict[str, Any]]:
    """Route.PrePJob / PostPJob（{PM: [CleanCondition]}）→ {PM: 首个匹配任务}。

    with_material=False 取不带片任务（PreClean/PostClean），True 取带片任务（DummyClean）。
    """
    out: Dict[str, Dict[str, Any]] = {}
    for pm, conditions in (raw or {}).items():
        for spec in _flatten_clean_conditions(conditions):
            if not spec["recipe"]:
                continue
            if with_material != (spec["material_count"] > 0):
                continue
            out[str(pm)] = spec
            break
    return out


def route_clean_table(route, kind, recipes):
    """读取已解析的逐腔清洁表，或由该作业的原始条件和配方生成。"""
    if kind + "_by_pm" in route:
        return route[kind + "_by_pm"]
    dummy = kind == "dummy_clean"
    specs = _pjob_clean_table(route.get("PostPJob" if kind == "post_clean" else "PrePJob"), with_material=dummy)
    table = {}
    for pm, spec in specs.items():
        duration = recipes.get((spec["recipe"], pm))
        if duration is None and not dummy:
            continue
        entry = table[pm] = {"recipe": spec["recipe"], "task": spec["task"]}
        if duration is not None:
            entry["duration"] = round(duration)
        if dummy and spec["empty_recipe"]:
            empty = recipes.get((spec["empty_recipe"], pm))
            if empty is not None:
                entry.update(empty_duration=round(empty), empty_recipe=spec["empty_recipe"])
    return table


# --------------------------------------------------------------------------- #
# DummyClean 合成：dummy 晶圆的 Route / PJob / CJob
# --------------------------------------------------------------------------- #


def _build_dummy_route(
    name: str,
    product_route: Mapping[str, Any],
    *,
    dummyport: str,
    pm: str,
    recipe: str,
    robots: frozenset,
    product_pjob: str, visit_order: int, slot_id: int,
    partition_topology: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """复用产品 route 合成 dummy 清洁 route。

    dummy 路径只需 DummyPort → LoadLock → PM → LoadLock → DummyPort：
    头/尾步骤收敛到 DummyPort 单候选；目标 PM 步骤收敛到该 PM 单候选并把工艺
    recipe 换成清洁 recipe；其余加工腔（heater / Cooler 等非目标 PM）连同其出腔
    机器手搬运一并删除，链路重连（进腔机器手直接搬到下一站）。
    清空 Pre/Post 清洁挂载点：dummy 自身不再触发清洁。
    """
    route = deepcopy(product_route)
    route.update(Name=str(name), PrePJob={}, PostPJob={}, PostCJob={}, is_dummy=True)

    steps: List[Dict[str, Any]] = route.get("RouteSteps") or []
    if not steps:
        raise ValueError(f"产品 route {product_route.get('Name')!r} 无 RouteSteps")
    chain = route_prefix(steps)
    for endpoint in (chain[0], chain[-1]):
        endpoint["Visits"] = [dict(StationName=dummyport, SlotID=[slot_id], ProcessRecipe="", MoveTimeOffset={},
                                   AfterOutPM=[], BeforeInPM=[], QTimeLimit=-1, ResidencyConstraint=-1)]

    pinned = False
    drop = set()
    for index, step in enumerate(chain[1:-1], start=1):
        match = next((v for v in step.get("Visits") or () if str(v.get("StationName")) == pm), None)
        if not pinned and match is not None:
            match["ProcessRecipe"] = str(recipe)
            step.update(Visits=[match], NeedProcess=True, _ProductPJob=str(product_pjob))
            pinned = True
        elif step.get("NeedProcess"):
            drop.add(index)
            if any(str(v.get("StationName")) in robots for v in chain[index + 1].get("Visits") or ()):
                drop.add(index + 1)
    if not pinned:
        raise ValueError(f"产品 route {product_route.get('Name')!r} 无访问 {pm} 的步骤")

    kept_chain = [st for i, st in enumerate(chain) if i not in drop]
    if partition_topology is not None:
        kept_chain = partition_dummy_chain(kept_chain, partition_topology["Stations"], partition_topology["Robots"])
    for i, st in enumerate(kept_chain):
        if st.get("NeedProcess"):
            st["_DummyVisitOrder"] = visit_order
        for visit in st.get("Visits") or []:
            if str(visit.get("StationName") or "") == dummyport:
                visit["SlotID"] = [slot_id]
        st["PostStepID"] = [int(kept_chain[i + 1]["StepID"])] if i + 1 < len(kept_chain) else []
    route["RouteSteps"] = kept_chain
    return route


def synthesize_dummy_routes(payload: Dict[str, Any], *, partition_cascade: bool = False) -> Dict[str, Any]:
    """就地合成 dummy route/PJob/CJob，返回 DummyReturnInfo（无 PreDummyClean 时为 {}）。

    须在 normalize 之前调用（合成的 route/PJob 参与 Routes 收集、工时注入与节拍计算）。
    """
    stations = payload.get("Stations") or {}
    dummyport = next((str(n) for n, st in stations.items() if str((st or {}).get("Type")).lower() == "dummyport"), None)
    if not dummyport:
        return {}
    robots = frozenset(str(n) for n in (payload.get("Robots") or {}))

    # 1) 逐产品 PJob 解析 PreDummyClean：dummy 清洁绑定其声明 PJob 自身
    #    (1c2p：P1 的 dummy 先于 P1 晶圆，P2 的 dummy 在 P1 全部完工后、P2 晶圆前)。
    product_specs = [(job, _pjob_clean_table((job.get("OriginRoute") or {}).get("PrePJob"), with_material=True))
                     for job in payload.get("ProcessJobs") or [] if isinstance(job, Mapping)]
    if not any(specs for _, specs in product_specs):
        return {}

    # 2) 优先级链：按权威顺序 (原 Priority, 声明序) 排产品，第 k 个产品改写为
    #    2k+1，其 dummy PJob 取 2k —— 借助现有跨优先级串行门控实现
    #    d(P1) → P1 → d(P2) → P2 的发片顺序。
    product_specs.sort(key=lambda pair: int(pair[0].get("Priority", 1) or 1))
    for rank, (product, _) in enumerate(product_specs):
        product["Priority"] = 2 * rank + 1

    # 3) 可用 dummy 晶圆（按 ID 升序）。MaterialCount 是清洁访问次数，
    #    不是一次性消耗的库存数；同一物理片可在归库后承担下一次访问。
    dummy_mats = [m for m in payload.get("Materials") or ()
                  if dummyport in (str(m.get("SrcPortName") or ""), str(m.get("CurrentModuleName") or ""))]

    # 合成 route 必须显式注册到顶层 Routes：dummy 片复用时 Material 内联 Route
    # 会被后一次使用覆盖，normalize 从内联收集不到前面产品的 dummy route。
    routes_top = payload.setdefault("Routes", {})
    # dummy pjob 挂进其产品所在 CJob：pjob 排序按 CJob 内 (Priority, 声明序) ⇒ 2k/2k+1
    # 优先级链在同一 CJob 内才能给出 d(P1) → P1 → d(P2) → P2 的 wid（发片）序。
    # （旧实现放独立 Priority=-1 CJob，dummy 全部排在所有产品片之前。）
    cjob_by_pjob = {str(name): cj for cj in payload.get("ControlJobs") or [] if isinstance(cj, dict)
                    for name in cj.get("PJobNameList") or []}
    orphan_names: List[str] = []
    dummy_return_info: Dict[str, List[Dict[str, Any]]] = {}
    task_id = ""

    # 4) 逐产品、PM 和 ordinal 构造清洁趟次。同一物理片的访问串入复合
    #    Route，每两趟之间显式返回 DummyPort；输出仍逐趟保留 RouteRecipe。
    assignments_by_material = {}
    material_by_id = {}
    total_assigned = 0
    for product, specs in product_specs:
        if not specs:
            continue
        # 优先使用本产品尚未分配的可达片，库存不足时平衡复用趟数。
        # 分配不代表可立即出发，真实归库和清洁准入由 Machine 控制。
        assigned_trip_counts: Dict[int, int] = {}
        required_trip_count = sum(spec["material_count"] for spec in specs.values())
        if required_trip_count and not dummy_mats:
            raise ValueError(
                f"DummyPort 没有可复用 dummy 晶圆：{product.get('JobName')} "
                f"需要 {required_trip_count} 片"
            )

        route = product.get("OriginRoute") or {}
        visits = cascade_dummy_visit_order(route, robots if partition_cascade else (), specs)
        for visit_order, (pm, ordinal) in enumerate(visits, start=1):
            eligible_materials = [m for m in dummy_mats if not m.get("AccessiblePM") or pm in map(str, m["AccessiblePM"])]
            if not eligible_materials:
                raise ValueError(
                    f"DummyPort 可达库存不足：{product.get('JobName')} "
                    f"需要第 {ordinal + 1} 片进入 {pm}"
                )
            mat = min(eligible_materials, key=lambda candidate: (
                assigned_trip_counts.get(int(candidate["ID"]), 0),
                int(candidate["ID"]),
            ))
            mid = int(mat["ID"])
            assigned_trip_counts[mid] = assigned_trip_counts.get(mid, 0) + 1
            material_by_id[mid] = mat
            assignments_by_material.setdefault(mid, []).append((product, pm, specs[pm], visit_order, ordinal + 1))
        total_assigned += len(assigned_trip_counts)

    # 5) 同一物理 Dummy 的全部趟次合并到唯一 PJob。PJob 仍需挂入一个 CJob；
    #    选择其最早服务的产品 PJob，既可满足输入归属规则，又保持最早一段
    #    PreDummyClean 的优先级门控。后续趟次位于同一物理 wafer 的复合路线中。
    for material_index, (mid, assignments) in enumerate(assignments_by_material.items()):
        product, first_pm, *_ = assignments[0]
        product_route = product.get("OriginRoute") or {}
        product_name = str(product.get("JobName") or "")
        task_id = str(product.get("TaskID") or task_id)
        mat = material_by_id[mid]
        job_name = f"dummy_{first_pm}_reuse_{material_index + 1}"
        route_name = f"{product_route.get('Name') or 'route'}_{job_name}"
        chain = []
        entries = dummy_return_info[str(mid)] = []
        for trip_index, (owner, pm, spec, order, count) in enumerate(assignments):
            origin = owner.get("OriginRoute") or {}
            owner_name = str(owner.get("JobName") or "")
            trip = _build_dummy_route(
                f"{origin.get('Name') or 'route'}_dummy_{pm}_{trip_index + 1}", origin,
                dummyport=dummyport, pm=pm, recipe=str(spec["recipe"]), robots=robots,
                product_pjob=owner_name, visit_order=order, slot_id=int(mat.get("SlotID") or DEFAULT_DUMMY_SLOT_ID),
                partition_topology=payload if partition_cascade else None,
            )
            if trip_index == 0:
                route = deepcopy({key: value for key, value in trip.items() if key != "RouteSteps"})
                route.update(Name=route_name, RouteSteps=chain)
            # 后续趟的起点与上一趟终点共用一个库存步骤。同步生成平台所需的原始编号。
            step_ids = {}
            for index, step in enumerate(trip["RouteSteps"]):
                if index or trip_index == 0:
                    number = len(chain)
                    step_ids[str(number)] = int(step["StepID"])
                    chain.append(dict(deepcopy(step), StepID=number, PostStepID=[number + 1]))
                step.pop("_ProductPJob", None)
                step.pop("_DummyVisitOrder", None)
            trip.pop("is_dummy", None)
            entries.append({"TaskID": str(owner.get("TaskID") or task_id), "PJobName": owner_name,
                            "RouteRecipe": trip, "CleanTaskName": str(spec.get("task") or "PreDummyClean"),
                            "AlgorithmCount": count, "_StepIDMap": step_ids})
        chain[-1]["PostStepID"] = []
        payload.setdefault("ProcessJobs", []).append({
            "JobName": job_name,
            "TaskID": task_id,
            "Priority": product["Priority"] - 1,
            "State": 0,
            "OriginRoute": route,
            "MatList": [mid],
            # 内部标记：该物理 Dummy 的首段所属产品 PJob；用于首段准入门控。
            "_ProductPJob": product_name,
        })
        cj = cjob_by_pjob.get(product_name)
        if cj is not None:
            cj.setdefault("PJobNameList", []).append(job_name)
            cj["MaterialCount"] = int(cj.get("MaterialCount") or 0) + 1
        else:
            orphan_names.append(job_name)
        routes_top[route_name] = route
        mat["PJobName"] = job_name
        mat["Route"] = deepcopy(route)
        mat["NeedSchedule"] = True
        mat.setdefault("_UsePJobNames", []).append(job_name)

    if orphan_names:  # 产品不在任何 CJob（异常形态）：兜底放独立 CJob，保证仍可解析
        payload.setdefault("ControlJobs", []).append({
            "TaskID": task_id,
            "JobType": 0,
            "Priority": -1,
            "PJobNameList": orphan_names,
            "MaterialCount": total_assigned,
        })
    return dummy_return_info
