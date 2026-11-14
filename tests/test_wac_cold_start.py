"""周期 WAC 的真实零计数前缀、有限批量和免搜索启动接口。"""
from copy import deepcopy
from fractions import Fraction
import json
import shutil

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import wac_cold_start as cold
from prototypes.loadlock_research import search_dedicated_machine as machine_research
from prototypes.loadlock_research import parametric_certificates as certificates
from prototypes.loadlock_research.event_model import EventModel
from prototypes.loadlock_research.periodic_wac_library import certify_wac, instantiate_wac, read_curve
from prototypes.loadlock_research.parametric_cycles import active_segment
from prototypes.loadlock_research.finite_cleaning_boundaries import _validate_complete_input


@pytest.mark.dataset
@pytest.mark.integration
@pytest.mark.parametrize('route,policy,phases,prefix', [
    ('single','F',{'PM1':2},0),
    ('parallel','R',{'PM1':1,'PM2':1,'PM3':1},3),
    ('serial','X',{'PM1':1,'PM3':2},1),
    ('mixed','D',{'PM1':1,'PM2':1,'PM3':2},2),
])
def test_wac_cold_start_executes_prefix_and_preserves_finite_boundary(tmp_path, monkeypatch, route, policy, phases, prefix):
    """前缀计入总片数，少片不伪造额外产品；零秒和连续小数仍保留到期清洁。"""
    if not cold.DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备及 R-096 路线后运行 WAC 冷启动验收')
    copied = tmp_path/'device.json'
    shutil.copyfile(cold.DEVICE_PATH, copied)
    timing, _ = cold.read_timing(copied)
    device = json.loads(copied.read_bytes())
    overview = machine_research.get_workspace_device_overview(machine_research.DEVICE_ID)
    snapshot = tmp_path/'overview.json'
    snapshot.write_text(json.dumps(overview),encoding='utf-8')
    monkeypatch.setattr(machine_research,'get_workspace_device_overview',lambda _:json.loads(snapshot.read_bytes()))
    record = certify_wac(timing, device, cold.ROUTES[route], policy, 'LA', phases)
    admission = cold.reachability.required_prefix_counts(record)
    assert admission['prefixProductCount'] == prefix

    def reject(*args,**kwargs):
        """导出阶段不得重新求解周期或相位。"""
        raise AssertionError('unexpected optimizer')

    for module,names in ((certificates,('certified_curve','separate_at_parameter','relax_constraints')),
                         (EventModel,('solve','offsets','evidence'))):
        for name in names:
            monkeypatch.setattr(module,name,reject)
    for parameter,count in [('0',1),('0',3),('0',24),('141/4',2),('141/4',4),('1000',25)]:
        value = Fraction(parameter)
        seconds = active_segment(read_curve(record['secondsPerProductCurve']),value).line.value(value)
        query = dict(candidate='isolated-wac-reference',process=parameter,secondsPerProduct=float(seconds),
            wph=float(3600/seconds),witness=instantiate_wac(record,value),startupAdmission=admission)
        before = deepcopy(query)
        result = cold.export_cold_start(query,timing,route,policy,count)
        assert query == before
        assert result['artifactType'] == cold.ARTIFACT_TYPE
        assert result['physical']['allProductsReturned'] and result['physical']['allProductStepsValidated']
        assert result['waferCount'] == len(result['input']['update']['Materials']) == count
        assert result['startupEvidence']['executedPrefixProducts'] == min(count,prefix)
        assert result['startupEvidence']['prefixComplete'] == (count>=prefix)
        assert set(result['startupEvidence']['initialCounters'].values()) == {0}
        assert result['searchCalls'] == 0 and not result['readyForDispatch']
        if count<=prefix:
            assert not result['phaseEvidence']['observedFullCycle']
        if count>=24:
            assert result['phaseEvidence']['observedFullCycle']
            assert result['phaseEvidence']['commonOriginSpread'] < cold.execution.PHASE_TOLERANCE
            clean = next(move for move in result['MoveList'] if move.get('CleanTaskName')=='WacClean')
            issues = _validate_complete_input(result['input']['device'],result['input']['update'],
                [move for move in result['MoveList'] if move['MoveID']!=clean['MoveID']],require_drained=True)
            assert any('[MVL-CLEAN-WAC-MISSING]' in issue for issue in issues)
            tail = next(move for move in reversed(result['MoveList']) if move.get('CleanTaskName')=='WacClean')
            issues = _validate_complete_input(result['input']['device'],result['input']['update'],
                [move for move in result['MoveList'] if move['MoveID']!=tail['MoveID']],require_drained=True)
            assert any('[MVL-CLEAN-WAC-MISSING]' in issue for issue in issues)
        corrupted = deepcopy(query)
        corrupted['startupAdmission']['prefixProductCount'] += 1
        with pytest.raises(ValueError,match='守恒准入'):
            cold.export_cold_start(corrupted,timing,route,policy,count)
    for count in (0,26,True):
        with pytest.raises(ValueError,match='片数'):
            cold.export_cold_start(query,timing,route,policy,count)
    with pytest.raises(ValueError,match='策略'):
        cold.export_cold_start(query,timing,route,'F' if policy=='D' else 'D',1)
