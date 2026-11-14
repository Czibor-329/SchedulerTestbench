"""连续参数事件图的精确拐点、候选切换与不完备搜索拒绝契约。

使用最小有理数图，不依赖真实数据、Machine 或外部优化器。
物理 MoveList 验证归属独立研究入口，不由代数测试替代。
"""
from fractions import Fraction as Q
from copy import deepcopy
import random

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research.parametric_cycles import (
    AffineEdge, Line, active_segment, cycle_lines, lower_envelope, upper_envelope,
)
from prototypes.loadlock_research.parametric_certificates import certified_curve, verify_curve_certificate, instantiate_offsets


def test_divide_merge_envelope_matches_pairwise_intersections_exactly():
    """分治结果逐字段等于全交点法，包括尾段并列、极窄区间和关键边身份。"""
    from prototypes.loadlock_research.parametric_envelope_merge import lower_envelope as merged_envelope
    from prototypes.loadlock_research.parametric_cycles import Segment
    generator = random.Random(11837)
    for _ in range(40):
        curves = {f'candidate-{index}': upper_envelope([
            Line(Q(generator.randrange(8), generator.randrange(1, 5)), Q(generator.randrange(100), 10), (edge,))
            for edge in range(5)]) for index in range(7)}
        curves['duplicate'] = deepcopy(curves['candidate-0'])
        assert merged_envelope(curves) == lower_envelope(curves)
        assert merged_envelope(dict(reversed(tuple(curves.items())))) == lower_envelope(curves)
    curves = {'a': [Segment(Q(0), Q(1, 10**9), Line(Q(0), Q(1), (1,))),
                    Segment(Q(1, 10**9), None, Line(Q(10**9), Q(0), (2,)))],
              'b': [Segment(Q(0), None, Line(Q(0), Q(2), (3,)))]}
    assert merged_envelope(curves) == lower_envelope(curves)
    for malformed in ({}, {'a': []}, {'a': [Segment(Q(1), None, Line(Q(0), Q(1)))]}):
        with pytest.raises(ValueError):
            merged_envelope(malformed)


def test_query_index_retains_every_selected_graph_and_rejects_broken_references():
    """精简只能移走未选中候选和离线检查报告，不能丢失曲线边界、证书或改变原库。"""
    from prototypes.loadlock_research.build_query_index import build_query_index
    from prototypes.loadlock_research.periodic_wac_library import FREE_EXCHANGE_ARTIFACT_TYPE
    payload = dict(schemaVersion=1, artifactType=FREE_EXCHANGE_ARTIFACT_TYPE, deviceSha256='device',
                   sourceHashes={}, scope={'readyForDispatch': False},
                   rows=[dict(id='selected', graphCertificate={'keep': True}, validation=['offline']),
                         dict(id='unused', graphCertificate={})],
                   envelopes=[dict(segments=[dict(start='0', end=None, candidate='selected')])])
    original = deepcopy(payload)
    result = build_query_index(payload, 'full.json', 'archive-hash')
    assert result['rows'] == [dict(id='selected', graphCertificate={'keep': True})]
    assert result['envelopes'] == payload['envelopes'] and payload == original
    assert not result['scope']['readyForDispatch'] and result['scope']['proofArchive']['sha256'] == 'archive-hash'
    for corrupted in ([payload['rows'][1]], payload['rows'] + [payload['rows'][0]]):
        with pytest.raises(ValueError, match='重复或区间引用缺失'):
            build_query_index(dict(payload, rows=corrupted), 'full.json', 'archive-hash')


