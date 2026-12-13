"""双腔产品跨 Job 对片：兼容性检查与物理成员归属，独立于压力批次策略。"""
from __future__ import annotations
from copy import deepcopy
from typing import Any, Dict, List, Mapping, Optional
from src.contracts import route_prefix
import json


def dispatch_task_signatures(payload: Mapping[str, Any]) -> dict[str, str]:
    """返回 PJob 名到稳定任务内容的映射，不修改输入及输出配方名称。"""
    recipes = {
        (str(recipe.get("ModuleName") or ""), str(recipe.get("Name") or "")): recipe
        for recipe in payload.get("ProcessRecipes") or []
    }

    def resolve(value: Any, station: str = "") -> Any:
        """递归解析 Visit/清洁引用，以配方实际参数代替任务专属名称。"""
        if isinstance(value, list):
            return [resolve(item, station) for item in value]
        if not isinstance(value, Mapping):
            return value
        station = str(value.get("StationName") or value.get("ModuleName") or station)
        result = {}
        conditions = value.get("CheckConditions")
        orders = value.get("ExecuteOrder")
        for key, item in value.items():
            if key == "CheckConditions" and isinstance(conditions, Mapping):
                # Alias 只是同一清洁块内的引用名。比较条件内容，保留未引用条件，
                # 不让平台为第二盒追加的显示后缀破坏整盒发片边界。
                result[key] = sorted(
                    (resolve(tasks, station) for tasks in conditions.values()),
                    key=lambda tasks: json.dumps(tasks, sort_keys=True, ensure_ascii=False),
                )
            elif key == "ExecuteOrder" and isinstance(conditions, Mapping) and isinstance(orders, list):
                result[key] = []
                for order in orders:
                    normalized_order = resolve(order, station)
                    if isinstance(order, Mapping) and "Alias" in order:
                        alias = order["Alias"]
                        normalized_order["Alias"] = (
                            {"condition": resolve(conditions[alias], station)}
                            if alias in conditions else {"unresolved_condition": alias}
                        )
                    result[key].append(normalized_order)
            elif key in {"ProcessRecipe", "CleanRecipe", "EmptyCleanRecipeAfterMaterial"} and item:
                recipe = recipes.get((station, str(item)))
                result[key] = (
                    {field: data for field, data in recipe.items() if field not in {"Name", "ModuleName"}}
                    if recipe is not None else {"unresolved_recipe": str(item)}
                )
            elif key in {"PrePJob", "PostPJob", "PreCJob", "PostCJob"} and isinstance(item, Mapping):
                result[key] = {str(pm): resolve(clean, str(pm)) for pm, clean in item.items()}
            else:
                result[key] = resolve(item, station)
        return result

    signatures = {}
    for pjob in payload.get("ProcessJobs") or []:
        route = pjob.get("OriginRoute") or pjob.get("Route") or {}
        steps = route.get("RouteSteps") or []
        if not steps:
            continue
        normalized = {key: value for key, value in route.items() if key != "Name"}
        normalized["RouteSteps"] = steps[1:-1]
        signatures[str(pjob.get("JobName") or "")] = json.dumps(
            resolve(normalized), sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        )
    return signatures


def _product_route_can_pair(route: Mapping[str, Any]) -> bool:
    """仅允许无 Job 边界清洁的 NoClean/WAC 路线参与跨 Job 配对。"""
    if not route.get('RouteSteps'):
        return False
    if any(route.get(key) for key in ('PrePJob', 'PostPJob', 'PreCJob', 'PostCJob')):
        return False
    for step in route['RouteSteps']:
        for visit in step.get('Visits') or []:
            if visit.get('BeforeInPM'):
                return False
            for condition in visit.get('AfterOutPM') or []:
                for tasks in (condition.get('CheckConditions') or {}).values():
                    if any(str(task.get('TaskName', '')).casefold() != 'wacclean'
                           or task.get('MaterialCount') or task.get('EmptyCleanRecipeAfterMaterial')
                           for task in tasks):
                        return False
    return True


