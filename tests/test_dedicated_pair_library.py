"""双片证书库的免优化冷启动排程与证据拒绝契约。

真实设备和路线读取后复制到临时目录，研究 builder 仅访问隔离副本。
验证标准 MoveList、加工拐点和有限批次边界，不以代数通过代替实际物理校验。
"""
from copy import deepcopy
from fractions import Fraction
import json
import shutil

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import dedicated_pair_library as library
from prototypes.loadlock_research import atomic_pair_library
from prototypes.loadlock_research import pipelined_pair_library
from prototypes.loadlock_research import search_dedicated_machine as machine_research
from prototypes.loadlock_research import parametric_certificates as certificates
from prototypes.loadlock_research.event_model import EventModel


@pytest.mark.dataset
@pytest.mark.integration
@pytest.mark.parametrize('library_module,breakpoints,expected_period', [
    pytest.param(library, ['0', '1667/100', '937/20'], '68.49', id='grouped-lock-access'),
    pytest.param(atomic_pair_library, ['0', '1867/100', '3251/100'], '76.66', id='individual-lock-access'),
    pytest.param(pipelined_pair_library, ['0', '7051/100', '717/10', '1944/25', '2437/25'], '205.47', id='three-chamber-pipeline')])
def test_pair_certificate_query_generates_cold_start_without_optimization(tmp_path, monkeypatch, library_module, breakpoints, expected_period):
    """保存证书后跨拐点输出合法 MoveList；版本、图和证书损坏必须拒绝。"""
    library = library_module
    if not library.DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备及 R-096 路线后运行双片库验收')
    device = tmp_path / 'device.json'
    shutil.copyfile(library.DEVICE_PATH, device)
    overview = machine_research.get_workspace_device_overview(machine_research.DEVICE_ID)
    overview_path = tmp_path / 'overview.json'
    overview_path.write_text(json.dumps(overview), encoding='utf-8')
    monkeypatch.setattr(library, 'DEVICE_PATH', device)
    monkeypatch.setattr(machine_research, 'get_workspace_device_overview',
                        lambda _: json.loads(overview_path.read_bytes()))
    payload = library.build_library()
    assert payload['summary'] == dict(candidates=36, envelopeSegments=len(breakpoints), physicalProbes=3 * len(breakpoints))
    assert [segment['start'] for segment in payload['envelopes'][0]['segments']] == breakpoints

    def reject_search(*args, **kwargs):
        """已经保存相位证书，在线路径不能重新优化或搜索可行相位。"""
        raise AssertionError('查询触发优化或相位搜索')

    for module, names in ((library, ('certified_curve',)),
                          (certificates, ('certified_curve', 'separate_at_parameter', 'relax_constraints')),
                          (library.pair, ('linear_program_period',)),
                          (EventModel, ('solve', 'offsets', 'evidence'))):
        for name in names:
            monkeypatch.setattr(module, name, reject_search)
    probes = {'0', '15', '35', '1000'} | {str(Fraction(value) + delta) for value in breakpoints[1:]
                                                     for delta in (-Fraction(1, 10000), Fraction(0), Fraction(1, 10000))}
    for process in probes:
        result = library.query_library(payload, process, count=24)
        assert result['physical']['passed'] and result['physical']['coldStart']
        assert result['searchCalls'] == 0 and not result['readyForDispatch']
        assert result['finiteBatchMakespan'] > 24 * result['secondsPerProduct']
        assert result['MoveList'] and result['input']['update']
        if library is atomic_pair_library:
            assert result['physical']['atomicLockAccess']
            assert all(len(move['MatIDList']) == 1 for move in result['MoveList']
                       if move['MoveType'] in (library.pair.PICK_MOVE, library.pair.PLACE_MOVE))
        if process == '15':
            assert Fraction(result['periodSeconds']) == Fraction(expected_period)
    small = library.query_library(payload, '15', count=2)
    assert small['waferCount'] == 2 and small['physical']['passed']
    if library is pipelined_pair_library:
        # 六片超周期存在 0、2、4 三种偶数余数，补齐尾段加工下的四片排空边界。
        partial = library.query_library(payload, '1000', count=4)
        assert partial['waferCount'] == 4 and partial['physical']['passed']
    from prototypes.loadlock_research.validate_library_queries import validate_queries
    timing, device_hash = library.read_timing(device)
    checked = validate_queries(payload, timing, json.loads(device.read_bytes()), device_hash)
    assert checked['passed'] == checked['queries'] == 4 * len(breakpoints) + 1 and checked['optimizerCalls'] == 0
    for count in (0, 1, 3, 26):
        with pytest.raises(ValueError):
            library.query_library(payload, '15', count=count)
    with pytest.raises(ValueError, match='非负'):
        library.query_library(payload, '-1')

    candidate = library.query_library(payload, '15')['candidate']
    for field, value, expected in (('deviceSha256', 'wrong', '设备或源码'),
                                    ('scope', dict(payload['scope'], cleaning='WacClean'), '动作域')):
        damaged = deepcopy(payload)
        damaged[field] = value
        with pytest.raises(ValueError, match=expected):
            library.query_library(damaged, '15')
    damaged = deepcopy(payload)
    selected = next(row for row in damaged['rows'] if row['id'] == candidate)
    selected['edges'][0]['constant'] = '0'
    with pytest.raises(ValueError, match='当前骨架不一致'):
        library.query_library(damaged, '15')
    damaged = deepcopy(payload)
    selected = next(row for row in damaged['rows'] if row['id'] == candidate)
    selected['graphCertificate']['vertices'][0]['period'] = '0'
    with pytest.raises(ValueError):
        library.query_library(damaged, '15')
    assert json.loads(overview_path.read_bytes()) == overview
