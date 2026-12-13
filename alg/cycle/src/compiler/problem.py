"""由设备拓扑和任务快照构造调度 Problem。"""
from __future__ import annotations

import math
from collections import Counter
from copy import deepcopy
from typing import Any, Dict, Mapping, Tuple

from src.compiler.cleaning import synthesize_dummy_routes
from src.compiler.jobs import task_pjob_assignments
from src.compiler.routes import recipe_index, resolve_route_step_times, _route_stages
from src.compiler.cleaning import route_clean_table
from src.contracts import (
    ScheduleTaskInput,
    ToolTopologyInput,
    explicit_robot_slots,
    pressure_aliases,
    pressure_transitions,
    validate_schedule_task,
    validate_tool_topology,
)
from src.model import (
    Chamber,
    CleanSpec,
    Durations,
    Problem,
    Robot,
    RuntimeAvailability,
    Wafer,
)
from src.twins.pairing import apply_dual_view, dispatch_task_signatures

MINIMUM_SWAP_ROBOT_CAPACITY = 2
LOADLOCK_ATMOSPHERE = "ATM"
LOADLOCK_VACUUM = "VAC"


def _build_robots(robots_raw: Mapping[str, Any]) -> Dict[str, Robot]:
    """解析机器人可达范围、有效手槽容量和原子换片能力。

    ``Capacity`` 是可持片上限。显式 ``Slot`` 收窄可用手槽后，占用也按
    剩余槽数计算。``CanMultiTrans`` 只表示接口是否声明 MultiPick、
    MultiPlace 或 Swap，不能把 ``Capacity=1`` 的单槽 ATR 扩成两只手。
    """
    out: Dict[str, Robot] = {}
    for name, rb in (robots_raw or {}).items():
        cfg = rb or {}
        slot_station_options: Dict[int, set[str]] = {}
        enabled_arms = [arm for arm in (cfg.get("ArmInfo") or {}).values()
                        if isinstance(arm, Mapping) and arm.get("IsEnable") is not False]
        for arm in enabled_arms:
            raw_map = arm.get("SlotsStationMap") or {}
            for group_slots in raw_map.values():
                if not isinstance(group_slots, Mapping):
                    continue
                for raw_slot_id, entries in group_slots.items():
                    slot_id = int(raw_slot_id)
                    stations = slot_station_options.setdefault(slot_id, set())
                    stations.update(str(entry["Key"]) for entry in entries or []
                                    if isinstance(entry, Mapping) and entry.get("Key"))
        transfer_time: Dict[Tuple[str, str, int], float] = {}
        for item in cfg.get("PrepTransTime") or []:
            if "TransType" not in item:
                raise ValueError(f"Robot {name} 的 PrepTransTime 缺少 TransType: {item}")
            trans_type = int(item["TransType"])
            if trans_type not in {0, 1}:
                raise ValueError(f"Robot {name} 的 TransType 只能是 0/1: {item}")
            key = (str(item.get("SrcStation") or ""), str(item.get("DestStation") or ""), trans_type)
            duration = float(item.get("Time", 0.0))
            if key in transfer_time and duration != transfer_time[key]:
                raise ValueError(f"Robot {name} 的 PrepTransTime 存在冲突四元组: {key}")
            if not math.isfinite(duration) or duration < 0.0:
                raise ValueError(f"Robot {name} 的 PrepTransTime 非法: {item}")
            transfer_time[key] = duration
        explicit_slots = explicit_robot_slots(cfg)
        configured_capacity = max(int(cfg.get("Capacity", 1) or 1), 1)
        effective_capacity = len(explicit_slots) if explicit_slots is not None else configured_capacity
        out[str(name)] = Robot(
            name=str(name),
            scope=list(dict.fromkeys(str(station) for arm in enabled_arms
                                     for station in arm.get("AccessibleStations") or [])),
            capacity=effective_capacity,
            can_swap=(
                effective_capacity >= MINIMUM_SWAP_ROBOT_CAPACITY
                and cfg.get("_DisableSwap") is not True
            ),
            disable_swap=cfg.get("_DisableSwap") is True,
            pick_time={str(k): float(v) for k, v in dict(cfg.get("PickTime") or {}).items()},
            place_time={str(k): float(v) for k, v in dict(cfg.get("PlaceTime") or {}).items()},
            prep_trans_time=list(cfg.get("PrepTransTime") or []),
            transfer_time=transfer_time,
            slot_station_options=slot_station_options,
            strict_timing=True,
        )
    return out


