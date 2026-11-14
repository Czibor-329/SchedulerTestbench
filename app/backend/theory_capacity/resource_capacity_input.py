"""从冻结的 AlgInit/AlgSchedule 输入读取策略无关的资源负荷。

只读取设备静态计时、完整产品路线和配方，不读取 MoveList、运行策略或机器人现场位置。
当前支持站点与唯一机器人交替的线性路线，允许并行选腔、选锁和重入；同时保留静态
机器人计时，供单进单出锁推导必要门动作与补片往返。未知输入拒绝计算，不使用默认加工时间。
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from fractions import Fraction
import math
from typing import Any, Mapping


class ResourceCapacityUnsupported(ValueError):
    """携带稳定原因码的资源上界输入错误。"""

    def __init__(self, code: str, detail: str):
        """保存前端可解释的原因码及中文说明。"""
        super().__init__(detail)
        self.code = code


@dataclass(frozen=True)
class ResourceOption:
    """某站点候选的每片必要负荷；时间均以秒表示。"""
    station: str
    process_seconds: Fraction
    pick_robot: str
    pick_seconds: Fraction
    place_robot: str
    place_seconds: Fraction
    pressure_direction: str
    fixed_clean_seconds: Fraction = Fraction(0)
    wac_interval: int = 0
    wac_seconds: Fraction = Fraction(0)
    job_product_count: int = 0
    wac_mandatory: bool = False
    job_profile_count: int = 0


@dataclass
class ResourceCapacityInput:
    """有效产品、必要 Dummy 趟数与原始设备；material_products 只核对产品样本。"""
    stations: dict
    products: Counter
    material_products: dict[str, tuple]
    robots: dict
    dummy_flows: Counter = field(default_factory=Counter)
    dummy_obligations: list[dict] = field(default_factory=list)
    recipes: dict = field(default_factory=dict)
    load_port_mix_relaxed: bool = False


def _seconds(value: Any, label: str, *, allow_negative: bool = False) -> Fraction:
    """严格读取十进制秒数，缺失、布尔值和非有限输入不能进入上界。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if isinstance(value, bool) or not math.isfinite(number) or (number < 0 and not allow_negative):
        raise ResourceCapacityUnsupported("INVALID_TIMING", f"{label} 缺少有效秒数")
    return Fraction(str(value))


def station_capacity(station: Mapping[str, Any]) -> int:
    """读取乐观物理槽位容量；不使用当前空闲槽位或算法的实际装载量。"""
    capacity = max(int(station.get("Capacity") or 0), len(station.get("Slots") or []))
    if capacity <= 0:
        raise ResourceCapacityUnsupported("MISSING_CAPACITY", "站点缺少物理容量")
    return capacity


def pressure_seconds(station: Mapping[str, Any], direction: str) -> Fraction:
    """读取 Pump/Vent 静态时间；只接受明确声明的压力转换。"""
    field = "PumpTime" if direction == "pump" else "VentTime"
    if field in station:
        return _seconds(station[field], field)
    values = [_seconds(row.get("Time"), field) for row in station.get("PrePrepareTime", [])
              if str(row.get("PrePrepareType", "")).casefold().startswith(direction)]
    if not values:
        raise ResourceCapacityUnsupported("MISSING_PRESSURE_TIMING", f"LoadLock 缺少 {field}")
    return min(values)


def _linear_steps(route: Mapping[str, Any]) -> list[dict]:
    """核对完整线性 Route；分支、断链和环不能按列表顺序冒充工艺路径。"""
    rows = route.get("RouteSteps") or []
    by_id = {row["StepID"]: row for row in rows}
    targets = {target for row in rows for target in row.get("PostStepID", [])}
    roots = set(by_id) - targets
    if len(by_id) != len(rows) or len(roots) != 1 or not targets.issubset(by_id):
        raise ResourceCapacityUnsupported("UNSUPPORTED_ROUTE", "资源上界需要完整的单一线性路线")
    result, current = [], roots.pop()
    while current is not None and current not in {row["StepID"] for row in result}:
        row = by_id[current]
        result.append(row)
        successors = row.get("PostStepID") or []
        if len(successors) > 1:
            raise ResourceCapacityUnsupported("UNSUPPORTED_ROUTE", "资源上界暂不支持分支路线")
        current = successors[0] if successors else None
    if current is not None or len(result) != len(rows) or len(rows) % 2 != 1:
        raise ResourceCapacityUnsupported("UNSUPPORTED_ROUTE", "资源上界需要站点与机器人交替的完整路线")
    return result


