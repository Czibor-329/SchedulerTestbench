"""加工腔必要清洁、门动作和机器人带片路径的资源负荷，不读取调度输出。

前后置清洁按 PJob 最大可能访问数作安全激活放松；周期 WAC 由求解层按有限 PJob
尾数建立清洁次数下界，不能直接每片加 C/K。门允许 Swap 共享，带片路径允许容量
摊销和更短中转路径。复杂清洁计数不猜测，显式返回不支持原因。
"""

from collections import Counter
from dataclasses import replace
from fractions import Fraction

from app.backend.theory_capacity.resource_capacity_input import ResourceCapacityUnsupported, _linear_steps, _seconds


def clean_tasks(conditions):
    """展开标准条件及其任务；复杂组合拒绝，避免误把可选义务当成必需清洁。"""
    for condition in conditions or []:
        orders = {str(row.get("Alias", "")): row for row in condition.get("ExecuteOrder") or []}
        for alias, tasks in (condition.get("CheckConditions") or {}).items():
            order = orders.get(str(alias), {})
            if order.get("Conditions") or order.get("Rule"):
                code = "UNSUPPORTED_DUMMY_CONDITION" if any(task.get("MaterialCount", 0) for task in tasks) else "UNSUPPORTED_CLEAN_CONDITION"
                raise ResourceCapacityUnsupported(code, "清洁资源上界暂不支持布尔组合条件")
            for task in tasks:
                yield order, task


def recipe_seconds(recipes, station, name):
    """严格读取清洁配方秒数；缺项不能当作零秒清洁。"""
    if (station, name) not in recipes:
        raise ResourceCapacityUnsupported("MISSING_CLEAN_RECIPE", f"缺少清洁配方 {station}/{name}")
    return recipes[station, name]


def add_product_cleaning(product, origin, job_count, recipes, weights, *, homogeneous=False, profile_count=0):
    """返回附加 Pre/Post 摊销与 WAC 参数的不可变产品；不修改原 Route。

固定清洁 C 除以 N*m，m 是每片可能访问同腔的次数。此量在实际使用腔室时不超过
一次清洁，无选腔时为零；属于激活下界而非把每个可选腔都强制收费。
    """
    visits = Counter(option.station for stage in product for option in stage)
    fixed = Counter()
    for field in ("PrePJob", "PostPJob", "PostCJob"):
        if field == "PostCJob" and origin.get(field):
            raise ResourceCapacityUnsupported("UNSUPPORTED_CLEAN_SCOPE", "CJob 清洁需独立边界，不能按每个 PJob 重复计费")
        for station, conditions in (origin.get(field) or {}).items():
            for order, task in clean_tasks(conditions):
                if task.get("MaterialCount", 0):
                    continue
                thresholds = order.get("ThresholdValueList") or []
                variable = order.get("StateVariableName") or ""
                if variable and variable != "IdleTime":
                    raise ResourceCapacityUnsupported("UNSUPPORTED_CLEAN_CONDITION", "前后置清洁状态变量无法证明必触发")
                if variable == "IdleTime" and (not thresholds or _seconds(thresholds[0], "IdleTime Min") > 0):
                    continue
                fixed[station] += recipe_seconds(recipes, station, task.get("CleanRecipe"))
    raw_stages = _linear_steps(origin)[::2]
    result = []
    for index, stage in enumerate(product):
        raw = {visit["StationName"]: visit for visit in raw_stages[index].get("Visits", [])}
        options = []
        for option in stage:
            visit = raw.get(option.station, {})
            if visit.get("BeforeInPM"):
                raise ResourceCapacityUnsupported("UNSUPPORTED_CLEAN_SCOPE", "BeforeInPM 清洁尚无统一触发下界")
            interval, duration = 0, Fraction(0)
            for order, task in clean_tasks(visit.get("AfterOutPM")):
                thresholds = order.get("ThresholdValueList") or []
                if order.get("StateVariableName") != "ProcessCount" or not thresholds or order.get("PreJuge"):
                    raise ResourceCapacityUnsupported("UNSUPPORTED_WAC_COUNTER", "WAC 仅支持 ProcessCount 正整数阈值、非预估计数")
                value = _seconds(thresholds[0], "WAC 阈值")
                weight = weights.get((option.station, visit.get("ProcessRecipe")), {}).get("ProcessCount")
                if value < 1 or value.denominator != 1 or weight != 1 or task.get("MaterialCount", 0):
                    raise ResourceCapacityUnsupported("UNSUPPORTED_WAC_COUNTER", "WAC 需要每产品访问增量为一的正整数周期")
                if interval and interval != int(value):
                    raise ResourceCapacityUnsupported("UNSUPPORTED_WAC_COUNTER", "同一 Visit 存在不同 WAC 周期")
                interval = int(value)
                duration += recipe_seconds(recipes, option.station, task.get("CleanRecipe"))
            options.append(replace(option, fixed_clean_seconds=fixed[option.station] / (job_count * visits[option.station]),
                                   wac_interval=interval, wac_seconds=duration,
                                   job_product_count=job_count if interval else 0,
                                   wac_mandatory=bool(interval and homogeneous and len(stage) == 1),
                                   job_profile_count=(profile_count or job_count) if interval else 0))
        result.append(tuple(options))
    return tuple(result)


def minimum_chamber_doors(problem, option):
    """每个加工周期至少一次开门和关门；允许出旧入新共门，避免按 Pick/Place 双收。

多槽站点由求解层按容量放松；清洁之间可共享闭门，不额外按每条清洁重复收门费。
    """
    station = problem.stations[option.station]
    opening = [_seconds((station.get(field) or {}).get(robot, 0), field)
               for field, robot in (("PickPrepareTime", option.pick_robot), ("PlacePrepareTime", option.place_robot)) if robot]
    closing = [_seconds((station.get(field) or {}).get(robot, 0), field)
               for field, robot in (("PickCompleteTime", option.pick_robot), ("PlaceCompleteTime", option.place_robot)) if robot]
    return min(opening, default=Fraction(0)) + min(closing, default=Fraction(0))


