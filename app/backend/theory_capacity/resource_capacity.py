"""与调度策略无关的资源产能上界及其观测达成率。

将完整产品组合放松为连续流量：自由选腔/选锁，压力循环次数也是变量；只保留
必要加工、取放及最大槽位装载约束；单进单出锁另计整批门动作、必要往返和对准。
Dummy/DummyWAC 必要趟数另占流量和 DummyPort 搬运能力，产出只计有效产品。
模型不接收 MoveList 或固定循环序列，计入必要清洁、共门及机器人流量负荷。
有限窗口产能仅用于观测比较，即使达到 100% 也不宣称长期稳态最优。
"""

from collections import Counter, defaultdict
from fractions import Fraction
import math
from typing import Any, Callable, Mapping

from app.backend.theory_capacity.resource_capacity_input import (
    ResourceCapacityInput, ResourceCapacityUnsupported, read_resource_capacity_input, pressure_seconds, station_capacity,
)
from app.backend.theory_capacity.resource_linear_program import maximize_resource_flow
from app.backend.theory_capacity.dedicated_loadlock_capacity import dedicated_loadlock_bounds, dedicated_batch_constraints
from app.backend.theory_capacity.chamber_resource_load import minimum_chamber_doors
from app.backend.theory_capacity.robot_resource_load import loaded_transfer_work, empty_transfer_constraints

SECONDS_PER_HOUR = 3600
OBSERVATION_TOLERANCE = 1e-6
RELAXATIONS = [
    "门允许 Swap 共用，带片转位按最短路径与持片容量放松；省略多槽空载重排、等待、阻塞及启动收尾",
    "条件可能不触发的清洁按零放松；省略 Q-time、驻留、优先级和选腔绑定",
    "允许连续流量、自由选腔选锁；双臂逐片取放，同一 Arm 多槽才放松同时取放",
    "切压次数由模型决定，装载上限只取设备物理容量",
]