def _robot_name(step: Mapping[str, Any] | None, robots: Mapping[str, Any]) -> str:
    """读取路线要求的唯一搬运机器人，不固定其动作执行次序。"""
    if step is None:
        return ""
    names = {visit.get("StationName") for visit in step.get("Visits", [])}
    if len(names) != 1 or not names.issubset(robots):
        raise ResourceCapacityUnsupported("UNSUPPORTED_ROBOT_CHOICE", "搬运工步需要一个明确的机器人")
    return names.pop()


def maximum_simultaneous_transfer_count(robot: Mapping[str, Any]) -> int:
    """返回单个有效 Arm 的最大同时取放量；双臂总持片量不能合并成一次 Pick。

    CanMultiTrans 只是组合能力声明，必须另有同一 Arm 的多个真实手槽支撑。
    缺少 ArmInfo 时按逐片服务，避免凭 Capacity 猜测同时取放能力。
    """
    if not robot.get("CanMultiTrans"):
        return 1
    return max([1] + [len(set(arm.get("SlotIDs") or []))
                      for arm in (robot.get("ArmInfo") or {}).values()
                      if arm.get("IsEnable") is not False])


def _handling_seconds(robot: Mapping[str, Any], station: Mapping[str, Any], name: str, field: str) -> Fraction:
    """计算乐观取放负荷；普通单槽腔不会因双臂持片而把取放时间除以二。"""
    duration = _seconds((robot.get(field) or {}).get(name), f"{field}[{name}]")
    slots = sum(len(arm.get("SlotIDs") or []) for arm in (robot.get("ArmInfo") or {}).values()
                if arm.get("IsEnable") is not False)
    carrying_capacity = max(int(robot.get("Capacity") or 0), len(robot.get("Slot") or []), slots)
    if carrying_capacity <= 0:
        raise ResourceCapacityUnsupported("MISSING_ROBOT_CAPACITY", "机器人缺少持片容量与有效手槽定义")
    spatial_capacity = station_capacity(station)
    # 成组姿态可同时覆盖多个单槽物理站，不能误按单站容量限制机器人的批取放。
    for arm in (robot.get("ArmInfo") or {}).values():
        if arm.get("IsEnable") is False:
            continue
        for group, mapping in (arm.get("SlotsStationMap") or {}).items():
            members = {(str(member.get("Key")), str(member.get("Value")))
                       for targets in mapping.values() for member in targets}
            if any(member_station == name for member_station, _ in members):
                spatial_capacity = max(spatial_capacity, len(members))
                # 同一手槽可对准多个候选站槽；候选数不能扩大实际持片容量。
                if group in (robot.get(field) or {}):
                    duration = min(duration, _seconds(robot[field][group], f"{field}[{group}]"))
    batch = min(spatial_capacity, carrying_capacity, maximum_simultaneous_transfer_count(robot))
    return duration / max(1, batch)


def _pressure_direction(station: Mapping[str, Any], incoming: str, outgoing: str) -> str:
    """从设备压力转换定义识别穿越方向，不使用运行中实际切压动作。"""
    for row in station.get("PrePrepareTime", []):
        if row.get("LastItem") == incoming and row.get("CurrentItem") == outgoing:
            kind = str(row.get("PrePrepareType", "")).casefold()
            if kind.startswith("pump"):
                return "pump"
            if kind.startswith("vent"):
                return "vent"
    raise ResourceCapacityUnsupported("UNKNOWN_PRESSURE_DIRECTION", "无法从设备定义识别 LoadLock 的进出压力方向")