def _build_chambers(stations_raw: Mapping[str, Any]) -> Dict[str, Chamber]:
    """从 task_payload["Stations"] 提取站点静态配置 + 门动作时长，折进 Chamber 类。

    含 loadport（作为门动作时长载体）。LoadLock 保留物理容量；双槽异型共存时，
    timing 通过跨槽 ``ll_seq`` 统一约束单一压力态。
    """
    out: Dict[str, Chamber] = {}
    for name, entry in (stations_raw or {}).items():
        if not isinstance(entry, Mapping):
            continue
        cls_raw = entry.get("Type")
        if cls_raw is None:
            raise ValueError(f"Station {name!r} missing required 'Type'")
        cls = str(cls_raw)

        def _td(field_name: str) -> Dict[str, float]:
            return {str(k): float(v) for k, v in dict(entry.get(field_name) or {}).items()}

        durations = {key: float(entry[key]) for key in ("PumpTime", "VentTime") if entry.get(key) is not None}
        transitions = list(pressure_transitions(entry)) if cls.lower() == "loadlock" else []
        for row, source, _ in transitions:
            key = "PumpTime" if source == LOADLOCK_ATMOSPHERE else "VentTime"
            if key not in durations and row.get("Time") is not None:
                durations[key] = float(row["Time"])
        chamber = Chamber(str(name), cls, int(entry.get("Capacity") or 1),
                          pump_time=durations.get("PumpTime"), vent_time=durations.get("VentTime"),
                          pick_prepare_time=_td("PickPrepareTime"), place_prepare_time=_td("PlacePrepareTime"),
                          pick_complete_time=_td("PickCompleteTime"), place_complete_time=_td("PlaceCompleteTime"),
                          environment_by_robot=pressure_aliases(transitions))
        out[str(name)] = chamber
    return out


def _initial_process_visits(stations_raw: Mapping[str, Any]) -> Dict[str, int]:
    """读取各 PM 重算快照中的 ProcessCount 当前值。"""
    result: Dict[str, int] = {}
    for station_name, station in (stations_raw or {}).items():
        if not isinstance(station, Mapping):
            continue
        station_type = str(station.get("Type") or "").casefold()
        if "processchamber" not in station_type:
            continue
        process_variable = (
            (station.get("StateVariables") or {}).get("ProcessCount") or {}
        )
        raw_value = (process_variable.get("Value") or {}).get("Value", 0)
        result[str(station_name)] = max(0, int(float(raw_value or 0)))
    return result


def _job_clean_specs(table, owner, *, empty=False):
    """同一 PJob 中按时长、配方和清洁任务合并 PM，空腔段只收录声明了时长的 PM。"""
    grouped = {}
    for pm, spec in (table or {}).items():
        if empty and not spec.get("empty_duration"):
            continue
        duration = spec.get("empty_duration" if empty else "duration")
        recipe = spec.get("empty_recipe" if empty else "recipe")
        key = (float(duration or 0), str(recipe or ""), "" if empty else str(spec.get("task") or ""))
        grouped.setdefault(key, []).append(str(pm))
    return [CleanSpec(visits, duration, recipe, task, owner) for (duration, recipe, task), visits in grouped.items()]