def test_bottleneck_report_distinguishes_coupled_chain_from_constant_lock_bound():
    """零斜率可能来自锁与机器手的耦合；仅候选换名不能制造产能拐点。"""
    from prototypes.loadlock_research.analyze_library_bottlenecks import analyze_segment, analyze_library
    edges = [dict(source=0, target=1, constant='8', coefficient='0', shift=0, label='station:LA'),
             dict(source=1, target=0, constant='4', coefficient='0', shift=1, label='robot:VTR')]
    record = dict(id='first', edges=edges, productCount=2)
    segment = dict(start='0', end='10', slope='0', intercept='6', criticalEdges=[0, 1], candidate='first')
    second = dict(segment, start='10', end=None, candidate='second')
    payload = dict(rows=[record, dict(record, id='second')], envelopes=[dict(routeName='single',
                   loadlockPolicy='F', segments=[segment, second])])
    result = analyze_library(payload)['groups'][0]
    assert result['capacityBreakpoints'] == [] and result['candidateOnlySwitches'] == ['10']
    assert result['intervals'][0]['criticalChain']['kind'] == 'coupled-resource-chain'
    assert result['intervals'][0]['criticalChain']['constraintLabels'] == ['robot:VTR', 'station:LA']
    with pytest.raises(ValueError, match='公式不一致'):
        analyze_segment(record, dict(segment, intercept='7'))
    with pytest.raises(ValueError, match='闭环'):
        analyze_segment(record, dict(segment, criticalEdges=[0]))


def test_parallel_edges_keep_process_and_robot_bottlenecks():
    """平行资源边不能覆盖彼此；交接闭环产生精确的 17/3 秒转换点。"""
    edges = [AffineEdge(0, 1, Q(10), Q(0), 0, 'lock'),
             AffineEdge(0, 1, Q(3, 2), Q(3, 2), 0, 'process'),
             AffineEdge(1, 0, Q(2), Q(0), 1, 'robot')]
    lines, count = cycle_lines(2, edges)
    curve = upper_envelope(lines)
    assert count == 2
    assert [(row.start, row.end) for row in curve] == [(Q(0), Q(17, 3)), (Q(17, 3), None)]
    assert active_segment(curve, Q(0)).line.value(Q(0)) == 12
    assert active_segment(curve, Q(10)).line.value(Q(10)) == Q(37, 2)
    assert curve[1].line.edges == (1, 2)


def test_lower_envelope_finds_interior_winner_without_grid():
    """两端同一候选获胜时，内部仍可能存在另一个序列的最优区间。"""
    first = upper_envelope([Line(Q(1), Q(5))])
    second = upper_envelope([Line(Q(0), Q(9)), Line(Q(2), Q(0))])
    result = lower_envelope({'A': first, 'B': second})
    assert [(row.start, row.end, row.candidate) for row in result] == [
        (Q(0), Q(4), 'A'), (Q(4), Q(9, 2), 'B'),
        (Q(9, 2), Q(5), 'B'), (Q(5), None, 'A')]
    for parameter in [Q(0), Q(4), Q(17, 4), Q(9, 2), Q(19, 4), Q(5), Q(1000)]:
        assert active_segment(result, parameter).line.value(parameter) == min(
            active_segment(curve, parameter).line.value(parameter) for curve in [first, second])


@pytest.mark.parametrize('coefficient,constant', [(Q(0), Q(1)), (Q(1), Q(0))])
def test_positive_zero_shift_cycle_rejects_whole_domain(coefficient, constant):
    """零跨期正环不能伪装成有限周期；仅 p=0 可行也不算覆盖整个非负轴。"""
    with pytest.raises(ValueError, match='零跨期正环'):
        cycle_lines(1, [AffineEdge(0, 0, constant, coefficient, 0)])


def test_cycle_budget_never_returns_partial_optimum():
    """枚举预算耗尽须抛错，不能把前缀环集包装成完整周期函数。"""
    with pytest.raises(RuntimeError, match='预算耗尽'):
        cycle_lines(1, [AffineEdge(0, 0, Q(1), Q(0), 1)], maximum_cycles=0)


def test_dominated_lines_and_negative_crossings_do_not_create_intervals():
    """同斜率弱约束及负参数交点不应引入虚假的正参数区间。"""
    curve = upper_envelope([Line(Q(0), Q(1)), Line(Q(1), Q(2)), Line(Q(1), Q(1))])
    assert len(curve) == 1
    assert curve[0].start == 0 and curve[0].end is None
    assert curve[0].line == Line(Q(1), Q(2))