def _product(route: Mapping[str, Any], stations: Mapping, robots: Mapping, recipes: Mapping,
             *, boundary_type: str = "loadport") -> tuple:
    """将一条产品路线转成可比较的必要负荷；忽略名称、槽号和清洁等放松约束。"""
    steps = _linear_steps(route)
    stages = []
    for index in range(0, len(steps), 2):
        step = steps[index]
        incoming = _robot_name(steps[index - 1] if index else None, robots)
        outgoing = _robot_name(steps[index + 1] if index + 1 < len(steps) else None, robots)
        options = []
        for visit in step.get("Visits", []):
            name = str(visit.get("StationName") or "")
            station = stations.get(name)
            if not isinstance(station, Mapping):
                raise ResourceCapacityUnsupported("UNSUPPORTED_COMPOSITE_STATION", f"暂不支持未展开的组合站点：{name}")
            station_capacity(station)
            process = Fraction(0)
            if step.get("NeedProcess"):
                recipe_key = (name, visit.get("ProcessRecipe"))
                if recipe_key not in recipes:
                    raise ResourceCapacityUnsupported("MISSING_PROCESS_RECIPE", f"缺少加工配方：{recipe_key}")
                offset = _seconds((visit.get("MoveTimeOffset") or {}).get("9", 0), "加工偏移", allow_negative=True)
                process = max(Fraction(0), recipes[recipe_key] + offset)
            direction = (_pressure_direction(station, incoming, outgoing)
                         if str(station.get("Type", "")).casefold() == "loadlock" else "")
            options.append(ResourceOption(
                name, process, outgoing,
                _handling_seconds(robots[outgoing], station, name, "PickTime") if outgoing else Fraction(0),
                incoming,
                _handling_seconds(robots[incoming], station, name, "PlaceTime") if incoming else Fraction(0),
                direction,
            ))
        if not options:
            raise ResourceCapacityUnsupported("EMPTY_VISITS", "路线工步没有站点候选")
        stages.append(tuple(sorted(set(options), key=lambda option: repr(option))))
    if any(str(stations[option.station].get("Type", "")).casefold() != boundary_type
           for stage in (stages[0], stages[-1]) for option in stage):
        raise ResourceCapacityUnsupported("UNSUPPORTED_ROUTE_BOUNDARY", f"资源上界路线需要从 {boundary_type} 出发并返回")
    return tuple(stages)


