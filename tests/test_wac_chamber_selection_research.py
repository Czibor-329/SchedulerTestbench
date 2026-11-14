"""WAC 选腔的逐腔相位、真实计数闭合与免优化查询契约。"""
from copy import deepcopy
import json
import shutil

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import wac_chamber_selection as selection
from prototypes.loadlock_research.parametric_reference_schedules import DEVICE_PATH, read_timing
from prototypes.loadlock_research.validate_library_queries import validate_queries


def test_selected_wac_phases_cover_exactly_used_chambers():
    """全部有序子集都有且仅有入选腔相位，不能继承未入选腔的计数。"""
    tasks = selection.phase_selection_tasks()
    assert len(tasks) == len({row['id'] for row in tasks}) == 1224
    for row in tasks:
        assert set(row['phases']) == {name for node in row['selectedRoute'] for name in node}
        assert set(row['phases'].values()) <= {1, 2}
    subset = [row for row in tasks if row['selectedRoute'] == [['PM2']] and row['loadlockPolicy'] == 'D' and row['firstLock'] == 'LA']
    assert {tuple(row['phases'].items()) for row in subset} == {(('PM2', 1),), (('PM2', 2),)}


@pytest.mark.dataset
@pytest.mark.integration
def test_wac_subset_query_closes_counts_and_rejects_mismatched_route(tmp_path, monkeypatch):
    """正式并行路线只选 PM2，超周期按一个 PM 重算，查询仍验证实际 WAC 义务。"""
    if not DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备后运行 WAC 选腔验收')
    copied = tmp_path / 'device.json'
    shutil.copyfile(DEVICE_PATH, copied)
    timing, device_hash = read_timing(copied)
    device = json.loads(copied.read_bytes())
    before = deepcopy(device)
    task = next(row for row in selection.phase_selection_tasks(('parallel',), ('D',))
                if row['selectedRoute'] == [['PM2']] and row['firstLock'] == 'LA' and row['phases'] == {'PM2': 1})
    result = selection.search_selection(timing, device, task)
    assert result['status'] == 'domain-certified', result['reason']
    result.update(**task)
    payload = selection.assemble_library([result], device_hash, selection.source_hashes())
    from prototypes.loadlock_research.compile_wac_selections import compile_checkpoints
    checkpoints = tmp_path / 'checkpoints'
    checkpoints.mkdir()
    saved = dict(result, sourceHashes=selection.source_hashes(), deviceSha256=device_hash)
    (checkpoints / 'phase.json').write_text(json.dumps(saved), encoding='utf-8')
    snapshot = compile_checkpoints([checkpoints], device_hash)
    assert snapshot['scope']['searchInProgress'] and snapshot['scope']['plannedConfigurations'] == 1224
    assert snapshot['envelopes'] == payload['envelopes']
    from prototypes.loadlock_research import wac_selection_bounds as bound_analysis
    snapshot_path = tmp_path / 'snapshot.json'
    snapshot_path.write_text(json.dumps(snapshot), encoding='utf-8')
    with monkeypatch.context() as patch:
        patch.setattr(bound_analysis, 'DEVICE_PATH', copied)
        bounds_report = bound_analysis.analyze_snapshot(snapshot_path)
    assert not bounds_report['completeTaskCoverage']
    assert len(bounds_report['missingConfigurations']) == 1223
    assert not bounds_report['groups'][0]['completeTaskCoverage']
    lower_tail = bounds_report['groups'][0]['lowerSegments'][-1]
    upper_tail = bounds_report['groups'][0]['upperSegments'][-1]
    assert (lower_tail['slope'], lower_tail['intercept']) == (upper_tail['slope'], upper_tail['intercept'])
    with pytest.raises(ValueError, match='全部已认证'):
        compile_checkpoints([checkpoints], device_hash, complete=True)
    # 在隔离的一配置发布域中损坏下界报告，完成标签不能绕过重建审计。
    from prototypes.loadlock_research import compile_wac_selections as compiler
    with monkeypatch.context() as patch:
        patch.setattr(compiler.selection, 'phase_selection_tasks', lambda: [task])
        complete = compile_checkpoints([checkpoints], device_hash, complete=True)
        assert not complete['scope']['searchInProgress']
        damaged_certificate = deepcopy(saved)
        damaged_certificate['definedSequenceCount'] += 1
        (checkpoints / 'phase.json').write_text(json.dumps(damaged_certificate), encoding='utf-8')
        with pytest.raises(ValueError, match='定义域大小'):
            compile_checkpoints([checkpoints], device_hash, complete=True)
        (checkpoints / 'phase.json').write_text(json.dumps(saved), encoding='utf-8')
    from prototypes.loadlock_research.refine_wac_selections import pending_configurations
    pending_dir, closed_dir = tmp_path / 'pending', tmp_path / 'closed'
    pending_dir.mkdir()
    closed_dir.mkdir()
    filename = task['id'].replace(':', '-') + '.json'
    (pending_dir / filename).write_text(json.dumps(dict(saved, status='incomplete')), encoding='utf-8')
    (closed_dir / filename).write_text(json.dumps(saved), encoding='utf-8')
    pending, observed = pending_configurations([pending_dir], device_hash)
    assert len(pending) == observed['pendingConfigurations'] == 1
    assert pending[0][0] == task and pending[0][1].name == filename
    pending, observed = pending_configurations([pending_dir, closed_dir], device_hash)
    assert not pending and observed['alreadyCertified'] == 1
    damaged_source = dict(saved, deviceSha256='different-device')
    (closed_dir / filename).write_text(json.dumps(damaged_source), encoding='utf-8')
    with pytest.raises(ValueError, match='来源或任务不匹配'):
        pending_configurations([pending_dir, closed_dir], device_hash)
    # 用实际单腔旧域检查 WAC 合并，证明阶段完成标签不能只看汇总数字。
    from prototypes.loadlock_research.merge_chamber_libraries import merge_libraries
    from prototypes.loadlock_research.periodic_wac_library import FREE_EXCHANGE_ARTIFACT_TYPE
    base_task = next(row for row in selection.phase_selection_tasks(('single',), ('D',))
                     if row['firstLock'] == 'LA' and row['phases'] == {'PM1': 1})
    base_result = selection.search_selection(timing, device, base_task)
    from prototypes.loadlock_research.continuous_search_batch import phase_tasks
    archive_task = next(row for row in phase_tasks(('single',), ('D',), True)
                        if row['firstLock'] == 'LA' and row['phases'] == {'PM1': 1})
    base_result.update(**archive_task, selectedRoute=base_task['selectedRoute'])
    baseline = selection.assemble_library([base_result], device_hash, selection.source_hashes())
    baseline['artifactType'] = FREE_EXCHANGE_ARTIFACT_TYPE
    baseline['phaseSearches'] = baseline.pop('configurationSearches')
    baseline['summary']['phases'] = baseline['summary'].pop('configurations')
    for name, data in (('baseline.json', baseline), ('selection.json', payload)):
        (tmp_path / name).write_text(json.dumps(data), encoding='utf-8')
    from prototypes.loadlock_research import merge_chamber_libraries as merger
    with pytest.raises(ValueError, match='完整任务全集'):
        merge_libraries(tmp_path / 'baseline.json', tmp_path / 'selection.json', recurrent_cleaning=True)
    with monkeypatch.context() as patch:
        patch.setattr(merger, 'phase_tasks', lambda **kwargs: [archive_task])
        patch.setattr(merger.wac_selection, 'phase_selection_tasks', lambda: [task])
        merged = merge_libraries(tmp_path / 'baseline.json', tmp_path / 'selection.json', recurrent_cleaning=True)
        for damage in ('duplicate', 'phase', 'in-progress'):
            damaged_archive = deepcopy(payload)
            if damage == 'duplicate':
                damaged_archive['configurationSearches'] *= 2
                damaged_archive['summary'].update(configurations=2, certified=2)
            elif damage == 'phase':
                damaged_archive['configurationSearches'][0]['phases']['PM2'] = 2
            else:
                damaged_archive['scope']['searchInProgress'] = True
            (tmp_path / 'damaged.json').write_text(json.dumps(damaged_archive), encoding='utf-8')
            with pytest.raises(ValueError, match='完整任务全集'):
                merge_libraries(tmp_path / 'baseline.json', tmp_path / 'damaged.json', recurrent_cleaning=True)
    assert merged['summary']['archiveSummary']['configurations'] == 2
    assert merged['artifactType'] == selection.ARTIFACT_TYPE
    assert selection.query_selection(merged, timing, device, device_hash, 35, 'single', 'D')['physical']['wacCounters']['closed']
    damaged_archive = deepcopy(payload)
    damaged_archive['configurationSearches'][0]['status'] = 'incomplete'
    (tmp_path / 'incomplete.json').write_text(json.dumps(damaged_archive), encoding='utf-8')
    with pytest.raises(ValueError, match='全部限定配置已认证'):
        with monkeypatch.context() as patch:
            patch.setattr(merger, 'phase_tasks', lambda **kwargs: [archive_task])
            merge_libraries(tmp_path / 'baseline.json', tmp_path / 'incomplete.json', recurrent_cleaning=True)

    def reject_optimizer(*args, **kwargs):
        """完成配置的审计和已保存图查询不能再次搜索。"""
        raise AssertionError('unexpected optimizer')

    monkeypatch.setattr(selection, 'search_phase', reject_optimizer)
    monkeypatch.setattr(selection, 'continue_saved_phase', reject_optimizer)
    assert selection.search_selection(timing, device, task, previous=result)['status'] == 'domain-certified'
    checked = validate_queries(payload, timing, device, device_hash)
    assert checked['queries'] == checked['passed'] and checked['optimizerCalls'] == 0
    query = selection.query_selection(payload, timing, device, device_hash, 35, 'parallel', 'D')
    assert query['selectedRoute'] == [['PM2']] and query['physical']['wacCounters']['closed']
    assert query['searchCalls'] == 0 and not query['readyForDispatch']
    assert device == before
    for selected in ([['PM1']], [['PM2', 'PM3']]):
        damaged = deepcopy(payload)
        for row in damaged['rows']:
            row['selectedRoute'] = selected
        with pytest.raises(ValueError, match='清洁路线不一致'):
            selection.query_selection(damaged, timing, device, device_hash, 35, 'parallel', 'D')
    damaged = deepcopy(result)
    damaged['phases'] = {'PM2': 2}
    with pytest.raises(ValueError, match='续算任务不一致'):
        selection.search_selection(timing, device, task, previous=damaged)