def _populate_jobs(problem, assignments, stations, recipes):
    """一次绑定 PJob 的工艺、清洁归属与晶圆分配；同一路线只线性化一次。"""
    dur = Durations(problem)
    scopes = {name: frozenset(robot.scope) for name, robot in problem.robots.items()}
    chamber_counts = Counter()
    slot_counts = Counter()
    for pj in assignments:
        entry = pj.route
        resolve_route_step_times(entry["RouteSteps"], recipes)
        prototype, transports, transport_steps = _route_stages(pj.route_name, entry["RouteSteps"], scopes, stations)
        for kind in ("pre_clean", "post_clean", "dummy_clean"):
            table = route_clean_table(entry, kind, recipes)
            getattr(problem, kind).extend(_job_clean_specs(table, pj.name))
            if kind == "dummy_clean":
                problem.dummy_wac.extend(_job_clean_specs(table, pj.name, empty=True))
        dummy = pj.name.startswith("dummy_") or "_dummy_" in pj.route_name
        for rank, mat in enumerate(pj.material_ids):
            home_slots = {}
            stages = deepcopy(prototype)
            for stage in stages:
                kind = stage.stage_type
                index = rank
                if kind == "process" or (dummy and kind == "loadlock"):
                    pool = (kind, stage.j, tuple(stage.cands))
                    index = chamber_counts[pool]
                    chamber_counts[pool] += 1
                pm = stage.cands[index % len(stage.cands)]
                chamber = problem.chambers.get(pm)
                capacity = max(1, int(chamber.capacity)) if chamber else 1
                if kind == "loadlock":
                    side = chamber.environment_by_robot.get(stage.in_robot.strip().upper()) if chamber else None
                    is_entry = (side == LOADLOCK_ATMOSPHERE if side in {LOADLOCK_ATMOSPHERE, LOADLOCK_VACUUM}
                                else stage.in_robot in dur.atm_robots)
                    stage.ll_type = "entry" if is_entry else "exit"
                    stage.slot = int(not is_entry and capacity >= 2)
                    if chamber:
                        stage.proc = float((chamber.pump_time if is_entry else chamber.vent_time) or 0)
                elif kind == "source" and mat in pj.material_slots:
                    stage.slot = home_slots[pm] = pj.material_slots[mat] - 1
                elif kind == "sink" and pm in home_slots:
                    stage.slot = home_slots[pm]
                else:
                    slots = stage.slot_options_by_chamber[pm]
                    turn = slot_counts[pm]
                    stage.slot = slots[turn % len(slots)] - 1 if slots else turn % capacity
                    slot_counts[pm] += 1
                    if kind == "source" and not slots:
                        home_slots[pm] = stage.slot
                stage.select_chamber(pm)
                # Non-process residency uses the integer sentinel from the compiled route.
                stage.residency = stage.residency_by_chamber[pm]
            problem.wafers.append(Wafer(
                wid=len(problem.wafers), mat_id=mat, route_name=pj.route_name, route_rank=rank,
                stages=stages, transports=list(transports), transport_step_ids=list(transport_steps),
                pjob_name=pj.name, pjob_priority=pj.priority, cjob_id=pj.cjob_id,
                cjob_job_type=pj.cjob_job_type, cjob_priority=pj.cjob_priority, task_mode=pj.task_mode,
            ))


def _module_state_value(value: Any) -> int:
    """把 ModuleState 的数字或名称归一化为标准枚举。"""
    if isinstance(value, str) and not value.strip().lstrip("-").isdigit():
        names = {"NORMAL": 0, "ALARM": 1, "MAINTAIN": 2, "INIT": 3}
        key = value.strip().upper()
        if key not in names:
            raise ValueError(f"未知 ModuleState: {value}")
        return names[key]
    result = int(value)
    if result not in {0, 1, 2, 3}:
        raise ValueError(f"未知 ModuleState: {value}")
    return result


def _runtime_fields(update_params: Mapping[str, Any]) -> Tuple[RuntimeAvailability, Dict[str, int]]:
    """将公司绝对可用时间转为本轮相对下界；槽号 0 表示模块整体。"""
    availability = RuntimeAvailability()
    current_time = float(update_params.get("CurrentTime") or 0.0)
    module_states: Dict[str, int] = {}
    def relative(time):
        return max(float(time) - current_time, 0.0)
    for robot_name, raw_config in (update_params.get("Robots") or {}).items():
        config = raw_config or {}
        if config.get("TimeToAvailable") is not None:
            availability.robot_ready[str(robot_name)] = relative(config["TimeToAvailable"])
        positions = {
            str(arm.get("SlotAtStation"))
            for arm in (config.get("ArmInfo") or {}).values()
            if isinstance(arm, Mapping) and arm.get("SlotAtStation")
        }
        if len(positions) == 1:
            availability.robot_positions[str(robot_name)] = next(iter(positions))

    for station_name, raw_config in (update_params.get("Stations") or {}).items():
        config = raw_config or {}
        station_key = str(station_name)
        if config.get("TimeToAvailable") is not None:
            availability.station_ready[station_key] = relative(config["TimeToAvailable"])
        raw_slots = config.get("TimeToAvailableOfSlot") or {}
        parsed_slots = {int(key): float(value) for key, value in raw_slots.items()}
        for raw_slot_id, ready_after in parsed_slots.items():
            ready = relative(ready_after)
            if raw_slot_id == 0:
                availability.station_ready[station_key] = max(
                    availability.station_ready.get(station_key, 0.0), ready)
            elif raw_slot_id >= 1:
                availability.slot_ready[(station_key, raw_slot_id)] = ready
        raw_state = config.get("ModuleState", config.get("State"))
        if raw_state is not None:
            module_states[station_key] = _module_state_value(raw_state)
    return availability, module_states