def plan_job_pairs(payload: Mapping[str, Any]) -> dict[str, list[list[int]]]:
    """按相邻 Job 发片顺序配对；只有工艺、清洁和优先级一致的在盒产品可跨界。

    返回每个逻辑归属 Job 的物理成员列表，不改变物理 Job/材料对象。
    代表片属于前 Job；被合并成员的原始归属由 dual_view 单独保存。
    已发片或重算现场不重新配对，避免改变在机晶圆身份。
    """
    jobs = list(payload.get('ProcessJobs') or [])
    signatures = dispatch_task_signatures(payload)
    materials = {int(row['ID']): row for row in payload.get('Materials') or []}
    owners = {name: job for job in payload.get('ControlJobs') or []
              for name in job.get('PJobNameList') or []}
    result: dict[str, list[list[int]]] = {}
    previous = None
    for job in jobs:
        name = str(job.get('JobName') or '')
        ids = [int(value) for value in job.get('MatList') or []]
        control = owners.get(name, {})
        route = job.get('OriginRoute') or {}
        eligible = _product_route_can_pair(route) and not job.get('_ProductPJob')
        if previous is not None and ids and eligible:
            old_name, old_job, old_control = previous
            old_chunks = result[old_name]
            if old_chunks and len(old_chunks[-1]) == 1:
                left, right = old_chunks[-1][0], ids[0]
                in_ports = all(
                    str((payload.get('Stations') or {}).get(
                        str(materials[mid].get('CurrentModuleName') or ''), {}).get('Type', '')).casefold() == 'loadport'
                    and int(materials[mid].get('StepID') or 0) == 0
                    for mid in (left, right) if mid in materials
                ) and left in materials and right in materials
                same_priority = job.get('Priority') == old_job.get('Priority') and all(
                    control.get(key) == old_control.get(key)
                    for key in ('Priority', 'TaskMode', 'JobType', 'CJobType')
                )
                normal = int(control.get('CJobType', control.get('JobType', 0)) or 0) == 0
                if (in_ports and same_priority and normal and signatures.get(name)
                        and signatures[name] == signatures.get(old_name)):
                    old_chunks[-1].append(ids.pop(0))
        result[name] = [ids[index:index + 2] for index in range(0, len(ids), 2)]
        previous = (name, job, control) if eligible else None
    return result


_DUAL_PM_TYPE = "multiprocesschamber"
_LOAD_PORT_TYPE = "loadport"
_COOLER_TYPE = "cooler"


def detect_dual_chamber(stations: Optional[Mapping[str, Any]]) -> bool:
    """判断站点表是否包含需要按两片一组建模的双腔 PM。"""
    return any(
        str((st or {}).get("Type") or "").lower() == _DUAL_PM_TYPE
        for st in (stations or {}).values()
    )


def _merged_ll_groups(
    robots: Mapping[str, Any], stations: Mapping[str, Any]
) -> Dict[str, List[str]]:
    """从机器手臂 SlotsStationMap 提取 LL 配对：{'LALB': ['LA','LB'], ...}。"""
    groups: Dict[str, List[str]] = {}
    for rb in (robots or {}).values():
        arms = (rb or {}).get("ArmInfo") or {}
        if not isinstance(arms, Mapping):
            continue
        for arm in arms.values():
            for merged, slotmap in ((arm or {}).get("SlotsStationMap") or {}).items():
                merged = str(merged)
                if merged in stations or merged in groups:
                    continue
                members: List[str] = []
                for slot in sorted((slotmap or {}).keys(), key=str):
                    for kv in (slotmap or {}).get(slot) or []:
                        k = str((kv or {}).get("Key") or "")
                        if k and k not in members:
                            members.append(k)
                if len(members) >= 2 and all(m in stations for m in members):
                    groups[merged] = members
    return groups


def _trans_time(robot_cfg: Mapping[str, Any], src: str, dst: str, trans_type: int = 1) -> float:
    """读取机器手从 ``src`` 到 ``dst`` 的指定类型转位时间。"""
    for r in robot_cfg.get("PrepTransTime") or []:
        if (
            int(r.get("TransType", -1)) == trans_type
            and str(r.get("SrcStation")) == src
            and str(r.get("DestStation")) == dst
        ):
            return float(r.get("Time", 0.0))
    return 0.0


def _station_type(dual_view: Mapping[str, Any], station_name: str) -> str:
    """从保留的物理拓扑读取站点类型。"""
    station = (dual_view.get("physical_stations") or {}).get(station_name) or {}
    return str(station.get("Type") or "").lower()


