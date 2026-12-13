"""校验路线、绑定配方并生成晶圆工序。"""
from __future__ import annotations
from src.compiler.cleaning import _wac_from_afterout


from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.model import (
    Stage,
)


def _linearize_steps(route_name, route_steps):
    if not route_steps:
        raise ValueError(f"route {route_name}: RouteSteps is empty")
    by_id, following = {}, {}
    for step in route_steps:
        if "StepID" not in step:
            raise ValueError(f"route {route_name}: step missing StepID")
        sid = int(step["StepID"])
        if sid in by_id:
            raise ValueError(f"route {route_name}: duplicate StepID={sid}")
        by_id[sid] = step
    for sid, step in by_id.items():
        post = step.get("PostStepID") or []
        if len(post) > 1:
            raise NotImplementedError(f"route {route_name} step {step['StepID']}: branching PostStepID not supported")
        if post:
            following[sid] = int(post[0])
    successors = set(following.values())
    roots = [sid for sid in by_id if sid not in successors]
    if len(roots) != 1:
        raise ValueError(f"route {route_name}: expected exactly 1 root step, got {roots}")
    ordered = {}
    sid = roots[0]
    while sid is not None:
        if sid in ordered:
            raise ValueError(f"route {route_name}: cycle at StepID={sid}")
        if sid not in by_id:
            raise ValueError(f"route {route_name}: dangling PostStepID={sid}")
        ordered[sid] = by_id[sid]
        sid = following.get(sid)
    if len(ordered) != len(by_id):
        raise ValueError(f"route {route_name}: {len(by_id)} steps but only {len(ordered)} on linear chain")
    return list(ordered.values())


def _visit_names(step: Mapping[str, Any]) -> List[str]:
    visits = step.get("Visits") or []
    out: List[str] = []
    for v in visits:
        name = v.get("StationName") if isinstance(v, Mapping) else None
        if not name:
            raise ValueError(f"step {step.get('StepID')}: visit missing StationName")
        out.append(str(name))
    if not out:
        raise ValueError(f"step {step.get('StepID')}: empty Visits")
    return out


def _limit_value(raw: Any, default: float = -1.0) -> float:
    """读取允许小数的时间上限；负数表示禁用。"""
    if isinstance(raw, (int, float)):
        return float(raw)
    return default


def _slot_ids(visit: Mapping[str, Any]) -> Tuple[int, ...]:
    """读取 Visit 显式允许的 1-based 槽位集合。"""
    raw = visit.get("SlotID", visit.get("SlotIDs", ()))
    if isinstance(raw, (int, float, str)):
        raw = [raw]
    result: List[int] = []
    for item in raw or []:
        slot_id = int(item)
        if slot_id < 1:
            raise ValueError(f"Visit SlotID 必须从 1 开始，当前={slot_id}")
        if slot_id not in result:
            result.append(slot_id)
    return tuple(result)


def _move_time_offsets(visits: Sequence[Mapping[str, Any]]) -> Dict[int, float]:
    """合并并校验同一 RouteStep 的 MoveTimeOffset。"""
    result: Dict[int, float] = {}
    for visit in visits:
        raw = visit.get("MoveTimeOffset") or {}
        if not isinstance(raw, Mapping):
            continue
        for key, value in raw.items():
            move_type = int(key)
            if move_type < 0 or move_type > 11:
                raise ValueError(f"MoveTimeOffset 使用未知 MoveType={move_type}")
            result[move_type] = result.get(move_type, 0.0) + float(value)
    return result