def test_separation_matches_complete_cycles_on_deterministic_graphs():
    """与独立全环枚举逐段比较，防止漏掉狭窄中间最优链或平行边。"""
    generator = random.Random(20261110)
    for _ in range(24):
        node_count = 5
        edges = [AffineEdge(index, (index + 1) % node_count, Q(generator.randint(1, 25), 5),
                            Q(generator.randint(0, 3), 2), int(index == node_count - 1))
                 for index in range(node_count)]
        for _ in range(7):
            source, target = generator.randrange(node_count), generator.randrange(node_count)
            edges.append(AffineEdge(source, target, Q(generator.randint(1, 20), 5),
                                    Q(generator.randrange(3)), int(target <= source)))
        reference = upper_envelope(cycle_lines(node_count, edges)[0])
        curve, certificate = certified_curve(node_count, edges)
        assert [(s.start, s.end, s.line.slope, s.line.intercept) for s in curve] == [
            (s.start, s.end, s.line.slope, s.line.intercept) for s in reference]
        assert verify_curve_certificate(node_count, edges, curve, certificate)


@pytest.mark.parametrize('corruption', ['vertex', 'derivative', 'cycle'])
def test_full_domain_certificate_rejects_corruption(corruption):
    """独立检查端点、无穷尾段和限制环，不能以少数采样点代替连续域证明。"""
    edges = [AffineEdge(0, 1, Q(10), Q(0), 0), AffineEdge(0, 1, Q(1), Q(2), 0),
             AffineEdge(1, 0, Q(2), Q(0), 1)]
    curve, certificate = certified_curve(2, edges)
    certificate = deepcopy(certificate)
    if corruption == 'vertex':
        certificate['vertices'][0]['offsets'] = ['0', '0']
    elif corruption == 'derivative':
        certificate['tailOffsetSlopes'] = ['0', '0']
    else:
        from dataclasses import replace
        curve[0] = replace(curve[0], line=Line(curve[0].line.slope, curve[0].line.intercept, (0,)))
    with pytest.raises(ValueError):
        verify_curve_certificate(2, edges, curve, certificate)


def test_large_graph_certificate_does_not_require_enumerating_all_cycles():
    """四十节点的稠密前向图具有指数路径数，仍应返回可直接核对的证书。"""
    count = 40
    edges = [AffineEdge(source, target, Q(target - source), Q(int(source % 5 == 0)), 0)
             for source in range(count) for target in range(source + 1, min(count, source + 5))]
    edges.append(AffineEdge(count - 1, 0, Q(1), Q(0), 1))
    curve, certificate = certified_curve(count, edges)
    assert verify_curve_certificate(count, edges, curve, certificate)
    assert certificate['cycleSeparations'] < count


def test_reference_lock_policy_tracks_same_wafer_across_pipeline():
    """R/X 必须按同一片入锁与出锁判断，串行的奇数流水线延迟会改变同轮关系。"""
    from prototypes.loadlock_research.parametric_reference_schedules import ROUTES, reference_word
    for route in ROUTES.values():
        latency = sum(map(len, route)) + 1
        for policy in ('F', 'R', 'X', 'D'):
            for first in ('LA', 'LB'):
                word = reference_word(route, policy, first)
                for index, (entry, exit_lock, kind) in enumerate(word):
                    original = word[(index - latency) % len(word)][0]
                    if policy in ('F', 'R'):
                        assert original == exit_lock
                    else:
                        assert original != exit_lock
                    assert (kind == 'S') == (entry == exit_lock)


def test_query_interpolates_exact_phases_without_optimization(monkeypatch):
    """离线证书导出的区间内与尾段时刻直接满足全部边，不允许查询时再次搜索。"""
    from prototypes.loadlock_research import parametric_certificates as module
    edges = [AffineEdge(0, 1, Q(10), Q(0), 0), AffineEdge(0, 1, Q(1), Q(2), 0),
             AffineEdge(1, 0, Q(2), Q(0), 1)]
    curve, certificate = certified_curve(2, edges)

    def reject_search(*args, **kwargs):
        """使查询路径中的任何优化调用成为可见失败。"""
        raise AssertionError('query must not optimize')

    monkeypatch.setattr(module, 'relax_constraints', reject_search)
    monkeypatch.setattr(module, 'separate_at_parameter', reject_search)
    for parameter in [Q(0), Q(1, 1000), Q(9, 2), Q(19, 4), Q(1000)]:
        period, offsets = instantiate_offsets(curve, certificate, parameter)
        assert period == max(Q(12), 2 * parameter + 3)
        assert all(offsets[e.target] - offsets[e.source] >= e.constant + e.coefficient * parameter - e.shift * period
                   for e in edges)