def _apply_module_states(problem: Problem, module_states: Mapping[str, int]) -> None:
    """剔除 Alarm/Maintain 模块；Init 按接口约定不阻塞调度。"""
    blocked = {name for name, state in module_states.items() if state in (1, 2)}
    problem.module_states = dict(module_states)
    if not blocked:
        return
    for wafer in problem.wafers:
        for stage in wafer.stages:
            candidates = [name for name in stage.cands if name not in blocked]
            if stage.chamber in blocked:
                if not candidates:
                    raise ValueError(
                        f"Route StepID={stage.step_id} 的所有候选模块均处于 Alarm/Maintain: "
                        f"{sorted(set(stage.cands) & blocked)}"
                    )
                stage.select_chamber(candidates[0])
                allowed_slots = stage.slot_options_by_chamber.get(stage.chamber, ())
                if allowed_slots:
                    stage.slot = int(allowed_slots[0]) - 1
            stage.cands = candidates or [stage.chamber]


def compile_problem(
    tool_topo: ToolTopologyInput,
    update_params: ScheduleTaskInput,
    *, partition_cascade_dummy: bool = False,
) -> Problem:
    """由 tool_topo + update_params 编译出调度算法唯一接收的 Problem。

    逐作业绑定设备、路线、加工配方和清洁时长。
    ProcessRecipes 在补齐前取出再传给补齐。PreDummyClean 合成 dummy 晶圆的
    route/PJob/CJob 须在 dual-view / 补齐之前。

    返回值中的实际 PM、LA/LB 和槽位都已固定，可直接交给调度与 timing。
    """
    validate_tool_topology(tool_topo)
    validate_schedule_task(update_params)
    runtime_availability, module_states = _runtime_fields(update_params)
    module_states = {**_runtime_fields(tool_topo)[1], **module_states}
    payload = deepcopy(dict(update_params))
    # ``Stations`` 中的静态能力来自 Init 拓扑，但 ProcessCount 是重算快照
    # 的动态事实。先从 update 保存动态计数，再用 Init 拓扑组装路线；否则
    # 每次重算都会把已经完成的加工计数悄悄归零，WAC 会被推迟一片。
    update_process_visits = _initial_process_visits(update_params.get("Stations") or {})
    payload["Robots"] = deepcopy(dict(tool_topo.get("Robots") or {}))
    payload["Stations"] = deepcopy(dict(tool_topo.get("Stations") or {}))
    dummy_return_info = synthesize_dummy_routes(payload, partition_cascade=partition_cascade_dummy)
    # 双腔设备：2 片成对建模（须在补齐之前，清洁解析基于成对视图）
    apply_dual_view(payload)
    pjob_assignments = task_pjob_assignments(payload)
    recipes = recipe_index(update_params.get("ProcessRecipes"))
    if not pjob_assignments:
        raise ValueError("task payload has no usable ProcessJobs")

    stations_cfg = payload.get("Stations") or {}
    problem = Problem(
        chambers=_build_chambers(stations_cfg), robots=_build_robots(payload.get("Robots") or {}), wafers=[],
        dual_view=deepcopy(payload.get("_DualView")),
        initial_process_visits=_initial_process_visits(stations_cfg),
    )
    _populate_jobs(problem, pjob_assignments, stations_cfg, recipes)
    # Dummy PJob 顶层 owner 保留首段归属供旧状态识别；跨产品复用时的精确归属
    # 已随 RouteStep 展开到 Stage.dummy_owner。
    problem.dummy_owner = {
        str(pj.get("JobName") or ""): str(pj["_ProductPJob"])
        for pj in (payload.get("ProcessJobs") or [])
        if isinstance(pj, Mapping) and pj.get("_ProductPJob")
    }
    task_signatures = dispatch_task_signatures(update_params)
    for wafer in problem.wafers:
        wafer.dispatch_task_signature = task_signatures.get(wafer.pjob_name, "")
    problem.initial_process_visits.update(update_process_visits)
    for station_name, station in (update_params.get("Stations") or {}).items():
        owner = station.get("PJobName") or []
        problem.initial_process_visit_owners[str(station_name)] = (
            [owner] if isinstance(owner, str) else list(owner)
        )
    problem.dummy_return_info = dummy_return_info
    problem.runtime_availability = runtime_availability
    _apply_module_states(problem, module_states)
    return problem
