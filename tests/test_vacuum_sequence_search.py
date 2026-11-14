"""真空次序搜索的离散定义域与连续区间优化测试。

用完整小图枚举作为独立基准，重点覆盖区间内部改进、持片容量与有限域边界。
真实设备仅用于标记的集成测试，复制后读取。
"""
from fractions import Fraction
from copy import deepcopy
import json
import shutil

import pytest

from app.backend.theory_capacity.input_model import DeviceDurations
import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research.parametric_reference_schedules import ROUTES, DEVICE_PATH, read_timing
from prototypes.loadlock_research.periodic_wac_model import periodic_wac_model, affine_wac_edges
from prototypes.loadlock_research.vacuum_sequence_orders import VacuumSequenceOrders, reorder_vacuum
from prototypes.loadlock_research.optimize_vacuum_order import optimize_vacuum_order
from prototypes.loadlock_research.parametric_certificates import certified_curve
from prototypes.loadlock_research.parametric_cycles import Line, active_segment
from prototypes.loadlock_research.verification import replay_witness
from tests.support.capacity_problem_builders import cycle_problem


def test_order_domain_preserves_two_hands_fifo_and_exact_adjacency():
    """完整枚举同时验证物料回放；用于 MILP 剪枝的邻接不能少于任一合法路径。"""
    timing = DeviceDurations(cycle_problem(process_candidates=[['PM1']], wafer_count=1))
    model, metadata = periodic_wac_model(timing, ROUTES['single'], 'D', 0, phases={'PM1': 2})
    domain = VacuumSequenceOrders(model, metadata, [1])
    sequences = list(domain.sequences())
    assert domain.count() == len(sequences) == 20
    assert len(list(domain.sequences(limit=3))) == 3
    expected_arcs = set()
    indices = {event: index for index, event in enumerate(domain.events)}
    for sequence in sequences:
        path = [len(sequence), *[indices[event] for event in sequence], len(sequence) + 1]
        expected_arcs.update(zip(path, path[1:]))
        actual, witness = reorder_vacuum(model, metadata, [1], sequence)
        curve, _ = certified_curve(len(actual.actions), affine_wac_edges(actual))
        witness['graph'] = actual.evidence(float(curve[0].line.value(0)) + 1e-6)
        assert replay_witness(witness, [1])['passed']
    assert set(map(tuple, domain.path_structure()['arcs'])) == expected_arcs
    with pytest.raises(ValueError, match='物料、槽位或 FIFO'):
        domain.check_sequence(tuple(reversed(domain.events)))


def test_interval_milp_finds_improvement_between_endpoints_against_full_enumeration():
    """两端不能代表区间：完整二十次序的最深改进在 p=1，需作为变量搜出。"""
    pytest.importorskip('gurobipy', reason='安装并配置 Gurobi 后运行离线 MILP 复核')
    timing = DeviceDurations(cycle_problem(process_candidates=[['PM1']], wafer_count=1))
    model, metadata = periodic_wac_model(timing, ROUTES['single'], 'D', 0, phases={'PM1': 2})
    domain = VacuumSequenceOrders(model, metadata, [1])
    comparison = Line(Fraction(1), Fraction(129))
    enumerated = []
    for sequence in domain.sequences():
        actual, _ = reorder_vacuum(model, metadata, [1], sequence)
        curve, _ = certified_curve(len(actual.actions), affine_wac_edges(actual))
        points = {Fraction(0), Fraction(20), *(s.start for s in curve if 0 <= s.start <= 20)}
        enumerated.extend((active_segment(curve, p).line.value(p) - comparison.value(p), p) for p in points)
    exact_value, exact_parameter = min(enumerated)
    assert (exact_value, exact_parameter) == (Fraction(-1), Fraction(1))
    result = optimize_vacuum_order(model, metadata, [1], parameter_interval=(0, 20), comparison_line=comparison)
    assert result['solvedToOptimality']
    assert result['lowerBound'] == pytest.approx(float(exact_value), abs=2e-5)
    assert result['objectiveValue'] == pytest.approx(float(exact_value), abs=2e-5)
    assert result['processSeconds'] == pytest.approx(float(exact_parameter), abs=2e-5)
    domain.check_sequence(result['vacuumSequence'])


