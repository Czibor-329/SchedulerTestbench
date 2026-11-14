"""无周期清洁研究的动作空间、连续搜索和免优化器查询契约。

小图独立枚举取放实现；真实设备仅复制到隔离目录后验证标准动作和查询。
"""
from copy import deepcopy
from fractions import Fraction
from itertools import combinations
import json
import shutil

import pytest

from app.backend.theory_capacity.input_model import DeviceDurations
from tests.support.capacity_problem_builders import cycle_problem
import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research.nonrecurrent_cleaning_library import (
    product_cycle_model, certify_product_cycle, library_source_hashes, ARTIFACT_TYPE, query_product_cycle,
)
from prototypes.loadlock_research.nonrecurrent_cleaning_search import configuration_tasks, search_configuration
from prototypes.loadlock_research.parametric_reference_schedules import ROUTES, DEVICE_PATH, read_timing
from prototypes.loadlock_research.periodic_wac_model import periodic_wac_model, affine_wac_edges
from prototypes.loadlock_research.exchange_action_model import adjacent_exchange_picks, count_exchange_plans
from prototypes.loadlock_research.vacuum_sequence_orders import VacuumSequenceOrders, reorder_vacuum
from prototypes.loadlock_research.parametric_certificates import certified_curve
from prototypes.loadlock_research.parametric_cycles import Line, active_segment, lower_envelope, serialize_segment
from prototypes.loadlock_research.periodic_wac_library import read_curve
from prototypes.loadlock_research.optimize_vacuum_order import optimize_vacuum_order
from prototypes.loadlock_research.validate_library_queries import validate_queries
from prototypes.loadlock_research.physical_cycle_windows import rotate_product_witness, validate_product_cycle_windows
from prototypes.loadlock_research.periodic_wac_library import instantiate_wac
from prototypes.loadlock_research.physical_witness import validate_physical_witness
from prototypes.loadlock_research.verification import replay_witness


@pytest.mark.parametrize('policy,repeat', [('F', 1), ('F', 2), ('D', 1), ('D', 2)])
def test_product_interval_search_matches_independent_complete_enumeration(policy, repeat):
    """全部取放次序及合并子集给出独立区间最优值，覆盖较长周期和两个锁访问形态。"""
    timing = DeviceDurations(cycle_problem(process_candidates=[['PM1']], wafer_count=1))
    model, metadata = product_cycle_model(timing, ROUTES['single'], policy, 'LA', repeat)
    assert not metadata['cleaning_after'] and 'cleaning_config' not in metadata
    domain = VacuumSequenceOrders(model, metadata, [1])
    best, plans = None, 0
    comparison = Line(Fraction(1), Fraction(150))
    for sequence in domain.sequences():
        possible = adjacent_exchange_picks(metadata, sequence)
        for size in range(len(possible) + 1):
            for merged in combinations(possible, size):
                plans += 1
                actual, _ = reorder_vacuum(model, metadata, [1], sequence, merged_exchange_picks=merged)
                curve, _ = certified_curve(len(actual.actions), affine_wac_edges(actual))
                points = {Fraction(0), Fraction(50), *(s.start for s in curve if s.start <= 50)}
                value = min(active_segment(curve, p).line.value(p) - comparison.value(p) for p in points)
                best = value if best is None else min(best, value)
    assert plans == count_exchange_plans(domain)
    result = optimize_vacuum_order(model, metadata, [1], parameter_interval=(0, 50),
                                   comparison_line=comparison, free_exchange_choices=True)
    assert result['solvedToOptimality']
    assert result['objectiveValue'] == pytest.approx(float(best), abs=2e-5)
    assert result['lowerBound'] == pytest.approx(float(best), abs=2e-5)
    # 零秒 WAC 仍有独立义务；不能作为本模块的候选输入。
    wac, wac_metadata = periodic_wac_model(timing, ROUTES['single'], policy, 0, clean_seconds=0)
    with pytest.raises(ValueError, match='清洁义务'):
        certify_product_cycle(wac, wac_metadata, [1], {}, timing, wac_metadata['vacuum_sequence'], [])


