"""选腔研究的正式路线边界、物料轮次和免优化查询契约。"""
from copy import deepcopy
import json
import shutil

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research.chamber_selection_search import (
    selection_routes, selection_tasks, validate_selection, search_selection, assemble_library,
    source_hashes, query_selection,
)
from prototypes.loadlock_research.parametric_reference_schedules import DEVICE_PATH, read_timing


def test_ordered_nonempty_selections_preserve_stage_permissions():
    """包括少用腔室和全腔重排，不允许以重入伪装访问频率或跨工序换腔。"""
    assert {name: len(selection_routes(name)) for name in ('single', 'parallel', 'serial', 'mixed')} == {
        'single': 1, 'parallel': 15, 'serial': 1, 'mixed': 4}
    assert (('PM3', 'PM1'),) in selection_routes('parallel')
    assert (('PM2',), ('PM3',)) in selection_routes('mixed')
    tasks = selection_tasks()
    assert len(tasks) == len({row['id'] for row in tasks}) == 228
    for selected in (((), ('PM3',)), (('PM1', 'PM1'), ('PM3',)), (('PM3',), ('PM1',)), (('PM1',),)):
        with pytest.raises(ValueError, match='非空无重复子集'):
            validate_selection('mixed', selected)
    with pytest.raises(ValueError, match='正整数'):
        selection_tasks(repeats=(True,))


@pytest.mark.dataset
@pytest.mark.integration
def test_selected_chamber_counts_drive_query_and_resume(tmp_path, monkeypatch):
    """双工序混合路线只选 PM2/PM3 后，不能沿用三腔延迟；实际物理查询仍须通过。"""
    if not DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备后运行选腔验收')
    copied = tmp_path / 'device.json'
    shutil.copyfile(DEVICE_PATH, copied)
    timing, device_hash = read_timing(copied)
    device = json.loads(copied.read_text(encoding='utf-8'))
    before = deepcopy(device)
    task = next(row for row in selection_tasks(('mixed',), ('D',))
                if row['selectedRoute'] == [['PM2'], ['PM3']] and row['firstLock'] == 'LA')
    result = search_selection(timing, device, task)
    assert result['status'] == 'domain-certified', result['reason']
    result.update(**task)
    payload = assemble_library([result], device_hash, source_hashes())
    # 合并保留旧域，不能用较短周期的选腔域替换已有两倍周期候选。
    from prototypes.loadlock_research.nonrecurrent_cleaning_search import configuration_tasks, search_configuration
    from prototypes.loadlock_research.nonrecurrent_cleaning_library import ARTIFACT_TYPE, library_source_hashes
    from prototypes.loadlock_research.merge_chamber_libraries import merge_libraries
    from prototypes.loadlock_research.parametric_cycles import active_segment
    from prototypes.loadlock_research.periodic_wac_library import read_curve
    base_task = configuration_tasks(['mixed'], ['D'], (2,))[0]
    base_result = search_configuration(timing, device, base_task)
    base_result.update(**base_task, selectedRoute=[['PM1', 'PM2'], ['PM3']])
    baseline = assemble_library([base_result], device_hash, source_hashes())
    baseline.update(artifactType=ARTIFACT_TYPE, sourceHashes=library_source_hashes())
    for name, data in (('baseline.json', baseline), ('selection.json', payload)):
        (tmp_path / name).write_text(json.dumps(data), encoding='utf-8')
    from prototypes.loadlock_research import merge_chamber_libraries as merger
    with pytest.raises(ValueError, match='完整任务全集'):
        merge_libraries(tmp_path / 'baseline.json', tmp_path / 'selection.json')
    # 物理合并用隔离的一配置域；生产域必须仍拒绝把此夹具当作完整库。
    with monkeypatch.context() as patch:
        patch.setattr(merger, 'configuration_tasks', lambda: [base_task])
        patch.setattr(merger.selection, 'selection_tasks', lambda: [task])
        merged = merge_libraries(tmp_path / 'baseline.json', tmp_path / 'selection.json')
    assert merged['summary']['archiveSummary']['configurations'] == 2
    assert len(merged['scope']['proofArchives']) == 2
    for parameter in (0, 35, 1000):
        expected = min(active_segment(read_curve(data['envelopes'][0]['segments']), parameter).line.value(parameter)
                       for data in (payload, baseline))
        assert active_segment(read_curve(merged['envelopes'][0]['segments']), parameter).line.value(parameter) == expected

    def reject_optimizer(*args, **kwargs):
        """查库和已认证续算不应重新优化。"""
        raise AssertionError('unexpected optimizer')

    from prototypes.loadlock_research import chamber_selection_search, refine_saved_intervals, periodic_wac_library
    monkeypatch.setattr(refine_saved_intervals, 'optimize_vacuum_order', reject_optimizer)
    monkeypatch.setattr(chamber_selection_search, 'certify_product_cycle', reject_optimizer)
    monkeypatch.setattr(chamber_selection_search, 'certified_curve', reject_optimizer)
    monkeypatch.setattr(periodic_wac_library, 'linear_program_period', reject_optimizer)
    assert search_selection(timing, device, task, previous=result)['status'] == 'domain-certified'
    for parameter in (0, '35.25', 1000):
        query = query_selection(payload, timing, device, device_hash, parameter, 'mixed', 'D')
        assert query['selectedRoute'] == [['PM2'], ['PM3']]
        assert query['materialReplay']['passed'] and query['physical']['passed']
        assert query['searchCalls'] == 0 and not query['readyForDispatch']
        assert query_selection(merged, timing, device, device_hash, parameter, 'mixed', 'D')['physical']['passed']
    assert device == before
    damaged = deepcopy(payload)
    damaged['sourceHashes'] = {}
    with pytest.raises(ValueError, match='指纹'):
        query_selection(damaged, timing, device, device_hash, 0, 'mixed', 'D')
    damaged = deepcopy(payload)
    for row in damaged['rows']:
        row['selectedRoute'] = [['PM3'], ['PM2']]
    with pytest.raises(ValueError, match='非空无重复子集'):
        query_selection(damaged, timing, device, device_hash, 0, 'mixed', 'D')
    damaged = deepcopy(payload)
    for row in damaged['rows']:
        row['selectedRoute'] = [['PM1'], ['PM3']]
    with pytest.raises(ValueError, match='候选动作图不一致'):
        query_selection(damaged, timing, device, device_hash, 0, 'mixed', 'D')
    with pytest.raises(ValueError, match='非负'):
        query_selection(payload, timing, device, device_hash, -1, 'mixed', 'D')
