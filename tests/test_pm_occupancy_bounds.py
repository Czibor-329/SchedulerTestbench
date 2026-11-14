"""任意分流的 PM 必要下界：清洁摊销、连续不等式和候选证书引用边界。"""
from copy import deepcopy
from fractions import Fraction as F

import pytest

from app.backend.theory_capacity.input_model import CapacityInput, DeviceDurations, RobotTiming, StationTiming
import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import pm_occupancy_bounds as bounds


def pm_timing(swap_turn=0):
    """单槽 PM 的普通占用为 5+换片间隙，独立取放间隙为 3 秒。"""
    chamber = StationTiming('PM1', 'Process', 1, pick_prepare_time={'VTR': 1},
        pick_complete_time={'VTR': 1}, place_prepare_time={'VTR': 2}, place_complete_time={'VTR': 1})
    robot = RobotTiming('VTR', ['PM1'], 2, True, pick_time={'PM1': 1}, place_time={'PM1': 2},
                        transfer_time={('PM1', 'PM1', 1): swap_turn}, strict_timing=True)
    return DeviceDurations(CapacityInput({'PM1': chamber}, {'VTR': robot}, []))


@pytest.mark.parametrize('swap_turn,threshold,clean_seconds,expected', [
    (0, None, 0, F(5)), (0, 2, 10, F(23, 2)), (0, 1, 10, F(18)),
    (0, 2, 0, F(13, 2)), (10, None, 0, F(8)), (10, 2, 10, F(13)),
])
def test_pm_occupancy_counts_only_unavoidable_exchange_and_cleaning(swap_turn, threshold, clean_seconds, expected):
    """WAC 必须补上关门再开门；更慢的 Swap 不能成为任意动作域的必要开销。"""
    result = bounds.chamber_occupancy(pm_timing(swap_turn), ['PM1'], threshold=threshold, clean_seconds=clean_seconds)
    assert F(result['PM1']['overheadPerProduct']) == expected


def test_pm_occupancy_parallel_bound_allows_unequal_assignment():
    """两个不同服务开销的 PM 按容量相加，等频轮转的最慢腔除以二不是全局界。"""
    numerator, denominator = bounds.stage_polynomials([F(2), F(8)])
    assert numerator == [16, 10, 1] and denominator == [10, 2]
    for parameter in (F(0), F(7, 3), F(1000)):
        actual = sum(value * parameter ** i for i, value in enumerate(numerator)) / sum(
            value * parameter ** i for i, value in enumerate(denominator))
        expected = 1 / (1 / (parameter + 2) + 1 / (parameter + 8))
        assert actual == expected < (parameter + 8) / 2
    with pytest.raises(ValueError):
        bounds.stage_polynomials([F(0)])


def test_pm_occupancy_certificate_rejects_interior_and_infinite_tail_violations():
    """两端为正但内部为负的多项式不能过关；也不能用有限尾点替代无穷域。"""
    for coefficients, start, end in (([F(3, 16), -1, 1], 0, 1), ([100, -1], 0, None)):
        with pytest.raises(ValueError, match='整个区间'):
            bounds.nonnegative_certificate(coefficients, start, end)
    assert bounds.nonnegative_certificate([-1, 1], 1, None)['coefficients'] == ['0', '1']
    assert bounds.nonnegative_certificate([0, 0], 0, 10)['identicallyZero']


def group_and_records(route='single'):
    """只构造比较层协议：候选在 p≤3 为 5，之后为 p+2；不是物理见证。"""
    parts = [dict(start='0', end='3', slope='0', intercept='5', criticalEdges=[], candidate='candidate'),
             dict(start='3', end=None, slope='1', intercept='2', criticalEdges=[], candidate='candidate')]
    group = dict(routeName=route, loadlockPolicy='D', segments=parts)
    records = {'candidate': dict(routeName=route, loadlockPolicy='D', productCount=1, periodCurve=deepcopy(parts))}
    return group, records


def test_pm_occupancy_equality_uses_whole_intervals_and_preserves_proof_level():
    """相等尾段可以明确保存，但没有连续物理证书时不得声称全局已证明。"""
    group, records = group_and_records()
    result = bounds.compare_group(group, records, {'PM1': {'overheadPerProduct': '2'}})
    assert result['boundEqualityIntervals'] == [dict(start='3', end=None)]
    assert result['tailGapAsymptote'] == dict(slope='0', intercept='0')
    assert not result['globalOptimalityProved'] and not result['continuousPhysicalDomainProved']
    forged = deepcopy(group)
    forged['segments'][0]['intercept'] = '6'
    with pytest.raises(ValueError, match='已认证周期函数'):
        bounds.compare_group(forged, records, {'PM1': {'overheadPerProduct': '2'}})
    with pytest.raises(ValueError, match='整个区间'):
        bounds.compare_group(group, records, {'PM1': {'overheadPerProduct': '3'}})
    wrong = deepcopy(records)
    wrong['candidate']['loadlockPolicy'] = 'X'
    with pytest.raises(ValueError, match='错配'):
        bounds.compare_group(group, wrong, {'PM1': {'overheadPerProduct': '2'}})


def test_pm_occupancy_unequal_parallel_tail_keeps_positive_relaxation_gap():
    """均匀轮转达到最慢腔/3 时，与不限分流比例的下界仍有正差距。"""
    part = dict(start='0', end=None, slope='1/3', intercept='8/3', criticalEdges=[], candidate='candidate')
    group = dict(routeName='parallel', loadlockPolicy='F', segments=[part])
    records = {'candidate': dict(routeName='parallel', loadlockPolicy='F', productCount=3,
        periodCurve=[dict(part, slope='1', intercept='8')])}
    occupancy = {name: {'overheadPerProduct': value} for name, value in zip(('PM1', 'PM2', 'PM3'), ('2', '5', '8'))}
    result = bounds.compare_group(group, records, occupancy)
    assert result['boundEqualityIntervals'] == []
    assert result['tailGapAsymptote'] == dict(slope='0', intercept='1')