def _is_atmosphere_robot(dual_view: Mapping[str, Any], robot_name: str) -> bool:
    """按物理可达范围判断机器手是否位于大气侧。"""
    robot = (dual_view.get("physical_robots") or {}).get(robot_name) or {}
    arms = robot.get("ArmInfo") or {}
    return any(
        _station_type(dual_view, str(station_name)) == _LOAD_PORT_TYPE
        for arm in (arms.values() if isinstance(arms, Mapping) else [])
        for station_name in ((arm or {}).get("AccessibleStations") or [])
    )


def single_slot_aligners(stations):
    return {str(name) for name, row in stations.items()
            if str((row or {}).get("Type") or "").casefold() == "aligner" and int(row.get("Capacity") or 0) == 1}


def apply_dual_view(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """就地把 payload 改写成成对视图；非双腔返回 None，否则返回 _DualView 元数据。"""
    stations: Dict[str, Any] = payload.get("Stations") or {}
    robots: Dict[str, Any] = payload.get("Robots") or {}
    if not detect_dual_chamber(stations):
        return None

    # 物理视图必须在任何合并和减容前保存。导出阶段只依赖这份快照，校验时也
    # 必须以它为准，不能拿 LALB 和“成对晶圆”组成的逻辑拓扑回放。
    physical_stations = deepcopy(stations)
    physical_robots = deepcopy(robots)
    physical_materials = deepcopy(payload.get("Materials") or [])
    job_pair_chunks = plan_job_pairs(payload)
    physical_pjobs = {
        str(material_id): str(job.get("JobName") or "")
        for job in payload.get("ProcessJobs") or []
        for material_id in job.get("MatList") or []
    }

    groups = _merged_ll_groups(robots, stations)
    member_to_merged: Dict[str, str] = {
        m: merged for merged, members in groups.items() for m in members
    }
    cooler_names = [
        n for n, st in stations.items()
        if str((st or {}).get("Type") or "").lower() == "cooler"
    ]
    robot_names = set(map(str, robots))

    serial_aligners = single_slot_aligners(physical_stations)

    def _bypass_serial_aligner(route):
        steps = (route or {}).get("RouteSteps") or []
        if not steps:
            return
        chain = route_prefix(steps)
        drop = set()
        aligner_name = None
        for index, step in enumerate(chain):
            candidate = next((v["StationName"] for v in step.get("Visits") or []
                              if v.get("StationName") in serial_aligners), None)
            if not candidate:
                continue
            aligner_name = candidate
            aligner_step_ids = [int(step.get("StepID", index))]
            drop.add(index)
            # 标准线性 Route 在站点后还有一行同一 ATMRobot。绕过站点时
            # 一并移除该重复机器人行，由前一机器人行直接连接 LoadLock。
            if index + 1 < len(chain):
                next_visits = chain[index + 1].get("Visits") or []
                if next_visits and all(
                    str(visit.get("StationName") or "") in robot_names
                    for visit in next_visits
                ):
                    aligner_step_ids.append(int(chain[index + 1].get("StepID", index + 1)))
                    drop.add(index + 1)
        if aligner_name is None:
            return None
        kept = [step for index, step in enumerate(chain) if index not in drop]
        for index, step in enumerate(kept):
            step["PostStepID"] = [int(kept[index + 1]["StepID"])] if index + 1 < len(kept) else []
        route["RouteSteps"] = kept
        route["_DualSerialAligner"] = aligner_name
        route["_DualSerialAlignerStepIDs"] = aligner_step_ids

    routes = [material.get("Route") for material in payload.get("Materials") or ()]
    routes.extend((payload.get("Routes") or {}).values())
    routes.extend(job.get("OriginRoute") for job in payload.get("ProcessJobs") or ())
    for route in routes:
        _bypass_serial_aligner(route)

    # ---- 1) Stations：合并 LL、PM 容量减半、Cooler 容量减半 ----
    for merged, members in groups.items():
        primary = stations[members[0]]
        stations[merged] = dict(deepcopy(primary), Name=merged)
    for m in member_to_merged:
        stations.pop(m, None)
    for n, st in stations.items():
        t = str((st or {}).get("Type") or "").lower()
        if t == _DUAL_PM_TYPE:
            st["Capacity"] = 1
            st["Slots"] = [1]
        elif t == "cooler":
            cap = max(1, int(st.get("Capacity", 1) or 1) // 2)
            st["Capacity"] = cap
            st["Slots"] = list(range(1, cap + 1))

    # ---- 2) Robots：时长合成 / scope 与 PrepTransTime 改名 / 容量减半 ----
    def logical(name):
        return member_to_merged.get(str(name), str(name))

    physical_view = {"physical_stations": physical_stations, "physical_robots": physical_robots}
    for robot_name, rb in robots.items():
        if not isinstance(rb, dict):
            continue
        is_atm = _is_atmosphere_robot(physical_view, robot_name)
        for field in ("PickTime", "PlaceTime"):
            tm: Dict[str, float] = {str(k): float(v) for k, v in (rb.get(field) or {}).items()}
            out: Dict[str, float] = {}
            for st_name, val in tm.items():
                if st_name in member_to_merged:
                    merged = member_to_merged[st_name]
                    if merged in out:
                        continue
                    if is_atm:
                        members = groups[merged]
                        inner = _trans_time(rb, members[0], members[1])
                        out[merged] = round(
                            float(tm.get(members[0], val)) + inner + float(tm.get(members[1], val)), 4
                        )
                    else:
                        out[merged] = val  # 真空手双槽同取同放
                elif is_atm and st_name in cooler_names:
                    inner = _trans_time(rb, st_name, st_name)
                    out[st_name] = round(val * 2 + inner, 4)
                else:
                    out[st_name] = val
            rb[field] = out
        # PrepTransTime 行改名 + 去重
        transfers = {}
        for row in rb.get("PrepTransTime") or ():
            source, target = logical(row.get("SrcStation")), logical(row.get("DestStation"))
            key = source, target, int(row.get("TransType", -1))
            if key not in transfers:
                transfers[key] = dict(row, SrcStation=source, DestStation=target)
        rb["PrepTransTime"] = list(transfers.values())
        # 每对物理槽对应一个逻辑手槽，去重后仍保留设备声明顺序。
        arms = rb.get("ArmInfo") or {}
        if isinstance(arms, Mapping):
            logical_slot_id = 1
            for arm in arms.values():
                if not isinstance(arm, dict):
                    continue
                arm["AccessibleStations"] = list(dict.fromkeys(map(logical, arm.get("AccessibleStations") or ())))
                slots = sorted(set(map(int, arm.get("SlotIDs") or ())))
                pairs = [slots[i:i + 2] for i in range(0, len(slots), 2)]
                new_ids = range(logical_slot_id, logical_slot_id + len(pairs))
                logical_slot_id += len(pairs)
                new_map = {}
                for hand, pair in zip(new_ids, pairs):
                    for group, bindings in (arm.get("SlotsStationMap") or {}).items():
                        if not isinstance(bindings, Mapping):
                            continue
                        entries = {}
                        for slot in pair:
                            for row in bindings.get(str(slot)) or bindings.get(slot) or ():
                                if isinstance(row, Mapping) and row.get("Key"):
                                    name, value = logical(row["Key"]), int(row.get("Value", 1) or 1)
                                    entries[name, value] = {"Key": name, "Value": value}
                        if entries:
                            new_map.setdefault(logical(group), {})[str(hand)] = list(entries.values())
                arm["SlotIDs"], arm["SlotsStationMap"] = list(new_ids), new_map
        # 容量：2 片 = 1 个调度单元
        rb["Capacity"] = max(1, int(rb.get("Capacity", 1) or 1) // 2)
        # 一只逻辑手槽对应一臂对片；两臂仍保留原生 Swap 能力。
        rb["_DisableSwap"] = bool(rb.get("_DisableSwap")) or rb["Capacity"] < 2

    # ---- 3) Routes：Visits 中 LL 成员名 → 合并名（同步去重） ----
    def _remap_route(route: Optional[Dict[str, Any]]) -> None:
        for step in (route or {}).get("RouteSteps") or []:
            visits = step.get("Visits") or []
            new_visits = []
            seen_st = set()
            for v in visits:
                physical_name = str(v.get("StationName"))
                name = member_to_merged.get(physical_name, physical_name)
                if name in seen_st:
                    continue
                seen_st.add(name)
                v2 = dict(v)
                v2["StationName"] = name
                station_type = str(
                    (physical_stations.get(physical_name) or {}).get("Type") or ""
                ).lower()
                if station_type in {_DUAL_PM_TYPE, _COOLER_TYPE}:
                    raw_slots = v.get("SlotID", v.get("SlotIDs", ()))
                    if isinstance(raw_slots, str):
                        raw_slots = raw_slots.replace(",", " ").split()
                    elif isinstance(raw_slots, (int, float)):
                        raw_slots = [raw_slots]
                    logical_slots = list(dict.fromkeys((max(int(slot), 1) + 1) // 2 for slot in raw_slots or ()))
                    slot_field = "SlotIDs" if "SlotIDs" in v and "SlotID" not in v else "SlotID"
                    v2[slot_field] = logical_slots
                new_visits.append(v2)
            step["Visits"] = new_visits

    for route in routes:
        _remap_route(route)

    # ---- 4) Materials 两两配对（按 PJob MatList 顺序；奇数留单片对） ----
    mats_by_id: Dict[int, Dict[str, Any]] = {
        int(m["ID"]): m for m in (payload.get("Materials") or []) if "ID" in m
    }
    pair_members: Dict[int, List[int]] = {}
    pair_aligners: Dict[str, str] = {}
    pair_aligner_steps: Dict[str, List[int]] = {}
    new_materials: List[Dict[str, Any]] = []
    paired_ids: set = set()
    for pj in payload.get("ProcessJobs") or []:
        name = str(pj.get("JobName") or "")
        new_list = []
        route = pj.get("OriginRoute") or {}
        if not route.get("_DualSerialAligner"):
            route_name = str(pj.get("RouteName") or pj.get("Route") or "")
            route = (payload.get("Routes") or {}).get(route_name) or {}
        for chunk in job_pair_chunks[name]:
            pid = chunk[0]
            pair_members[pid] = list(chunk)
            if aligner := route.get("_DualSerialAligner"):
                pair_aligners[str(pid)] = str(aligner)
                pair_aligner_steps[str(pid)] = list(map(int, route.get("_DualSerialAlignerStepIDs") or ()))
            new_list.append(pid)
            paired_ids.update(chunk)
            new_materials.append(mats_by_id[pid])
        pj["MatList"] = new_list
        if "MaterialCount" in pj:
            pj["MaterialCount"] = len(new_list)
    # 不属于任何 PJob 的 Materials（如 dummy 备片）原样保留
    for m in payload.get("Materials") or []:
        if int(m.get("ID", -1)) not in paired_ids and m not in new_materials:
            new_materials.append(m)
    payload["Materials"] = new_materials
    for cj in payload.get("ControlJobs") or []:
        if "MaterialCount" in cj:
            cj["MaterialCount"] = sum(
                len(pj.get("MatList") or [])
                for pj in (payload.get("ProcessJobs") or [])
                if str(pj.get("JobName")) in set(map(str, cj.get("PJobNameList") or []))
            )

    dual_view = {
        "pair_members": {str(k): v for k, v in pair_members.items()},
        "merged_ll": {k: list(v) for k, v in groups.items()},
        "cooler_names": list(cooler_names),
        "physical_stations": physical_stations,
        "physical_robots": physical_robots,
        "physical_materials": physical_materials,
        "physical_pjobs": physical_pjobs,
        "robot_slot_pairs": _robot_slot_pairs(physical_robots),
        "pair_aligners": pair_aligners,
        "pair_aligner_steps": pair_aligner_steps,
    }
    payload["_DualView"] = dual_view
    return dual_view


def _robot_slot_pairs(robots: Mapping[str, Any]) -> Dict[str, List[List[int]]]:
    """把每台机器手的物理槽按两槽一组映射为逻辑手槽。"""
    result = {}
    for name, config in robots.items():
        arms = (config or {}).get("ArmInfo") or {}
        slots = sorted({int(slot) for arm in (arms.values() if isinstance(arms, Mapping) else ())
                        if isinstance(arm, Mapping) and arm.get("IsEnable") is not False
                        for slot in arm.get("SlotIDs") or ()})
        if not slots:
            slots = list(range(1, max(int((config or {}).get("Capacity") or 1), 1) + 1))
        result[str(name)] = [slots[i:i + 2] for i in range(0, len(slots), 2)]
    return result
