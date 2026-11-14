"""测试组性能投影与汇总。

读取单次分析的稳定指标，负责逐测试列、分位数及组内比较；不读取制品、执行
调度或计算资源上界。单次 MoveList 指标仍由 analysis 拥有。
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Mapping, Optional, Sequence

from app.backend.analysis import (
    COMPARISON_TOLERANCE_PERCENT, _finite_number, _finite_or_none, _natural_key, _percentile,
)

def _group_case_throughput(performance: Optional[Mapping[str, Any]]) -> Optional[float]:
    """读取单测官方产能；样本不足或非正值视为缺失，避免把 0 当成有效产能。"""
    if not isinstance(performance, Mapping):
        return None
    value = _finite_or_none(performance.get("throughputPerHour"))
    if value is None or value <= 0:
        return None
    return value


def _normalize_group_case(input_case: Mapping[str, Any]) -> Dict[str, Any]:
    """把一条测试结果规范化为组级统计的稳定字段。"""
    makespan = _finite_or_none(input_case.get("makespan"))
    baseline_makespan = _finite_or_none(input_case.get("baselineMakespan"))
    status = str(input_case.get("status") or "unknown")
    comparable = (
        status == "succeeded"
        and makespan is not None
        and baseline_makespan is not None
        and baseline_makespan > 0
    )
    improvement = (
        (baseline_makespan - makespan) / baseline_makespan * 100
        if comparable and baseline_makespan is not None and makespan is not None
        else None
    )
    performance = (
        input_case.get("performance")
        if isinstance(input_case.get("performance"), Mapping)
        else None
    )
    primary = (
        performance.get("primaryBottleneck")
        if isinstance(performance, Mapping)
        and isinstance(performance.get("primaryBottleneck"), Mapping)
        else None
    )
    legacy = (
        performance.get("bottleneck")
        if isinstance(performance, Mapping)
        and isinstance(performance.get("bottleneck"), Mapping)
        else None
    )
    raw_candidates = (
        performance.get("bottleneckCandidates", [])
        if isinstance(performance, Mapping)
        else []
    )
    candidates = [
        {
            "resourceName": candidate.get("label"),
            "utilization": candidate.get("utilization"),
            "score": candidate.get("score"),
            "confidence": candidate.get("confidence"),
        }
        for candidate in raw_candidates
        if isinstance(candidate, Mapping)
    ]
    if not candidates and legacy:
        candidates = [{
            "resourceName": legacy.get("name"),
            "utilization": legacy.get("utilization"),
            "score": legacy.get("utilization"),
            "confidence": "",
        }]

    def sampled_metric(field: str, value: str) -> Optional[float]:
        """读取具有 sampleCount 的时长指标。"""
        metric = performance.get(field) if isinstance(performance, Mapping) else None
        return (
            _finite_or_none(metric.get(value))
            if isinstance(metric, Mapping) and metric.get("sampleCount")
            else None
        )

    window = performance.get("window") if isinstance(performance, Mapping) else None
    load_lock = performance.get("loadLockEfficiency") if isinstance(performance, Mapping) else None
    # 公司产能基线不依赖 MoveList；产能比 = 算法产能 / 基线产能。
    throughput_per_hour = _group_case_throughput(performance)
    company_capacity_baseline_wph = _finite_or_none(
        input_case.get("companyCapacityBaselineWph")
    )
    company_capacity_ratio = (
        throughput_per_hour / company_capacity_baseline_wph
        if (
            throughput_per_hour is not None
            and company_capacity_baseline_wph is not None
            and company_capacity_baseline_wph > 0
        )
        else None
    )
    return {
        "id": str(input_case.get("id") or ""),
        "name": str(input_case.get("name") or ""),
        "status": status,
        "validation": str(input_case.get("validation") or "unknown"),
        "validationPassed": input_case.get("validation") == "passed",
        "makespan": makespan,
        "baselineMakespan": baseline_makespan,
        "comparable": comparable,
        "improvementPercent": improvement,
        "performanceRatio": (
            makespan / baseline_makespan
            if comparable and makespan is not None and baseline_makespan
            else None
        ),
        "cpuTimeMs": _finite_or_none(input_case.get("cpuTimeMs")),
        "averageRecomputeTimeMs": (
            _finite_or_none(performance.get("averageRecomputeTimeMs"))
            if isinstance(performance, Mapping)
            else None
        ),
        "elapsedTimeMs": _finite_or_none(input_case.get("elapsedTimeMs")),
        "bottleneckResource": str(
            (primary or {}).get("label") or (legacy or {}).get("name") or ""
        ),
        "bottleneckUtilization": _finite_or_none(
            (primary or {}).get("utilization", (legacy or {}).get("utilization"))
        ),
        "bottleneckCandidateCount": len(raw_candidates) if raw_candidates else int(bool(legacy)),
        "bottleneckCandidates": candidates,
        "throughputPerHour": throughput_per_hour,
        "resourceCapacity": (
            performance.get("resourceCapacity") if isinstance(performance, Mapping) else None
        ),
        "companyCapacityBaselineWph": company_capacity_baseline_wph,
        "companyCapacityRatio": company_capacity_ratio,
        "throughputSampleCount": (
            max(0, int(_finite_number(performance.get("throughputSampleCount"), 0)))
            if isinstance(performance, Mapping)
            else 0
        ),
        "throughputReason": (
            str(performance.get("throughputReason") or "")
            if isinstance(performance, Mapping)
            else ""
        ),
        "departureIntervalCv": (
            _finite_or_none(performance.get("departureIntervalCv"))
            if isinstance(performance, Mapping)
            else None
        ),
        "processChamberDwellMeanSeconds": sampled_metric(
            "processChamberDwellTime", "meanSeconds",
        ),
        "robotWaferDwellMeanSeconds": sampled_metric(
            "robotWaferDwellTime", "meanSeconds",
        ),
        "waferSystemResidenceMeanSeconds": sampled_metric(
            "waferSystemResidenceTime", "meanSeconds",
        ),
        "waferSystemResidenceCv": sampled_metric(
            "waferSystemResidenceTime", "coefficientOfVariation",
        ),
        "windowMethod": str(window.get("method") or "") if isinstance(window, Mapping) else "",
        "loadLockWafersPerCycle": (
            _finite_or_none(load_lock.get("wafersPerCycle"))
            if isinstance(load_lock, Mapping) and load_lock.get("cycleCount")
            else None
        ),
        "loadLockFullCycleRatio": (
            _finite_or_none(load_lock.get("fullLoadCycleRatio"))
            if isinstance(load_lock, Mapping) and load_lock.get("cycleCount")
            else None
        ),
        "loadLockEmptyCycleRatio": (
            _finite_or_none(load_lock.get("emptyLoadCycleRatio"))
            if isinstance(load_lock, Mapping) and load_lock.get("cycleCount")
            else None
        ),
        "analysisStatus": str(input_case.get("analysisStatus") or ""),
        "error": str(input_case.get("error") or ""),
    }


def analyze_test_group_performance(
    inputs: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    """生成测试组统计，不压缩为跨量纲综合分数，也不相对某一测试计算差异。"""
    cases = [_normalize_group_case(input_case) for input_case in inputs]
    succeeded = [item for item in cases if item["status"] == "succeeded"]
    comparable = [item for item in cases if item["comparable"]]
    improvements = [
        item["improvementPercent"]
        for item in comparable
        if item["improvementPercent"] is not None
    ]
    total_makespan = sum(item["makespan"] or 0.0 for item in comparable)
    total_baseline = sum(item["baselineMakespan"] or 0.0 for item in comparable)

    def succeeded_values(field: str, positive: bool = False) -> List[float]:
        """收集成功案例中的有效数值字段。"""
        values = [
            item[field] for item in succeeded
            if item[field] is not None
            and (not positive or item[field] > 0)
        ]
        return [float(value) for value in values]

    cpu_times = [
        float(item["cpuTimeMs"])
        for item in succeeded
        if item["cpuTimeMs"] is not None and item["cpuTimeMs"] >= 0
    ]
    frequency_map: Dict[str, List[float]] = defaultdict(list)
    window_method_counts: Dict[str, int] = defaultdict(int)
    for item in succeeded:
        for candidate in item["bottleneckCandidates"]:
            resource_name = str(candidate.get("resourceName") or "")
            utilization = _finite_or_none(candidate.get("utilization"))
            if resource_name and utilization is not None:
                frequency_map[resource_name].append(utilization)
        if item["windowMethod"]:
            window_method_counts[item["windowMethod"]] += 1
    frequencies = [
        {
            "resourceName": resource_name,
            "count": len(values),
            "share": len(values) / len(succeeded) if succeeded else 0.0,
            "medianUtilization": _percentile(values, 0.5) or 0.0,
        }
        for resource_name, values in frequency_map.items()
    ]
    frequencies.sort(
        key=lambda item: (
            -item["count"],
            -item["medianUtilization"],
            _natural_key(item["resourceName"]),
        ),
    )
    validation_passed_count = sum(
        1 for item in succeeded if item["validationPassed"]
    )
    return {
        "cases": cases,
        "totalCount": len(cases),
        "succeededCount": len(succeeded),
        "failedCount": len(cases) - len(succeeded),
        "metricsCount": sum(bool(item.get("performance")) for item in inputs),
        "validationPassedCount": validation_passed_count,
        "validationPassRate": (
            validation_passed_count / len(succeeded) if succeeded else 0.0
        ),
        "comparableCount": len(comparable),
        "winCount": sum(
            1 for value in improvements
            if value > COMPARISON_TOLERANCE_PERCENT
        ),
        "tieCount": sum(
            1 for value in improvements
            if abs(value) <= COMPARISON_TOLERANCE_PERCENT
        ),
        "regressionCount": sum(
            1 for value in improvements
            if value < -COMPARISON_TOLERANCE_PERCENT
        ),
        "weightedImprovementPercent": (
            (total_baseline - total_makespan) / total_baseline * 100
            if total_baseline > 0
            else None
        ),
        "medianImprovementPercent": _percentile(improvements, 0.5),
        "worstRegressionPercent": (
            min(improvements) if any(value < 0 for value in improvements) else None
        ),
        "medianCpuTimeMs": _percentile(cpu_times, 0.5),
        "medianAverageRecomputeTimeMs": _percentile(
            succeeded_values("averageRecomputeTimeMs"), 0.5,
        ),
        "p90CpuTimeMs": _percentile(cpu_times, 0.9),
        "totalCpuTimeMs": sum(cpu_times),
        "medianBottleneckUtilization": _percentile(
            succeeded_values("bottleneckUtilization"), 0.5,
        ),
        "medianThroughputPerHour": _percentile(
            succeeded_values("throughputPerHour", positive=True), 0.5,
        ),
        "throughputEligibleCount": len(
            succeeded_values("throughputPerHour", positive=True),
        ),
        "medianDepartureIntervalCv": _percentile(
            succeeded_values("departureIntervalCv"), 0.5,
        ),
        "medianProcessChamberDwellMeanSeconds": _percentile(
            succeeded_values("processChamberDwellMeanSeconds"), 0.5,
        ),
        "medianRobotWaferDwellMeanSeconds": _percentile(
            succeeded_values("robotWaferDwellMeanSeconds"), 0.5,
        ),
        "medianWaferSystemResidenceMeanSeconds": _percentile(
            succeeded_values("waferSystemResidenceMeanSeconds"), 0.5,
        ),
        "medianWaferSystemResidenceCv": _percentile(
            succeeded_values("waferSystemResidenceCv"), 0.5,
        ),
        "medianLoadLockWafersPerCycle": _percentile(
            succeeded_values("loadLockWafersPerCycle"), 0.5,
        ),
        "medianLoadLockFullCycleRatio": _percentile(
            succeeded_values("loadLockFullCycleRatio"), 0.5,
        ),
        "medianLoadLockEmptyCycleRatio": _percentile(
            succeeded_values("loadLockEmptyCycleRatio"), 0.5,
        ),
        "bottleneckFrequencies": frequencies,
        "windowMethodCounts": dict(window_method_counts),
    }
