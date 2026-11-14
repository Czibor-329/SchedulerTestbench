"""WAC 物理校验器升级后的证据重建边界：图不变才可保留原 MILP 区间报告。"""
import hashlib
import json
from pathlib import Path
import shutil

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import revalidate_wac_physical as revalidation
from prototypes.loadlock_research.continuous_vacuum_search import search_phase
from prototypes.loadlock_research.parametric_reference_schedules import DEVICE_PATH, ROUTES, read_timing
from prototypes.loadlock_research.periodic_wac_library import SOURCE_NAMES


@pytest.mark.dataset
@pytest.mark.integration
def test_physical_revalidation_preserves_graph_and_refuses_changed_optimizer(tmp_path, monkeypatch):
    """JSON 整数事件键只改变表示；物理检查可重做，搜索源码变化则不得重新盖章。"""
    if not DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备后运行证据重建验收')
    copied = tmp_path / 'device.json'
    shutil.copyfile(DEVICE_PATH, copied)
    monkeypatch.setattr(revalidation, 'DEVICE_PATH', copied)
    timing, device_hash = read_timing(copied)
    device = json.loads(copied.read_text(encoding='utf-8'))
    result = search_phase(timing, device, ROUTES['single'], 'F', 'LA', {'PM1': 1},
                          split_exchanges=True, free_exchange_choices=True, lock_exchange='place-pick')
    result.update(routeName='single', loadlockPolicy='F', firstLock='LA', phases={'PM1': 1}, deviceSha256=device_hash)
    names = (*SOURCE_NAMES, 'continuous_vacuum_search', 'optimize_vacuum_order')
    root = Path(__file__).resolve().parents[1]
    result['sourceHashes'] = {f'prototypes/loadlock_research/{name}.py': hashlib.sha256(
        (root / f'prototypes/loadlock_research/{name}.py').read_bytes()).hexdigest() for name in names}
    result['sourceHashes'][revalidation.PHYSICAL_SOURCE] = 'previous-physical-version'
    phase = tmp_path / 'phase.json'
    phase.write_text(json.dumps(result), encoding='utf-8')
    rebuilt = revalidation.revalidate_phase(phase)
    assert rebuilt['physicalRevalidation']['allRecordsRebuilt']
    assert rebuilt['searches'] == result['searches']
    original_records = json.loads(phase.read_text(encoding='utf-8'))['records']
    for key, row in rebuilt['records'].items():
        assert {k: v for k, v in original_records[key].items() if k != 'validation'} == json.loads(json.dumps(
            {k: v for k, v in row.items() if k != 'validation'}))
    result['sourceHashes']['prototypes/loadlock_research/optimize_vacuum_order.py'] = 'changed-search'
    phase.write_text(json.dumps(result), encoding='utf-8')
    with pytest.raises(ValueError, match='不能只重做物理校验'):
        revalidation.revalidate_phase(phase)
