"""可选交换研究的动作合并、空腔边界和连续区间求解契约。

小图完整枚举验证条件 Swap 的 MILP；真实设备仅在隔离集成验收中读取。
"""
from copy import deepcopy
from fractions import Fraction
from itertools import combinations
import json
import shutil
import sys

import pytest

from app.backend.theory_capacity.input_model import DeviceDurations
import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research.parametric_reference_schedules import ROUTES, DEVICE_PATH, read_timing
from prototypes.loadlock_research.periodic_wac_model import periodic_wac_model, affine_wac_edges
from prototypes.loadlock_research.exchange_action_model import expand_exchanges, collapse_adjacent_exchanges, vacuum_resource_edges, adjacent_exchange_picks, count_exchange_plans
from prototypes.loadlock_research.vacuum_sequence_orders import VacuumSequenceOrders, reorder_vacuum
from prototypes.loadlock_research.optimize_vacuum_order import optimize_vacuum_order
from prototypes.loadlock_research.parametric_certificates import certified_curve
from prototypes.loadlock_research.parametric_cycles import Line, active_segment
from tests.support.capacity_problem_builders import cycle_problem


@pytest.mark.parametrize('policy,mode,expected_count', [('F', 'place-pick', 18), ('D', 'swap', 34)])
@pytest.mark.parametrize('free_choices', [False, True], ids=['adjacent-forced-swap', 'free-merge-choice'])
def test_optional_exchange_interval_milp_matches_every_small_graph(policy, mode, expected_count, free_choices):
    """独立枚举合并/分离次序，核对 MILP 条件边与公共资源下界没有漏算门或清洁。"""
    timing = DeviceDurations(cycle_problem(process_candidates=[['PM1']], wafer_count=1))
    model, metadata = periodic_wac_model(timing, ROUTES['single'], policy, 0,
                                        phases={'PM1': 2}, lock_exchange=mode)
    model, metadata = expand_exchanges(model, metadata)
    domain = VacuumSequenceOrders(model, metadata, [1])
    assert domain.count() == expected_count
    lower, _ = certified_curve(len(model.actions), vacuum_resource_edges(model, metadata))
    comparison = Line(Fraction(1), Fraction(150))
    minimum, action_counts, plan_count = None, set(), 0
    for sequence in domain.sequences():
        eligible = adjacent_exchange_picks(metadata, sequence)
        selections = [subset for size in range(len(eligible) + 1) for subset in combinations(eligible, size)] if free_choices else [None]
        for merged in selections:
            plan_count += 1
            actual, converted = reorder_vacuum(model, metadata, [1], sequence, merged_exchange_picks=merged)
            action_counts.add(len(actual.actions))
            assert len(converted['cleaning_after']) == len(metadata['cleaning_after'])
            curve, _ = certified_curve(len(actual.actions), affine_wac_edges(actual))
            points = {Fraction(0), Fraction(50), *(s.start for s in curve if 0 <= s.start <= 50),
                      *(s.start for s in lower if 0 <= s.start <= 50)}
            for parameter in points:
                period = active_segment(curve, parameter).line.value(parameter)
                assert active_segment(lower, parameter).line.value(parameter) <= period
                value = period - comparison.value(parameter)
                minimum = value if minimum is None else min(minimum, value)
    assert plan_count == (count_exchange_plans(domain) if free_choices else domain.count())
    assert len(action_counts) > 1
    result = optimize_vacuum_order(model, metadata, [1], parameter_interval=(0, 50), comparison_line=comparison,
                                   free_exchange_choices=free_choices)
    assert result['solvedToOptimality']
    assert result['objectiveValue'] == pytest.approx(float(minimum), abs=2e-5)
    assert result['lowerBound'] == pytest.approx(float(minimum), abs=2e-5)