@pytest.mark.dataset
@pytest.mark.integration
def test_free_order_improves_wac_and_retains_full_counter_validation(tmp_path, monkeypatch):
    """清洁期间离站必须形成经标准校验的改进曲线，而非只缩短数学图的周期。"""
    if not DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备主数据后运行自由次序验收')
    copied = tmp_path / 'device.json'
    shutil.copyfile(DEVICE_PATH, copied)
    timing, _ = read_timing(copied)
    device = json.loads(copied.read_text(encoding='utf-8'))
    from prototypes.loadlock_research.continuous_vacuum_search import search_phase, verify_phase_coverage
    route = ROUTES['parallel']
    phases = dict.fromkeys(route[0], 1)
    result = search_phase(timing, device, route, 'D', 'LA', phases)
    assert result['status'] == 'domain-certified', result['reason']
    assert len(result['records']) > 1
    assert all(check['physical']['wacCounters']['closed'] for row in result['records'].values()
               for check in row['validation'])
    assert not result['fullSchedulingSpaceCertified']
    assert result['proofIntervals']
    model, metadata = periodic_wac_model(timing, route, 'D', 0, phases=phases)
    from prototypes.loadlock_research import refine_saved_intervals as refinement

    def reject_repeated_search(*args, **kwargs):
        """已覆盖区间只能审计，不应重复优化。"""
        raise AssertionError('complete interval evidence must be reused')

    monkeypatch.setattr(refinement, 'optimize_vacuum_order', reject_repeated_search)
    reused = refinement.refine_saved_phase(model, metadata, [3], result, 30)
    assert reused['refinementOutcome'] == 'closed' and reused['searches'] == result['searches']
    for corruption in ('missing-interval', 'open-bound', 'infeasible-status', 'different-choice-domain'):
        corrupted = deepcopy(result)
        if corruption == 'missing-interval':
            corrupted['proofIntervals'] = []
        else:
            for proof in corrupted['proofIntervals']:
                report = corrupted['searches'][proof['searchIndex']]
                if corruption == 'open-bound':
                    report['lowerBound'] = -1
                elif corruption == 'infeasible-status':
                    report.update(status=3, hasCandidate=False, lowerBound=float('inf'))
                else:
                    report['freeExchangeChoices'] = True
        with pytest.raises(ValueError, match='缺少下界证明|下界报告未闭合'):
            verify_phase_coverage(model, metadata, [3], corrupted)
        if corruption != 'missing-interval':
            with pytest.raises(ValueError, match='下界报告未闭合'):
                refinement.refine_saved_phase(model, metadata, [3], corrupted, 30)
    for objective, expected in ((0, 'open-bound'), (-1, 'new-candidate')):
        missing = deepcopy(result)
        missing['proofIntervals'] = []

        def unresolved_bound(*args, **kwargs):
            """模拟未闭合界或新改进；二者都不能把旧候选库标为已证明。"""
            return dict(status=9, hasCandidate=True, lowerBound=-1, objectiveValue=objective)

        monkeypatch.setattr(refinement, 'optimize_vacuum_order', unresolved_bound)
        incomplete = refinement.refine_saved_phase(model, metadata, [3], missing, 30)
        assert incomplete['status'] == 'incomplete' and incomplete['refinementOutcome'] == expected
        assert incomplete['records'] == result['records']
    # 续算保留旧区间证据；新图通过认证加入后，再统一审计下包络及全部覆盖。
    seeded = deepcopy(result)
    name = next(key for key in seeded['records'] if key != 'reference')
    added = seeded['records'].pop(name)
    sequence = added['metadata']['vacuum_sequence']
    seeded.update(status='incomplete', refinementOutcome='new-candidate')
    seeded['searches'].append(dict(vacuumSequence=sequence))
    monkeypatch.setattr(refinement, 'optimize_vacuum_order', reject_repeated_search)

    def restore_certified_candidate(actual_sequence):
        """用本场景已通过物理认证的图检查续算插入契约。"""
        assert actual_sequence == sequence
        return deepcopy(added)

    continued = refinement.continue_saved_phase(model, metadata, [3], seeded, 30, restore_certified_candidate)
    assert continued['refinementOutcome'] == 'closed' and continued['records'] == result['records']
    seeded['records'][name] = added
    repeated = refinement.continue_saved_phase(model, metadata, [3], seeded, 30, reject_repeated_search)
    assert repeated['status'] == 'incomplete' and repeated['refinementOutcome'] == 'repeated-candidate'
