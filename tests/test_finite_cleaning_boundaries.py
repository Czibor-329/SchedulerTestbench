"""有限清洁边界的完整输入、反例校验与稳态指标保持契约。

真实 PSEV300 数据复制到临时目录后使用；不读取历史研究结果作为单元夹具。
"""
from copy import deepcopy
import json
import shutil

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import finite_cleaning_boundaries as boundaries
from prototypes.loadlock_research import pipelined_pair_library as library
from prototypes.loadlock_research import search_dedicated_machine as machine_research
from prototypes.loadlock_research import parametric_certificates as certificates
from prototypes.loadlock_research.event_model import EventModel


@pytest.mark.dataset
@pytest.mark.integration
def test_finite_cleaning_preserves_steady_curve_and_validates_full_input(tmp_path, monkeypatch):
    """零加工、短批次、流水中段和尾段均需清洁；缺失动作及不支持的输入不能伪装通过。"""
    if not library.DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备及 R-096 路线后运行有限清洁边界验收')
    device_path = tmp_path / 'device.json'
    shutil.copyfile(library.DEVICE_PATH, device_path)
    overview = machine_research.get_workspace_device_overview(machine_research.DEVICE_ID)
    overview_path = tmp_path / 'overview.json'
    overview_path.write_text(json.dumps(overview), encoding='utf-8')
    monkeypatch.setattr(library, 'DEVICE_PATH', device_path)
    monkeypatch.setattr(machine_research, 'get_workspace_device_overview',
                        lambda _: json.loads(overview_path.read_bytes()))
    payload = library.build_library()

    def reject_search(*args, **kwargs):
        """边界接续必须只构造和校验动作，不能隐藏在线优化。"""
        raise AssertionError('有限边界调用了搜索或优化')

    for module, names in ((library, ('certified_curve',)),
                          (certificates, ('certified_curve', 'separate_at_parameter', 'relax_constraints')),
                          (library.pair, ('linear_program_period',)),
                          (EventModel, ('solve', 'offsets', 'evidence'))):
        for name in names:
            monkeypatch.setattr(module, name, reject_search)
    for process, count in [('0', 2), ('75', 24), ('1000', 4)]:
        witness = library.query_library(payload, process, count=count)
        before = deepcopy(witness)
        for cleaning in boundaries.CLEANING_TYPES:
            for seconds in (0, 110):
                result = boundaries.attach_finite_cleaning(witness, cleaning, seconds,
                    empty_seconds=0 if seconds == 0 else 20)
                boundary = result['finiteCleaningBoundary']
                assert result['physical']['boundaryObligationsValidated']
                assert result['physical']['completeRuntimeInput']
                assert not result['readyForDispatch'] and boundary['optimizationCalls'] == 0
                assert result['scope']['cleaning'] == cleaning
                assert all(result[key] == witness[key] for key in
                           ('secondsPerProduct', 'periodSeconds', 'wph', 'waferCount'))
                extra = boundary.get('prefixSeconds', seconds)
                assert result['finiteBatchMakespan'] == pytest.approx(witness['finiteBatchMakespan'] + extra)
                assert len(boundary['chambers']) == min(count, 3)
                moves = result['MoveList']
                clean_moves = [move for move in moves if move['MoveType'] == boundaries.PROCESS_MOVE and move.get('CleanTaskName')]
                assert {move['ModuleName'] for move in clean_moves} == set(boundary['chambers'])
                assert all(move['EndTime'] - move['StartTime'] == pytest.approx(
                    boundary.get('emptySeconds', seconds) if move['CleanTaskName'] == 'WacClean' else seconds) for move in clean_moves)
                # 每一腔都独立有义务；不只验证“全部删除”的单个首错。
                for clean_move in clean_moves:
                    missing_one = [move for move in moves if move['MoveID'] != clean_move['MoveID']]
                    issues = boundaries._validate_complete_input(result['input']['device'], result['input']['update'], missing_one)
                    assert issues
                    if cleaning in ('PreClean', 'PostClean'):
                        assert any(boundary['omissionError'] in issue for issue in issues), issues
                if cleaning.startswith('Dummy'):
                    info = result['DummyReturnInfo']
                    assert len(info) == 1
                    material_id, trips = next(iter(info.items()))
                    assert len(trips) == 2 * len(boundary['chambers'])
                    assert all('_StepIDMap' not in trip for trip in trips)
                    returns = [move for move in moves if move['MoveType'] == boundaries.PLACE_MOVE
                               and move.get('DestStationList') == ['DummyPort']]
                    assert len(returns) == len(trips)
                    assert all(move['MatIDList'] == [int(material_id)] and move['DestSlotList'] == [1]
                               for move in returns)
                    assert boundary['restoredProductStartState']
                with pytest.raises(ValueError, match='重复'):
                    boundaries.attach_finite_cleaning(result, cleaning, seconds)
        assert witness == before
    for seconds in (-1, float('inf'), float('nan'), True, None):
        with pytest.raises(ValueError, match='有限非负'):
            boundaries.attach_finite_cleaning(witness, 'PreClean', seconds)
    with pytest.raises(ValueError, match='仅支持'):
        boundaries.attach_finite_cleaning(witness, 'WacClean', 110)
    for count in (0, 1.5, True):
        with pytest.raises(ValueError, match='正整数'):
            boundaries.attach_finite_cleaning(witness, 'DummyClean', 110, dummy_visits=count)
    damaged = deepcopy(witness)
    damaged['physical']['coldStart'] = False
    with pytest.raises(ValueError, match='冷启动'):
        boundaries.attach_finite_cleaning(damaged, 'PreClean', 110)
    damaged = deepcopy(witness)
    damaged['input']['update']['ProcessJobs'][0]['OriginRoute']['PrePJob'] = {'PM1': []}
    with pytest.raises(ValueError, match='已含清洁'):
        boundaries.attach_finite_cleaning(damaged, 'PreClean', 110)
    damaged = deepcopy(witness)
    unprocessed = deepcopy(damaged['input']['update']['Materials'][-1])
    unprocessed.update(ID=999, SlotID=5)
    damaged['input']['update']['Materials'].append(unprocessed)
    damaged['input']['update']['ProcessJobs'][0]['MatList'].append(999)
    with pytest.raises(ValueError, match='未实际处理'):
        boundaries.attach_finite_cleaning(damaged, 'PreClean', 110)
    assert json.loads(overview_path.read_bytes()) == overview