def test_adjacent_separate_actions_can_beat_swap_for_the_same_order():
    """较长的 Swap 目标准备可超过独立关开门；132/98 秒反例防止恢复无依据的支配剪枝。"""
    problem = cycle_problem(process_candidates=[['PM1', 'PM2']], wafer_count=1)
    for station in ('PM1', 'PM2'):
        problem.chambers[station].pick_prepare_time['VTR'] = 20
    for station in ('LA', 'LB'):
        problem.chambers[station].pump_time = problem.chambers[station].vent_time = 0
    model, metadata = periodic_wac_model(DeviceDurations(problem), [['PM1', 'PM2']], 'D', 0, clean_seconds=10)
    model, metadata = expand_exchanges(model, metadata)
    periods = []
    from prototypes.loadlock_research.verification import replay_witness
    for choices in (None, []):
        actual, converted = reorder_vacuum(model, metadata, [2], metadata['vacuum_sequence'], merged_exchange_picks=choices)
        curve, _ = certified_curve(len(actual.actions), affine_wac_edges(actual))
        period = active_segment(curve, 0).line.value(0)
        periods.append(period)
        converted['graph'] = actual.evidence(float(period) + 1e-6)
        assert replay_witness(converted, [2])['passed']
    assert periods == [132, 98]
    optimum = optimize_vacuum_order(model, metadata, [2], free_exchange_choices=True)
    # 16 次基础取放各 2 秒，循环中的 16 次转位各 3 秒；合并不会消除内部转位。
    # 达到 80 秒机器人工作量下界，独立证明收紧后的条件边没有截掉该最优解。
    assert optimum['solvedToOptimality'] and optimum['periodSeconds'] == pytest.approx(80)
    with pytest.raises(ValueError, match='已授权且相邻'):
        reorder_vacuum(model, metadata, [2], metadata['vacuum_sequence'], merged_exchange_picks=[-1])


def test_wac_pick_place_never_collapses_even_with_forged_optional_metadata():
    """零或正清洁的边界都必须独立输出，JSON 字符串事件键不能绕过拒绝。"""
    timing = DeviceDurations(cycle_problem(process_candidates=[['PM1']], wafer_count=1))
    model, metadata = periodic_wac_model(timing, ROUTES['single'], 'D', 0)
    pick = next(iter(metadata['cleaning_after']))
    metadata = deepcopy(metadata)
    metadata['cleaning_after'] = {str(key): value for key, value in metadata['cleaning_after'].items()}
    metadata['optional_exchanges'] = [dict(pick=pick, place=pick + 1)]
    with pytest.raises(ValueError, match='清洁边界'):
        collapse_adjacent_exchanges(model, metadata)