@pytest.mark.dataset
@pytest.mark.integration
def test_real_product_cycle_query_resume_and_invalid_boundary(tmp_path, monkeypatch):
    """真实单腔跨锁搜索可查询且不冒充清洁完成；已认证续算和查询不能再次调用优化器。"""
    if not DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备主数据后运行产品周期验收')
    copied = tmp_path / 'device.json'
    shutil.copyfile(DEVICE_PATH, copied)
    timing, device_hash = read_timing(copied)
    device = json.loads(copied.read_text(encoding='utf-8'))
    task = configuration_tasks(['single'], ['X'], (1,))[0]
    result = search_configuration(timing, device, task)
    assert result['status'] == 'domain-certified', result['reason']
    assert len(result['records']) > 1
    result.update(**task)
    rows = [dict(id=key, routeName='single', loadlockPolicy='X', **record) for key, record in result['records'].items()]
    curves = {row['id']: read_curve(row['secondsPerProductCurve']) for row in rows}
    payload = dict(schemaVersion=1, artifactType=ARTIFACT_TYPE, deviceSha256=device_hash,
                   sourceHashes=library_source_hashes(), rows=rows, envelopes=[dict(routeName='single', loadlockPolicy='X',
                       segments=list(map(serialize_segment, lower_envelope(curves))))])

    def reject_optimizer(*args, **kwargs):
        """已完成配置只允许审计；重复求解会使测试失败。"""
        raise AssertionError('unexpected optimizer')

    from prototypes.loadlock_research import refine_saved_intervals
    monkeypatch.setattr(refine_saved_intervals, 'optimize_vacuum_order', reject_optimizer)
    assert search_configuration(timing, device, task, previous=result)['status'] == 'domain-certified'
    report = validate_queries(payload, timing, device, device_hash)
    assert report['queries'] == report['passed'] and report['optimizerCalls'] == 0
    query = query_product_cycle(payload, timing, device, device_hash, 0, 'single', 'X')
    assert not query['readyForDispatch'] and not query['boundaryCleaningValidated']
    assert query['physical']['wacCounters'] is None
    damaged = deepcopy(payload)
    for record in damaged['rows']:
        record['metadata']['cleaning_config'] = {'job': 'forged'}
    with pytest.raises(ValueError, match='混入清洁'):
        query_product_cycle(damaged, timing, device, device_hash, 0, 'single', 'X')
    with pytest.raises(ValueError, match='非负'):
        query_product_cycle(payload, timing, device, device_hash, -1, 'single', 'X')


@pytest.mark.dataset
@pytest.mark.integration
def test_long_product_period_preserves_real_slots_and_covers_every_dependency(tmp_path):
    """12 片周期不能把两周期塞入 25 槽；旋转切口必须覆盖跨期边并保持物料和计时等价。"""
    if not DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备后运行长周期窗口验收')
    copied = tmp_path / 'device.json'
    shutil.copyfile(DEVICE_PATH, copied)
    timing, _ = read_timing(copied)
    device = json.loads(copied.read_text(encoding='utf-8'))
    before = deepcopy(device)
    model, metadata = product_cycle_model(timing, ROUTES['parallel'], 'R', 'LA', 2)
    record = certify_product_cycle(model, metadata, [3], device, timing, metadata['vacuum_sequence'],
                                    adjacent_exchange_picks(metadata, metadata['vacuum_sequence']))
    witness = instantiate_wac(record, Fraction(35))
    with pytest.raises(ValueError, match='超过真实 LP1 槽数'):
        validate_physical_witness(witness, device, timing, repetitions=2)
    checked = validate_product_cycle_windows(witness, device, timing)
    coverage = checked['windowCoverage']
    assert coverage['mode'] == 'rotated-periods' and coverage['windows'] >= 2
    assert set().union(*(set(item['coveredEdges']) for item in coverage['checks'])) == set(range(len(witness['graph']['edges'])))
    for item in coverage['checks']:
        rotated, shifts = rotate_product_witness(witness, item['cutSeconds'])
        assert shifts == item['eventCycleShifts']
        assert replay_witness(rotated, [3])['passed']
        original, changed = witness['graph'], rotated['graph']
        for edge, new_edge in zip(original['edges'], changed['edges']):
            source, target, delay, shift = edge
            old_slack = original['offsets'][target] - original['offsets'][source] + shift * original['period_seconds'] - delay
            new_slack = changed['offsets'][target] - changed['offsets'][source] + new_edge[3] * changed['period_seconds'] - delay
            assert old_slack == pytest.approx(new_slack, abs=1e-9)
        assert len(item['physical']['initial_locations']['LP1']) <= 25
    assert device == before
    broken = deepcopy(witness)
    source, target, delay, _ = broken['graph']['edges'][0]
    broken['graph']['edges'][0] = source, target, delay, 3
    with pytest.raises(ValueError, match='跨越多个完整周期'):
        validate_product_cycle_windows(broken, device, timing)
