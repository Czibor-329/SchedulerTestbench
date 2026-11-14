"""周期访问配额筛选：严格改善、WAC 计数闭合与连续区间端点的独立枚举对照。"""
from fractions import Fraction as F

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import unequal_frequency_screen as screen


def brute_allocations(count, parameter, upper, overheads, quantum):
    """穷举三腔整数分配，直接比较占用；不调用被测配额或取整实现。"""
    result = []
    for first in range(0, count + 1, quantum):
        for second in range(0, count - first + 1, quantum):
            third = count - first - second
            visits = [first, second, third]
            if all(n * (parameter + b) < count * upper for n, b in zip(visits, overheads)):
                result.append(visits)
    return result


def region_contains(region, parameter):
    """按输出协议解释开闭端点，不从中点或四舍五入推断区间归属。"""
    left = F(region['start'])
    right = None if region['end'] is None else F(region['end'])
    return (parameter > left or parameter == left and region['startIncluded']) and (
        right is None or parameter < right or parameter == right and region['endIncluded'])


@pytest.mark.parametrize('quantum', [1, 2])
def test_frequency_quotas_match_independent_integer_allocations(quantum):
    """精确等号不能通过，WAC 必须逐腔闭合而非只要求总片数为偶数。"""
    overheads = [F(8), F(5), F(2)]
    for count in range(quantum, 13, quantum):
        for parameter in (F(0), F(5, 3), F(10), F(100)):
            upper = (parameter + 8) / 3
            expected = brute_allocations(count, parameter, upper, overheads, quantum)
            quotas = screen.visit_quotas(count, parameter, upper, overheads, quantum)
            actual = screen.allocation_from_quotas(quotas, count)
            assert (actual is not None) == bool(expected)
            if actual is not None:
                assert actual in expected
    # q=3 且每腔完全相同时，等频分配只达到原值，不能算严格改善。
    assert sum(screen.visit_quotas(3, 0, 2, [F(6)] * 3)) < 3


@pytest.mark.parametrize('quantum,count', [(1, 4), (1, 7), (2, 8), (2, 12)])
def test_frequency_regions_cover_continuous_formula_changes_and_strict_endpoints(quantum, count):
    """独立整数枚举核对所有解析断点及其两侧，包括候选公式切换与无穷尾段。"""
    segments = [dict(start='0', end='22', slope='0', intercept='10'),
                dict(start='22', end=None, slope='1/3', intercept='8/3')]
    overheads = [F(8), F(5), F(2)]
    regions = screen.feasible_regions(segments, count, overheads, quantum)
    points = {F(0), F(22), F(10000)}
    for row in regions:
        for boundary in (row['start'], row['end']):
            if boundary is not None:
                value = F(boundary)
                points.update((value, value + F(1, 10000), max(F(0), value-F(1, 10000))))
        middle = F(row['start'])+1 if row['end'] is None else (F(row['start'])+F(row['end']))/2
        upper = max(F(10), (middle + 8) / 3)
        assert row['interiorAllocation'] in brute_allocations(count, middle, upper, overheads, quantum)
    for parameter in points:
        expected = brute_allocations(count, parameter, max(F(10), (parameter+8)/3), overheads, quantum)
        assert any(region_contains(row, parameter) for row in regions) == bool(expected)
    simple = screen.feasible_regions([dict(start='0', end=None, slope='1/3', intercept='8/3')], 4, overheads)
    assert any(region_contains(row, F(10)-F(1, 1000)) for row in simple)
    assert not any(region_contains(row, F(10)) for row in simple)


def test_frequency_minimum_period_respects_lock_parity_wac_counts_and_search_limit():
    """真实计时对应的长加工筛选需要数百片周期；预算不足必须返回未找到。"""
    overheads = [F('15.56'), F('13.03'), F('14.84')]
    first = screen.minimum_period(F(200), F('215.56')/3, overheads, policy='F')
    alternate = screen.minimum_period(F(200), F('215.56')/3, overheads, policy='R')
    assert first['minimumNotExcluded'] == 169 and first['allocation'] == [56, 57, 56]
    assert alternate['minimumNotExcluded'] == 172
    tail = screen.minimum_period(F(1000), F('1015.56')/3, overheads, policy='D')
    assert tail['minimumNotExcluded'] == 802 and tail['allocation'] == [267, 268, 267]
    limited = screen.minimum_period(F(1000), F('1015.56')/3, overheads, policy='X', maximum=24)
    assert limited['minimumNotExcluded'] is None and limited['excludedThrough'] == 24
    wac = screen.minimum_period(F(1000), F('1071.64')/3,
        [F('71.64'), F('68.965'), F('70.925')], policy='D', quantum=2)
    assert wac['minimumNotExcluded'] == 1604 and wac['allocation'] == [534, 536, 534]
    assert not wac['physicalFeasibilityProved']
    with pytest.raises(ValueError, match='闭合'):
        screen.visit_quotas(3, 0, 10, overheads, quantum=2)