@pytest.mark.dataset
@pytest.mark.integration
def test_real_wac_preparation_and_place_first_lock_search(tmp_path):
    """拆出 Pick 后不继承 Swap 的额外开门边；先放后取扩展须保持标准物理校验。"""
    if not DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备主数据后运行可选交换验收')
    copied = tmp_path / 'device.json'
    shutil.copyfile(DEVICE_PATH, copied)
    timing, _ = read_timing(copied)
    device = json.loads(copied.read_text(encoding='utf-8'))
    model, metadata = periodic_wac_model(timing, ROUTES['single'], 'F', 0, phases={'PM1': 1})
    normalized, _ = reorder_vacuum(model, metadata, [1], metadata['vacuum_sequence'])
    curves = [certified_curve(len(value.actions), affine_wac_edges(value))[0] for value in (model, normalized)]
    assert [(s.start, s.end, s.line.slope, s.line.intercept) for s in curves[0]] == [
        (s.start, s.end, s.line.slope, s.line.intercept) for s in curves[1]]
    assert not any(label.startswith('prepare:') and model.actions[target].kind == 'pick'
                   for (_, target, _, _), label in zip(model.edges, model.labels))
    from prototypes.loadlock_research.continuous_vacuum_search import search_phase
    result = search_phase(timing, device, ROUTES['single'], 'F', 'LA', {'PM1': 1},
                          split_exchanges=True, lock_exchange='place-pick')
    assert result['status'] == 'domain-certified', result['reason']
    assert result['definedSequenceCount'] > 1
    assert all(check['physical']['passed'] and check['physical']['wacCounters']['closed']
               for row in result['records'].values() for check in row['validation'])
    # 旧图证书只作为不可信种子附带数据；自由选择域必须按次序重新建图认证。
    seeds = deepcopy(result['records'])
    for record in seeds.values():
        record.update(edges=[], graphCertificate={})
    free = search_phase(timing, device, ROUTES['single'], 'F', 'LA', {'PM1': 1},
                        split_exchanges=True, lock_exchange='place-pick', free_exchange_choices=True, seed_records=seeds)
    assert free['status'] == 'domain-certified' and free['definedPlanCount'] > free['definedSequenceCount']
    assert all('mergedExchangePicks' in record for record in free['records'].values())
    from prototypes.loadlock_research.continuous_vacuum_search import verify_phase_coverage
    expanded, expanded_metadata = periodic_wac_model(timing, ROUTES['single'], 'F', 0, phases={'PM1': 1},
                                                     lock_exchange='place-pick')
    expanded, expanded_metadata = expand_exchanges(expanded, expanded_metadata)
    corrupted = deepcopy(free)
    corrupted['definedPlanCount'] = corrupted['definedSequenceCount']
    with pytest.raises(ValueError, match='定义域大小不匹配'):
        verify_phase_coverage(expanded, expanded_metadata, [1], corrupted)
    corrupted = deepcopy(free)
    del corrupted['records']['reference']['mergedExchangePicks']
    with pytest.raises(ValueError, match='缺少显式合并选择'):
        verify_phase_coverage(expanded, expanded_metadata, [1], corrupted)


@pytest.mark.dataset
@pytest.mark.integration
def test_resume_reuses_only_audited_matching_phase_evidence(tmp_path, monkeypatch, capsys):
    """续算对已认证配置不再次优化，指纹失配则拒绝；原证据保持可恢复。"""
    if not DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备主数据后运行续算验收')
    copied = tmp_path / 'device.json'
    shutil.copyfile(DEVICE_PATH, copied)
    from prototypes.loadlock_research import continuous_vacuum_search as module
    monkeypatch.setattr(module, 'ROOT', tmp_path)
    monkeypatch.setattr(module, 'DEVICE_PATH', copied)
    # capsys 的文本流不实现 reconfigure；入口只需要正常文本输出。
    monkeypatch.setattr(sys, 'stdout', sys.__stdout__)
    first = tmp_path / '.tmp' / 'first.json'
    monkeypatch.setattr(sys, 'argv', ['search', '--route', 'single', '--policy', 'F', '--output', str(first)])
    module.main()
    original = first.read_bytes()

    def reject_search(*args, **kwargs):
        """如果续算重新优化已认证配置，立即使测试失败。"""
        raise AssertionError('completed phases must be audited and reused')

    monkeypatch.setattr(module, 'search_phase', reject_search)
    second = tmp_path / '.tmp' / 'second.json'
    monkeypatch.setattr(sys, 'argv', ['search', '--route', 'single', '--policy', 'F', '--output', str(second),
                                     '--resume-from', str(first.with_suffix(''))])
    module.main()
    assert json.loads(second.read_text(encoding='utf-8'))['summary']['certified'] == 4
    assert first.read_bytes() == original
    phase_path = next(first.with_suffix('').glob('*.json'))
    corrupted = json.loads(phase_path.read_text(encoding='utf-8'))
    corrupted['deviceSha256'] = 'mismatched-device'
    phase_path.write_text(json.dumps(corrupted), encoding='utf-8')
    third = tmp_path / '.tmp' / 'third.json'
    monkeypatch.setattr(sys, 'argv', ['search', '--route', 'single', '--policy', 'F', '--output', str(third),
                                     '--resume-from', str(first.with_suffix(''))])
    with pytest.raises(ValueError, match='指纹不匹配'):
        module.main()
    assert first.read_bytes() == original and not third.exists()
