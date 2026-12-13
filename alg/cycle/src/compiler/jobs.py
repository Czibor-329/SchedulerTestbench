"""ControlJob 优先级、PJob 路线绑定与发片顺序。"""
from __future__ import annotations
from copy import deepcopy

import json
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Dict, List, Mapping




class CJobType(IntEnum):
    NormalLot = 0
    ManualJob = 1
    HighestLot = 2
    HigherLot = 3
    TransferJob = 4
    DummySeason = 5


class TaskMode(IntEnum):
    """ControlJob 发片模式，与标准接口定义保持一致。"""

    Smart = 0
    Pipeline = 1
    Sequential = 2
    Concurrent = 3


# CJob 排序权：值越小越靠前；不支持的类型会在排序前被拒绝。
_JOBTYPE_RANK = {
    int(CJobType.HighestLot): 0,
    int(CJobType.HigherLot): 1,
    int(CJobType.TransferJob): 2,
    int(CJobType.NormalLot): 3,
}

_CJOB_TYPE_BY_NAME = {item.name.upper(): int(item) for item in CJobType}


@dataclass(slots=True)
class PJobAssignment:
    """单个 ProcessJob 的运行时绑定信息；route_name 为内部 Route 实例键。"""
    name: str
    priority: int            # PJob.Priority（数值小=高优）
    route_name: str
    route: Dict[str, Any]
    material_ids: List[int]
    material_slots: Dict[int, int] = field(default_factory=dict)
    cjob_id: str = ""
    cjob_job_type: int = int(CJobType.NormalLot)
    cjob_priority: int = 1
    task_mode: int = int(TaskMode.Smart)


def _materials_by_id(payload):
    return {
        int(material["ID"]): material
        for material in payload.get("Materials") or []
        if isinstance(material, Mapping) and material.get("ID") is not None
    }


def _job_routes(payload, materials):
    """一次确定每个 PJob 的权威 Route 及兼容内部键，不改写协议注册表。"""
    global_routes = {str(name): dict(route, Name=route.get("Name", str(name)))
               for name, route in (payload.get("Routes") or {}).items()
               if isinstance(route, Mapping) and route.get("RouteSteps")}
    material_routes = {}
    for material in materials.values():
        route = material.get("Route") or {}
        if route.get("Name") and route.get("RouteSteps"):
            material_routes.setdefault(str(route["Name"]), route)
    bound = {}
    for job in payload.get("ProcessJobs") or []:
        origin = job.get("OriginRoute") or {}
        name, job_name = str(origin.get("Name") or ""), str(job.get("JobName") or "")
        if not name:
            continue
        route = origin if origin.get("RouteSteps") else global_routes.get(name)
        if route is None:
            route = next((route for mid in job.get("MatList") or []
                          if (route := (materials.get(int(mid)) or {}).get("Route"))
                          and route.get("Name") == name and route.get("RouteSteps")), None)
        key = name
        if route is not None:
            key = "pjob:" + json.dumps([job_name, name], ensure_ascii=False, separators=(",", ":"))
            while key in global_routes:
                key = "pjob:" + key
            global_routes[key] = route
        else:
            route = material_routes.get(name)
        if route is not None:
            bound[job_name] = key, deepcopy(dict(route))
    return bound