def read_resource_capacity_input(replay_context: Mapping[str, Any] | None) -> ResourceCapacityInput:
    """从冻结输入读取完整产品组合并去除重算重复；不回读工作区或修改任何输入。

    同一物料实例只采用首次完整 Route；配方发生动态修改或存在负搬运偏移时拒绝，
    防止理论负荷高于实际必要负荷。Dummy 必要通行和加工腔清洁单独解析；Q-time、驻留和选腔绑定仍明确放松。
    """
    if not isinstance(replay_context, Mapping):
        raise ResourceCapacityUnsupported("MISSING_FROZEN_INPUT", "缺少本次运行冻结的设备和工艺输入，请重新运行测试")
    plan = replay_context.get("plan") or {}
    if plan.get("executionTimingEnabled"):
        raise ResourceCapacityUnsupported("EXECUTION_TIMING_VARIATION", "本次启用了执行时间波动，不能用静态设备时间计算达成率")
    device = plan.get("device") or {}
    stations, robots = device.get("Stations") or {}, device.get("Robots") or {}
    if not stations or not robots:
        raise ResourceCapacityUnsupported("MISSING_FROZEN_INPUT", "冻结输入缺少设备 Stations/Robots")
    recipes, instances = {}, {}
    for update in replay_context.get("updates") or []:
        for recipe in update.get("ProcessRecipes") or []:
            key = (recipe.get("ModuleName"), recipe.get("Name"))
            duration = _seconds(recipe.get("Time"), f"配方 {key}")
            if key in recipes and recipes[key] != duration:
                raise ResourceCapacityUnsupported("DYNAMIC_PROCESS_RECIPE", "运行中修改了加工配方时间，当前上界不支持动态工艺")
            recipes[key] = duration
        for material in update.get("Materials") or []:
            if str(stations.get(material.get("SrcPortName"), {}).get("Type", "")).casefold() != "loadport":
                continue
            route = material.get("Route") or {}
            for step in route.get("RouteSteps") or []:
                for visit in step.get("Visits") or []:
                    if any(str(kind) != "9" and _seconds(value, "动作偏移", allow_negative=True) < 0
                           for kind, value in (visit.get("MoveTimeOffset") or {}).items()):
                        raise ResourceCapacityUnsupported("NEGATIVE_HANDLING_OFFSET", "存在负的搬运动作偏移，不能沿用静态取放下界")
            key = (str(material.get("PJobName", "")), str(material.get("ID")))
            instances.setdefault(key, route)
    if not instances:
        raise ResourceCapacityUnsupported("MISSING_PRODUCT_INPUT", "冻结输入没有完整产品物料和配方")
    from app.backend.theory_capacity.chamber_resource_load import add_product_cleaning
    job_counts = Counter(job for job, _ in instances)
    origins = {str(job.get("JobName")): job.get("OriginRoute")
               for update in replay_context.get("updates") or [] for job in update.get("ProcessJobs") or []}
    weights = {(recipe.get("ModuleName"), recipe.get("Name")): recipe.get("Weight", {})
               for update in replay_context.get("updates") or [] for recipe in update.get("ProcessRecipes") or []}
    products, material_products = Counter(), {}
    raw_products = {key: _product(route, stations, robots, recipes) for key, route in instances.items()}
    profile_counts = Counter((job, product) for (job, _), product in raw_products.items())
    job_profiles = defaultdict(set)
    for (job, _), product in raw_products.items():
        job_profiles[job].add(product)
    for (job, material_id), route in instances.items():
        product = add_product_cleaning(raw_products[job, material_id], origins.get(job) or route,
                                       job_counts[job], recipes, weights, homogeneous=len(job_profiles[job]) == 1,
                                       profile_count=profile_counts[job, raw_products[job, material_id]])
        products[product] += 1
        if material_id in material_products and material_products[material_id] != product:
            raise ResourceCapacityUnsupported("AMBIGUOUS_MATERIAL_ID", "同一物料 ID 对应不同工艺，无法匹配产能样本")
        material_products[material_id] = product
    problem = ResourceCapacityInput(dict(stations), products, material_products, dict(robots))
    problem.recipes = recipes
    # Dummy 由 PJob 清洁义务定义趟数，不能把库存片数量当作额外产出或趟数。
    from app.backend.theory_capacity.dummy_capacity_input import read_dummy_capacity_flows
    problem.dummy_flows, problem.dummy_obligations = read_dummy_capacity_flows(
        replay_context, problem, instances,
    )
    # 同工艺的 LP 比例只影响端口服务，不应被误判为不同加工或清洁组合。
    # 把兼容端口放松为候选集合，得到覆盖任意 LP 配比的输入上界，仍不读取样本。
    def technology_profile(product):
        """保留完整加工/清洁负荷，仅消除 LoadPort 的名称与取放时间差别。"""
        return tuple(tuple(replace(option, station='', pick_seconds=Fraction(0), place_seconds=Fraction(0))
                           if str(stations[option.station].get('Type', '')).casefold() == 'loadport'
                           else option for option in options) for options in product)

    same_technology = len({technology_profile(product) for product in products}) == 1
    dummy_profiles = {job: [] for job in job_counts}
    for obligation in problem.dummy_obligations:
        dummy_profiles[obligation['pjob']].append((obligation['chamber'], obligation['task'],
            Fraction(obligation['requiredTrips'], job_counts[obligation['pjob']]),
            tuple(obligation['dummyPorts']), obligation['hasEmptyWac']))
    same_dummy_load = len({tuple(sorted(rows)) for rows in dummy_profiles.values()}) == 1
    if len(products) > 1 and same_technology and same_dummy_load:
        variants = list(products)
        merged = tuple(tuple(dict.fromkeys(option for product in variants for option in product[index]))
                       for index in range(len(variants[0])))
        problem.products = Counter({merged: sum(products.values())})
        problem.load_port_mix_relaxed = True
    return problem
