"""WAC 数值下界的有效区间、容差、报告一致性与无穷参数轴比较。"""
from fractions import Fraction as F

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import wac_selection_bounds as bounds
from prototypes.loadlock_research.parametric_cycles import Line, Segment, active_segment


def report():
    """最小报告：在 [2,4] 内证明 T≥7，已知可行周期 10，数值差目标为零。"""
    return dict(status=9, hasCandidate=True, lowerBound=-3, objectiveValue=0,
        processSeconds=3, periodSeconds=10, objective='period minus comparison line',
        freeExchangeChoices=True, definedSequenceCount=2, parameterInterval=['2', '4'],
        comparisonLine=dict(slope='0', intercept='10'))


def test_interval_bounds_do_not_leak_into_unsearched_domain():
    """有限报告只提高其覆盖段，保留资源尾段；重叠证据取较强界并扣除周期容差。"""
    resource = [Segment(F(0), None, Line(F(1), F(0)))]
    candidate = [Segment(F(0), None, Line(F(1), F(10)))]
    first = report()
    second = dict(first, lowerBound=-1, parameterInterval=['3', '5'], processSeconds=4)
    curve, used = bounds.bounded_lower_curve(resource, [first, second], candidate, 2)
    assert used == [0, 1]
    for parameter, expected in ((0, F(0)), (2, 7 - bounds.TOLERANCE),
                                (3, 9 - bounds.TOLERANCE), (5, F(5)), (100, F(100))):
        assert active_segment(curve, parameter).line.value(parameter) == expected
    assert curve[0].start == 0 and curve[-1].end is None
    assert all(left.end == right.start for left, right in zip(curve, curve[1:]))
    crossed, _ = bounds.bounded_lower_curve(resource,
        [dict(first, parameterInterval=['2', '10'])], candidate, 2)
    assert [part.start for part in crossed] == [0, 2, 7 - bounds.TOLERANCE]
    assert active_segment(crossed, 9).line.value(9) == 9


@pytest.mark.parametrize('change', [
    {'freeExchangeChoices': False}, {'definedSequenceCount': 3},
    {'parameterInterval': ['4', '2']}, {'processSeconds': 6},
    {'lowerBound': 1}, {'periodSeconds': 11},
])
def test_mismatched_solver_reports_are_rejected(change):
    """不能把其它动作域、参数域或内部数值矛盾的报告转换为下界。"""
    base = [Segment(F(0), None, Line(F(0), F(0)))]
    upper = [Segment(F(0), None, Line(F(0), F(10)))]
    with pytest.raises(ValueError):
        bounds.bounded_lower_curve(base, [dict(report(), **change)], upper, 2)


def test_gap_checks_tail_and_rejects_bound_above_feasible_candidate():
    """无穷增长间隙不能用有限端点代替，错误强下界也不能冒充零间隙。"""
    zero = [Segment(F(0), None, Line(F(0), F(0)))]
    growing = [Segment(F(0), None, Line(F(1), F(10)))]
    intervals, maximum = bounds.gap_intervals(zero, growing)
    assert maximum is None and intervals[-1]['end'] is None
    with pytest.raises(ValueError, match='下界超过上界'):
        bounds.gap_intervals(growing, zero)
    low_candidate = [Segment(F(0), None, Line(F(0), F(6)))]
    with pytest.raises(ValueError, match='高于已认证'):
        bounds.bounded_lower_curve(zero, [report()], low_candidate, 2)
    curve, used = bounds.bounded_lower_curve(zero,
        [dict(report(), lowerBound=float('nan')), dict(report(), status=3)], growing, 2)
    assert curve == zero and used == []