def _route_stages(name, steps, tm_scopes, stations_cfg):
    chain = _linearize_steps(name, steps)
    visits = [_visit_names(step) for step in chain]
    transport = []
    for step, names in zip(chain, visits):
        robots = [station in tm_scopes for station in names]
        if any(robots) and not all(robots):
            raise ValueError(f"route {name} step {step['StepID']}: mixed robot/chamber visits {names}")
        transport.append(all(robots))
    if len(chain) < 3 or len(chain) % 2 == 0:
        raise ValueError(f"route {name}: step count {len(chain)} invalid (must be odd, >=3)")
    if transport[0] or transport[-1]:
        raise ValueError(f"route {name}: first/last step must be station, not robot")
    for i, is_robot in enumerate(transport):
        if is_robot != bool(i % 2):
            expected = "transport" if i % 2 else "station"
            raise ValueError(f"route {name} step idx {i} (StepID={chain[i]['StepID']}): expected {expected}")

    robots = []
    for i in range(1, len(chain), 2):
        names = visits[i]
        if len(names) != 1:
            raise ValueError(f"route {name} step {chain[i]['StepID']}: transport step with multiple robot candidates {names}")
        robot = names[0]
        bad = [pm for pm in visits[i - 1] + visits[i + 1] if pm not in tm_scopes[robot]]
        if bad:
            raise ValueError(f"route {name} hop[{i // 2}] {robot}: chambers {bad} not in {robot} scope")
        robots.append(robot)

    cleaning = {}
    for step in steps:
        recipe = step.get("cleaning_recipe")
        if recipe:
            for visit in step["Visits"]:
                cleaning.setdefault(str(visit["StationName"]), (str(recipe), str(step.get("cleaning_task") or "")))

    stages = []
    for j, step in enumerate(chain[::2]):
        names = visits[2 * j]
        if j == 0:
            kind = "source"
        elif j == len(robots):
            kind = "sink"
        elif step.get("NeedProcess"):
            kind = "process"
        else:
            kinds = {str((stations_cfg.get(pm) or {}).get("Type") or "").lower() for pm in names}
            kinds.discard("")
            kind = next((kind for kind in kinds if kind in {"loadlock", "buffer"}), "buffer")
        recipe, task = next((cleaning[pm] for pm in names if pm in cleaning), ("", ""))
        stage = Stage(
            j=j, step_id=int(step["StepID"]), chamber="", stage_type=kind, cands=names,
            proc=0.0, residency=-1, in_robot=robots[j - 1] if j else "",
            out_robot=robots[j] if j < len(robots) else "",
            clean_time=float(int(step.get("cleaning_duration") or 0)),
            clean_trigger=int(step.get("cleaning_trigger_wafers") or 0),
            clean_recipe=recipe, clean_task=task, dummy_owner=str(step.get("_ProductPJob") or ""),
            dummy_visit_order=int(step.get("_DummyVisitOrder") or 0),
            move_time_offsets=_move_time_offsets(step["Visits"]),
        )
        for pm, visit in zip(names, step["Visits"]):
            stage.residency_by_chamber[pm] = _limit_value(visit.get("ResidencyConstraint")) if kind == "process" else -1
            stage.qtime_by_chamber[pm] = _limit_value(visit.get("QTimeLimit"))
            stage.process_recipe_by_chamber[pm] = str(visit.get("ProcessRecipe") or "")
            stage.slot_options_by_chamber[pm] = _slot_ids(visit)
            if visit.get("_ProcessTime") is not None:
                stage.process_time_by_chamber[pm] = float(visit["_ProcessTime"])
        stages.append(stage)
    return stages, robots, [int(step["StepID"]) for step in chain[1::2]]


def recipe_index(recipes):
    return {(str(row["Name"]), str(row.get("ModuleName") or "")): float(row["Time"])
            for row in recipes or () if isinstance(row, Mapping) and row.get("Name") and row.get("Time") is not None}


def resolve_route_step_times(
    route_steps: Optional[Sequence[Dict[str, Any]]],
    recipe_idx: Mapping[Tuple[str, str], float],
) -> None:
    """就地把 ProcessRecipes 的加工/清洗(Wac)时长注入各 RouteStep（缺啥补啥）。"""
    for step in (route_steps or []):
        if not isinstance(step, dict) or not step.get("NeedProcess"):
            continue
        for v in (step.get("Visits") or []):
            station = str(v.get("StationName") or "")
            # 加工时长
            recipe = str(v.get("ProcessRecipe") or "")
            t = recipe_idx.get((recipe, station))
            if t is not None:
                offset = float((v.get("MoveTimeOffset") or {}).get("9", 0.0))
                offset += float((v.get("MoveTimeOffset") or {}).get(9, 0.0))
                v["_ProcessTime"] = float(t) + offset
            # 清洗（Wac）：按 CleanCondition 条件树（CounterCondition）解析
            if "cleaning_trigger_wafers" not in step and "cleaning_duration" not in step:
                clean = _wac_from_afterout(v.get("AfterOutPM"))
                if clean is not None:
                    recipe_name, trigger, task_name = clean
                    dur = recipe_idx.get((recipe_name, station))
                    if dur is not None:
                        step["cleaning_duration"] = int(round(dur))
                        step["cleaning_trigger_wafers"] = int(trigger)
                        step["cleaning_recipe"] = recipe_name
                        step["cleaning_task"] = task_name
