"""真空侧 WAC 受限周期研究的数学证书、物理回放及边界回归。

只使用确定的教学参数，不读取公司数据，不将研究策略最优误判为全局最优。
通过 scripts/run_test_suite.py --suite platform 统一入口执行。
"""
from copy import deepcopy
from fractions import Fraction

import pytest

from app.backend.theory_capacity.vacuum_cleaning_model import (
    Parameters, enumerate_candidates, event_constraints, periodic_word,
    relax_constraints, solve_word,
)
from app.backend.theory_capacity.vacuum_cleaning_validation import validate_witness


@pytest.mark.parametrize("chambers,process", [(1, 0), (2, 20), (3, 60), (3, 120)])
def test_no_cleaning_baseline_matches_closed_form(chambers, process):
    """零秒 WAC 仍存在义务，但原地等待基线回到既定无清洁节拍。"""
    parameters = Parameters(m=chambers, p=process, C=0, K=2)
    result = enumerate_candidates(parameters)
    baseline = next(item for item in result["candidates"] if item["id"] == result["baselineId"])
    assert baseline["secondsPerWafer"] == pytest.approx(max(24, (process+10)/chambers))
    assert baseline["witness"]["cleans"]
    assert all(item["validation"]["valid"] for item in result["candidates"])


def test_early_unload_improves_and_has_exact_cycle_certificate():
    """两腔独立人工轨迹为每114秒2片；临界环必要下界等于可行周期。"""
    parameters = Parameters(m=2, p=0, C=100, K=1)
    result = enumerate_candidates(parameters)
    best = next(item for item in result["candidates"] if item["id"] == result["bestId"])
    assert best["secondsPerWafer"] == 57
    assert result["baselineWph"] == pytest.approx(3600/124)
    assert result["resourceLowerSecondsPerWafer"] == 55
    assert best["suppressedRefills"] == best["refillCount"] == 2
    assert result["scope"]["coldStartReachabilityProved"] is False
    cycle = best["criticalCycle"]
    assert Fraction(sum(edge["lag"] for edge in cycle), sum(edge["periodShift"] for edge in cycle)) == Fraction(*best["periodExact"])
    source = best["sources"][0]
    word, _, _ = periodic_word(parameters, source["phases"], source["delayUnloads"])
    period, _, edges, _, _ = solve_word(parameters, word)
    assert relax_constraints(len(word), edges, period)[0] is not None
    assert relax_constraints(len(word), edges, period-Fraction(1, 1000))[0] is None


@pytest.mark.parametrize("damage,expected", [("clean", "CLEAN_DURATION"), ("fifo", "OUTPUT_FIFO"), ("hands", "ROBOT_HAND_OCCUPIED"), ("process", "PROCESS_DURATION")])
def test_independent_replay_rejects_damaged_witness(damage, expected):
    """主动破坏真实风险，证明回放不是仅信任求解器 success 标志。"""
    parameters = Parameters(m=2, p=20, C=100, K=2)
    result = enumerate_candidates(parameters)
    witness = deepcopy(result["candidates"][0]["witness"])
    if damage == "clean":
        witness["cleans"][0]["end"] += 1
    elif damage == "fifo":
        next(item for item in witness["actions"] if item["kind"] == "place" and item["station"] == "B")["wafer"] += 7
    elif damage == "hands":
        next(item for item in witness["actions"] if item["kind"] == "pick" and item["station"] != "B")["hand"] = 0
    else:
        witness["processes"][0]["end"] += 1
    validation = validate_witness(parameters, witness)
    assert not validation["valid"]
    assert expected in validation["errorCodes"]


def test_zero_travel_and_partial_skip_masks_are_valid():
    """同刻转位及只撤销部分腔补片仍保持双手、FIFO 和计数周期。"""
    parameters = Parameters(m=3, p=20, C=120, K=2, d=0)
    result = enumerate_candidates(parameters, delays=[1], skip_masks=[1, 3, 7])
    assert result["enumeration"]["skipMasks"] == [1, 3, 7]
    assert all(item["validation"]["valid"] for item in result["candidates"])
    assert any(item["suppressedRefills"] and item["waitingCleanSwaps"] for item in result["candidates"])


def test_large_threshold_phase_domain_and_state_budget_are_explicit():
    """大 K 是公开列出的有限相位族；预算不足明确拒绝，不静默截断。"""
    result = enumerate_candidates(Parameters(m=2, K=25), delays=[1])
    assert result["enumeration"]["exhaustivePhases"] is False
    assert result["enumeration"]["phases"] == [[0, 0], [0, 8], [0, 16], [0, 24]]
    with pytest.raises(ValueError, match="state_limit"):
        periodic_word(Parameters(), [0, 0, 0], 1, state_limit=1)
    with pytest.raises(ValueError, match="K<=5"):
        enumerate_candidates(Parameters(m=3, K=25), skip_masks=[1, 7])
    with pytest.raises(ValueError, match="0..2m"):
        enumerate_candidates(Parameters(m=3), delays=[7])
    with pytest.raises(ValueError, match="1000"):
        enumerate_candidates(Parameters(m=3, K=25), exhaustive_phases=True)


@pytest.mark.parametrize("values", [{"m": 4}, {"K": 26}, {"a": 0}, {"C": -1}, {"p": 0.5}])
def test_parameters_reject_unsupported_boundaries(values):
    """不允许超研究域的设备数、阈值或隐式时间舍入。"""
    with pytest.raises(ValueError):
        Parameters(**values)
