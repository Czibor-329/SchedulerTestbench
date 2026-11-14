"""周期 WAC 零计数启动的跨工序守恒及有限前缀计数方案。

使用最小合成设备建立实际 WAC 动作图；只验证计数准入，不冒充物理启动验收。
"""
from collections import Counter
from copy import deepcopy
from dataclasses import asdict

import pytest

from app.backend.theory_capacity.input_model import DeviceDurations
import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research.periodic_wac_model import periodic_wac_model
from prototypes.loadlock_research.wac_startup_reachability import required_prefix_counts
from tests.support.capacity_problem_builders import cycle_problem


@pytest.mark.parametrize('route,phases,expected,compatible,prefix', [
    ([['PM1']], {'PM1': 1}, {'PM1': 1}, True, 1),
    ([['PM1'], ['PM3']], {'PM1': 1, 'PM3': 1}, {'PM1': 1, 'PM3': 0}, False, None),
    ([['PM1'], ['PM3']], {'PM1': 1, 'PM3': 2}, {'PM1': 1, 'PM3': 1}, True, 1),
    ([['PM1', 'PM2'], ['PM3']], {'PM1': 1, 'PM2': 1, 'PM3': 1},
     {'PM1': 1, 'PM2': 1, 'PM3': 1}, False, None),
    ([['PM1', 'PM2'], ['PM3']], {'PM1': 1, 'PM2': 1, 'PM3': 2},
     {'PM1': 1, 'PM2': 1, 'PM3': 0}, True, 2),
], ids=['single-prefix', 'serial-impossible', 'serial-prefix', 'mixed-impossible', 'mixed-extra-clean'])
def test_wac_startup_conserves_complete_product_counts(route, phases, expected, compatible, prefix):
    """相同初相并不保证多工序可达；允许某工序补 K 次真实加工，不能预置计数。"""
    timing = DeviceDurations(cycle_problem(process_candidates=route, wafer_count=1))
    model, metadata = periodic_wac_model(timing, route, 'F', 0, phases=phases)
    record = dict(actions=[asdict(action) for action in model.actions], metadata=metadata)
    before = deepcopy(record)
    result = required_prefix_counts(record)
    assert record == before
    assert result['requiredCounters'] == expected
    assert result['conservationCompatible'] is compatible
    assert not result['coldStartValidated']
    if compatible:
        assert result['prefixProductCount'] == prefix
        assert len(result['prefixAssignments']) == prefix
        visits = Counter(name for row in result['prefixAssignments'] for name in row)
        for stage, chambers in enumerate(route):
            assert all(row[stage] in chambers for row in result['prefixAssignments'])
            assert sum(visits[name] for name in chambers) == prefix
            assert all(visits[name] % 2 == expected[name] for name in chambers)
    else:
        assert 'prefixAssignments' not in result
    # 整周期重编号不会改变可达性；避免把保存快照的截取位置当作物理初态。
    shifted = deepcopy(record)
    for action in shifted['actions']:
        action['round'] += len(metadata['word'])
    other = required_prefix_counts(shifted)
    assert other['requiredCounters'] == result['requiredCounters']
    assert other['conservationCompatible'] == compatible
    damaged = deepcopy(record)
    event = next(iter(metadata['cleaning_after']))
    damaged['actions'][int(event)]['kind'] = 'swap'
    with pytest.raises(ValueError, match='独立取片'):
        required_prefix_counts(damaged)