def _solve_resource_capacity_bound(
    problem: ResourceCapacityInput,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """返回冻结输入的资源上界、精确证书和解释；输入不含算法输出且不被修改。

    物料数量和清洁趟数决定完整 PJob 组合重复生产的负荷；不使用发布时间、实际切压批量或当前占用。
    不支持的输入抛出带稳定原因码的异常，由指标层投影为空值。
    """
    constraints, labels = [], []
    product_balance_constraints = []
    resource_rows = defaultdict(dict)
    directions = defaultdict(dict)
    port_flows = defaultdict(lambda: defaultdict(set))
    wac_groups = {}
    robot_balances = defaultdict(lambda: defaultdict(dict))
    variable_count = 1  # x[0] 是有效产品片/h；Dummy 只消耗资源，不提供产出。
    total_products = sum(problem.products.values())
    lock_bounds = dedicated_loadlock_bounds(problem)

    def add_constraint(coefficients: dict, right: Fraction, label: str) -> None:
        """保留稀疏约束及可解释名称，供精确对偶证书定位资源。"""
        constraints.append(({key: Fraction(value) for key, value in coefficients.items() if value}, Fraction(right)))
        labels.append(label)

    workloads = [(False, product, count) for product, count in problem.products.items()]
    workloads.extend((True, trip, count) for trip, count in problem.dummy_flows.items())
    for product_index, (is_dummy, product, count) in enumerate(workloads):
        share = Fraction(count, total_products)
        balance_constraints = []
        if not is_dummy:
            product_balance_constraints.append(balance_constraints)
        for stage_index, options in enumerate(product):
            balance = {0: -share}
            for option in options:
                variable = variable_count
                variable_count += 1
                balance[variable] = Fraction(1)
                station = problem.stations[option.station]
                kind = str(station.get("Type", "")).casefold()
                # 腔室以槽秒计容量；双槽/双腔按物理片而非逻辑对计数。
                if "process" in kind or "chamber" in kind or option.process_seconds:
                    resource_rows[f"站点 {option.station}"][variable] = (
                        option.process_seconds + option.pick_seconds + option.place_seconds
                        + option.fixed_clean_seconds + minimum_chamber_doors(problem, option)
                    ) / station_capacity(station)
                    if option.wac_interval:
                        if station_capacity(station) != 1:
                            raise ResourceCapacityUnsupported("UNSUPPORTED_WAC_CAPACITY", "多槽共享 WAC 计数不能套用单槽 PJob 周期公式")
                        group = wac_groups.setdefault((product_index, option.station),
                            {"variables": [], "interval": option.wac_interval, "seconds": option.wac_seconds,
                             "jobsPerProduct": share / option.job_profile_count, "jobSize": option.job_product_count,
                             "mandatoryVisits": 0})
                        if group["interval"] != option.wac_interval:
                            raise ResourceCapacityUnsupported("UNSUPPORTED_WAC_COUNTER", "同腔重入的 WAC 阈值不一致")
                        group["seconds"] = min(group["seconds"], option.wac_seconds)
                        group["variables"].append(variable)
                        group["mandatoryVisits"] += int(option.wac_mandatory)
                for robot, seconds in ((option.pick_robot, option.pick_seconds),
                                       (option.place_robot, option.place_seconds)):
                    if robot:
                        row = resource_rows[f"机器人 {robot}"]
                        row[variable] = row.get(variable, 0) + seconds
                for robot, sign in ((option.place_robot, 1), (option.pick_robot, -1)):
                    if robot:
                        row = robot_balances[robot][option.station]
                        row[variable] = row.get(variable, 0) + sign
                if option.pick_robot:
                    row = resource_rows[f"机器人 {option.pick_robot}"]
                    row[variable] += loaded_transfer_work(problem, product, stage_index, option)
                if option.pressure_direction:
                    directions[(option.station, option.pressure_direction)][variable] = Fraction(1)
                    # 锁口取放与切压共用整把锁的时间预算；机器人负荷不能替代锁负荷。
                    # 多片服务已在输入层乐观摊销，此处不再除以锁容量。
                    resource_rows[f"LoadLock {option.station}"][variable] = (
                        option.pick_seconds + option.place_seconds
                    )
                    if option.station in lock_bounds:
                        bound = lock_bounds[option.station]
                        boundary = product[stage_index - 1 if option.pressure_direction == "pump" else stage_index + 1]
                        cost = min(Fraction(bound["portRoundTripSeconds"][item.station]) for item in boundary)
                        port_flows[option.station][cost].add(variable)
            label = f"{'Dummy 通行' if is_dummy else '产品'} {product_index + 1} 工步 {stage_index + 1} 流量守恒"
            balance_constraints.append((len(constraints), len(constraints) + 1))
            add_constraint(balance, Fraction(0), label)
            add_constraint({key: -value for key, value in balance.items()}, Fraction(0), label)

    # 同一压力循环可同时支持一批进片与一批出片；两方向共享 n，不相加计压。
    locks = sorted({name for name, _ in directions})
    for name in locks:
        station = problem.stations[name]
        cycle_variable = variable_count
        variable_count += 1
        resource_rows[f"LoadLock {name}"][cycle_variable] = (
            pressure_seconds(station, "pump") + pressure_seconds(station, "vent")
        )
        for direction in ("pump", "vent"):
            flows = dict(directions.get((name, direction), {}))
            flows[cycle_variable] = -Fraction(station_capacity(station))
            add_constraint(flows, Fraction(0), f"LoadLock {name} {direction} 物理装载上限")
        if name in lock_bounds:
            bound = lock_bounds[name]
            add_constraint({variable: Fraction(bound["minimumSecondsPerWafer"])
                            for variable in directions[name, bound["direction"]]},
                           Fraction(SECONDS_PER_HOUR), f"LoadLock {name} 单向批服务（门、往返与对准）")
            if problem.dummy_flows:
                variable_count, batch_constraints = dedicated_batch_constraints(bound, port_flows[name], variable_count)
                for coefficients, right, label in batch_constraints:
                    add_constraint(coefficients, right, label)
    variable_count, empty_constraints, empty_work = empty_transfer_constraints(problem, robot_balances, variable_count)
    for coefficients, right, label in empty_constraints:
        add_constraint(coefficients, right, label)
    for robot, row in empty_work.items():
        resource_rows[f"机器人 {robot}"].update(row)
    # floor(n/K) >= (n-K+1)/K：有限 PJob 的余数不能被误算成必需清洁。
    for (_, station), group in wac_groups.items():
        clean_variable = variable_count
        variable_count += 1
        row = dict.fromkeys(group["variables"], Fraction(1))
        row[clean_variable] = -Fraction(group["interval"])
        row[0] = -(group["interval"] - 1) * group["jobsPerProduct"]
        add_constraint(row, Fraction(0), f"站点 {station} 有限 PJob WAC 次数")
        mandatory_count = (group["jobSize"] * group["mandatoryVisits"]) // group["interval"]
        if mandatory_count:
            add_constraint({0: mandatory_count * group["jobsPerProduct"], clean_variable: -Fraction(1)},
                           Fraction(0), f"站点 {station} 必经工序 WAC 次数")
        resource_rows[f"站点 {station}"][clean_variable] = group["seconds"]
    for label, row in resource_rows.items():
        add_constraint(row, Fraction(SECONDS_PER_HOUR), label)
    optimum, dual = maximize_resource_flow(constraints, variable_count, should_stop)
    if optimum <= 0:
        raise ResourceCapacityUnsupported("NO_POSITIVE_CAPACITY", "资源模型没有正产能")
    # 浮点展示向上取相邻数，避免精确上界在序列化时向下舍入。
    upper = math.nextafter(float(optimum), math.inf)
    # 同工艺端口已经合并为自由候选时，上界直接覆盖任意兼容端口比例。
    # 其余输入的比例只出现在总产能这一列。每类产品的净对偶覆盖都 >= 1 时，同一证书对
    # 任意非负、总和为 1 的产品比例仍成立，无需让居中样本与整批严格等比例。
    has_cleaning = bool(wac_groups) or any(option.fixed_clean_seconds for product in problem.products for stage in product for option in stage)
    product_mix_independent = problem.load_port_mix_relaxed or (not (problem.dummy_flows or has_cleaning) and all(
        sum((dual[negative] - dual[positive] for positive, negative in balance_constraints), Fraction(0)) >= 1
        for balance_constraints in product_balance_constraints
    ))
    return {
        "upperBoundWph": upper,
        "exactUpperBoundWph": str(optimum),
        "model": "strategy-independent-resource-flow-v7",
        "scope": "冻结输入的完整 PJob 组合重复生产，按有效产品物理片计产能",
        "relaxations": list(RELAXATIONS) + (["同工艺、同清洁及同 Dummy 单位负荷的 LoadPort 作为自由候选，覆盖任意端口配比"]
                                           if problem.load_port_mix_relaxed else []),
        "dedicatedLoadLocks": list(lock_bounds.values()),
        "dummyTraffic": {"requiredTrips": sum(problem.dummy_flows.values()),
                         "effectiveProductFraction": str(Fraction(total_products, total_products + sum(problem.dummy_flows.values()))),
                         "obligations": problem.dummy_obligations,
                         "cleaningTimeIncluded": True},
        "limitingResources": [label for label, weight, (_, right) in zip(labels, dual, constraints)
                              if weight > 0 and right > 0],
        "certificate": {"kind": "exact-rational-lp-dual", "verified": True,
                        "productMixIndependent": product_mix_independent,
                        "equivalentLoadPortsRelaxed": problem.load_port_mix_relaxed},
        "productCount": total_products,
    }


def calculate_resource_capacity_bound(
    replay_context: Mapping[str, Any] | None,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """公共冻结输入边界：校验标准设备/工艺并返回可 JSON 序列化的精确资源上界。"""
    problem = read_resource_capacity_input(replay_context)
    return _solve_resource_capacity_bound(problem, should_stop)


def _product_mix_signature(product: tuple, stations: Mapping) -> tuple:
    """按资源模型的实际系数识别等价产品；同计时 LoadPort 名称不制造虚假的混料差异。"""
    stages = []
    for options in product:
        alternatives = set()
        for option in options:
            kind = str(stations[option.station].get("Type", "")).casefold()
            constrained = "process" in kind or "chamber" in kind or option.process_seconds or option.pressure_direction
            alternatives.add((option.station if constrained else "", option.process_seconds,
                              option.pick_robot, option.pick_seconds, option.place_robot,
                              option.place_seconds, option.pressure_direction))
        stages.append(tuple(sorted(alternatives)))
    return tuple(stages)


def analyze_resource_capacity(
    replay_context: Mapping[str, Any] | None,
    performance: Mapping[str, Any],
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """用官方产能样本比较资源上界，返回可直接展示的指标与稳定缺失原因。

    performance 仅提供产能值和样本物料 ID，不参与上界推导。样本组合须与冻结
    输入一致，或由同一个精确证书证明上界适用任意组合；超界值保留并标记。
    """
    result = {
        "upperBoundWph": None, "attainmentRatio": None, "maximumImprovementRatio": None,
        "status": "unavailable", "reason": "", "detail": "", "optimalityCertified": False,
    }
    try:
        problem = read_resource_capacity_input(replay_context)
        bound = _solve_resource_capacity_bound(problem, should_stop)
    except ResourceCapacityUnsupported as error:
        return {**result, "reason": error.code, "detail": str(error)}
    except (ValueError, KeyError, TypeError, OverflowError) as error:
        return {**result, "reason": "RESOURCE_MODEL_UNAVAILABLE", "detail": str(error)}
    result.update(bound)
    if performance.get("validationStatus") in {"failed", "skipped"}:
        return {**result, "reason": "OUTPUT_NOT_VALIDATED", "detail": "本次结果未通过输出校验，仅显示输入资源上界，不计算达成率"}
    throughput = performance.get("throughputPerHour")
    samples = performance.get("throughputSampleWafers") or []
    if not throughput or not samples:
        return {**result, "reason": "INSUFFICIENT_THROUGHPUT_SAMPLE",
                "detail": performance.get("throughputReason") or "缺少官方产能样本"}
    if any(str(material) not in problem.material_products for material in samples):
        return {**result, "reason": "UNMATCHED_THROUGHPUT_SAMPLE", "detail": "产能样本无法匹配冻结的完整产品输入"}
    sample_mix = Counter(_product_mix_signature(problem.material_products[str(material)], problem.stations)
                         for material in samples)
    full_mix = Counter()
    for product, count in problem.products.items():
        full_mix[_product_mix_signature(product, problem.stations)] += count
    if (not bound["certificate"]["productMixIndependent"]
            and any(sample_mix[product] * bound["productCount"] != count * len(samples)
                    for product, count in full_mix.items())):
        return {**result, "reason": "PRODUCT_MIX_MISMATCH", "detail": "居中产能样本与完整输入的产品组合不同，暂不计算达成率"}
    ratio = float(throughput) / bound["upperBoundWph"]
    result.update(attainmentRatio=ratio, status="observed", detail=(
        "居中样本产能 ÷ 策略无关资源上界；有限窗口观测值，不构成稳态最优性证明。"
    ))
    if ratio > 1 + OBSERVATION_TOLERANCE:
        result.update(status="window-exceeds-bound", reason="WINDOW_EXCEEDS_STEADY_BOUND",
                      detail="有限窗口产能超过长期资源上界；请检查集中出片、在制品边界或输入口径，不能解释为超越最优。")
    elif ratio > 0:
        result["maximumImprovementRatio"] = max(0.0, 1 / ratio - 1)
    return result