def _pjob_index_by_name(payload: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    """建立 ProcessJob 唯一索引，拒绝空名称和静默覆盖。"""
    result: Dict[str, Dict[str, Any]] = {}
    for index, pjob in enumerate(payload.get("ProcessJobs") or []):
        name = str(pjob.get("JobName") or "")
        if not name:
            raise ValueError(f"ProcessJob[{index}] JobName 不能为空")
        if name in result:
            raise ValueError(f"重复 ProcessJob JobName: {name}")
        result[name] = pjob
    return result


def _control_job_type(job):
    """按名称或协议数字校验任务类型。"""
    raw = job.get("CJobType", job.get("JobType"))
    key = str(raw).strip().upper()
    if isinstance(raw, str) and not key.lstrip("-").isdigit():
        if key not in _CJOB_TYPE_BY_NAME:
            raise ValueError(f"未知 CJobType: {raw}")
        raw = _CJOB_TYPE_BY_NAME[key]
    value = int(CJobType.NormalLot if raw is None else raw)
    if value not in CJobType._value2member_map_:
        raise ValueError(f"未知 CJobType: {value}")
    if value in (CJobType.ManualJob, CJobType.DummySeason):
        raise ValueError(f"未定义的 ControlJob 类型: {CJobType(value).name} ({value})")
    return value


def _control_job_priority(control_job: Mapping[str, Any], job_type: int) -> int:
    """校验不同 CJobType 的 Priority 取值域。"""
    default = 0 if job_type == int(CJobType.NormalLot) else -1
    raw_value = control_job.get("Priority", default)
    priority = int(default if raw_value is None else raw_value)
    if job_type == int(CJobType.NormalLot) and priority < 0:
        raise ValueError("NormalLot 的 ControlJob.Priority 必须为非负整数")
    if job_type != int(CJobType.NormalLot) and priority != -1:
        name = CJobType(job_type).name
        raise ValueError(f"{name} 的 ControlJob.Priority 必须为 Priority=-1")
    return priority


def _control_job_task_mode(control_job: Mapping[str, Any]) -> int:
    """读取 TaskMode，并拒绝未知模式的静默降级。"""
    raw_value = control_job.get("TaskMode", int(TaskMode.Smart))
    task_mode = int(TaskMode.Smart) if raw_value is None else int(raw_value)
    if task_mode not in {int(item) for item in TaskMode}:
        raise ValueError(f"未知 TaskMode: {task_mode}")
    return task_mode


def _route_has_process_semantics(route: Mapping[str, Any]) -> bool:
    """判断 Route 是否包含加工步骤或加工配方。"""
    return any(step.get("NeedProcess") or any((v or {}).get("ProcessRecipe") for v in step.get("Visits") or [])
               for step in route.get("RouteSteps") or [])


def _resolve_pjob_load_port(route: Mapping[str, Any], route_name: str) -> str:
    """从 Route.RouteSteps[0].Visits[0].StationName（source 站）取 LP 名字。"""
    steps = route.get("RouteSteps") or []
    if not steps:
        raise ValueError(f"Route {route_name!r} 缺少必填 RouteSteps")
    visits = (steps[0].get("Visits") or [])
    if not visits:
        raise ValueError(f"Route {route_name!r} RouteSteps[0] has no Visits")
    name = visits[0].get("StationName")
    if not name:
        raise ValueError(f"Route {route_name!r} RouteSteps[0].Visits[0] missing StationName")
    return str(name)


def task_pjob_assignments(payload: Mapping[str, Any]) -> List[PJobAssignment]:
    """解析 ControlJobs → PJobs → Materials → RouteName，并按 CJob 优先级排序。

    CJob 排序规则（两层权威顺序的第一层）：
      1. JobType：ManualJob > HighestLot > HigherLot > NormalLot；
      2. NormalLot 内再按 CJob.Priority 升序（1=最高）；
      3. 最后按原 cjob_idx 稳定兜底。
    """
    cjobs_raw = payload.get("ControlJobs") or []
    pjob_by_name = _pjob_index_by_name(payload)
    materials = _materials_by_id(payload)
    job_routes = _job_routes(payload, materials)
    # global_pjob_idx 按 payload.ProcessJobs 出现顺序赋值
    global_idx_by_name = {name: i for i, name in enumerate(pjob_by_name)}
    material_slots = {mid: mat["SlotID"] for mid, mat in materials.items()
                      if isinstance(mat.get("SlotID"), int) and mat["SlotID"] >= 1}

    out = []
    if not cjobs_raw:
        raise ValueError("task payload has no usable ControlJobs")
    seen_task_ids: set[str] = set()
    referenced_pjobs: Dict[str, str] = {}
    source_port_to_cjob: Dict[str, str] = {}
    seen_material_ids: Dict[int, str] = {}
    for cidx, cj in enumerate(cjobs_raw):
        task_id = str(cj.get("TaskID") or "")
        if not task_id:
            raise ValueError("ControlJob TaskID 不能为空")
        if task_id in seen_task_ids:
            raise ValueError(f"重复 ControlJob TaskID: {task_id}")
        seen_task_ids.add(task_id)
        job_type = _control_job_type(cj)
        cjob_priority = _control_job_priority(cj, job_type)
        task_mode = _control_job_task_mode(cj)
        pjob_names = [str(n) for n in (cj.get("PJobNameList") or [])]
        if not pjob_names:
            raise ValueError(f"ControlJob[{cidx}] PJobNameList empty")
        if len(pjob_names) != len(set(pjob_names)):
            raise ValueError(f"ControlJob TaskID={task_id} 的 PJobNameList 包含重复 PJobName")
        pjobs = []
        cjob_ports: set[str] = set()
        product_ports: set[str] = set()
        for name in pjob_names:
            if name in referenced_pjobs:
                raise ValueError(f"ProcessJob JobName={name} 被多个 ControlJob 引用: {referenced_pjobs[name]}, {task_id}")
            referenced_pjobs[name] = task_id
            pj = pjob_by_name.get(name)
            if pj is None:
                raise ValueError(f"PJob {name!r} not found for ControlJob[{cidx}]")
            if "Priority" not in pj:
                raise ValueError(f"PJob {name!r} missing Priority")
            r_name = str((pj.get("OriginRoute") or {}).get("Name") or "")
            if not r_name:
                raise ValueError(f"PJob {name!r} missing OriginRoute.Name")
            if name not in job_routes:
                raise ValueError(f"PJob {name!r} references unknown Route {r_name!r}")
            r_name, route = job_routes[name]
            lp = _resolve_pjob_load_port(route, r_name)
            pj_mat_ids = [int(x) for x in (pj.get("MatList") or [])]
            for material_id in pj_mat_ids:
                if material_id in seen_material_ids:
                    raise ValueError(f"Material.ID={material_id} 同时属于 ProcessJob {seen_material_ids[material_id]} 和 {name}")
                seen_material_ids[material_id] = name
            cjob_ports.add(lp)
            # synthesize_dummy_routes 会把 DummyPort 清洁片挂到所属产品
            # ControlJob 下；它是内部清洁资源，不是该 CJob 的产品来源口。
            if not pj.get("_ProductPJob"):
                product_ports.add(lp)
            pjobs.append(PJobAssignment(
                cjob_id=task_id, cjob_job_type=job_type,
                cjob_priority=cjob_priority, task_mode=task_mode,
                name=name, priority=int(pj["Priority"]), route_name=r_name, route=route, material_ids=pj_mat_ids,
                material_slots={mid: int(material_slots[mid]) for mid in pj_mat_ids if mid in material_slots},
            ))
        source_ports = product_ports or cjob_ports
        if len(source_ports) != 1:
            raise ValueError(
                f"ControlJob TaskID={task_id} 下的 PJob 来源 LoadPort 不一致: "
                f"{sorted(source_ports)}"
            )
        source_port = next(iter(source_ports))
        if source_port in source_port_to_cjob:
            raise ValueError(
                f"不同 ControlJob 使用了相同 LoadPort: {source_port} "
                f"(TaskIDs: {source_port_to_cjob[source_port]}, {task_id})"
            )
        source_port_to_cjob[source_port] = task_id
        if job_type == int(CJobType.TransferJob):
            for assignment in pjobs:
                if _route_has_process_semantics(assignment.route):
                    raise ValueError(
                        f"TransferJob TaskID={task_id} 的 ProcessJob "
                        f"JobName={assignment.name} 包含加工步骤"
                    )
        # 保留协议中可选数量字段的数值校验，实际发片以 MatList 为准。
        if "MaterialCount" in cj:
            int(cj["MaterialCount"])
        pjobs.sort(key=lambda p: (p.priority, global_idx_by_name[p.name]))
        out.append((_JOBTYPE_RANK[job_type], cjob_priority, cidx, pjobs))
    return [pjob for _, _, _, group in sorted(out) for pjob in group]
