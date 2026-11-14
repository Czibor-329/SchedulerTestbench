"""反向访问次数族的闭环结构、精确选次和有限单元查询契约。"""
from copy import deepcopy
from fractions import Fraction as F
import json
import shutil

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import reverse_frequency_family as reverse
from prototypes.loadlock_research import search_dedicated_machine as machine_research


def test_reverse_frequency_word_preserves_cut_and_rejects_degenerate_counts():
    """反向顺序和跨期物料身份必须稳定，不能把非整数次数截断。"""
    for k in (2,3,7,88,356):
        word=reverse.reverse_word(k)
        rows=reverse.words.material_rows(word)
        assert word==['PM2','PM3','PM1']*k+['PM2']
        assert [r['lockOutgoing'] for r in rows[:7]]==[-4,-1,-3,-2,0,1,2]
    for k in (True,1,0,-1,2.5):
        with pytest.raises(ValueError,match='整数'):reverse.reverse_word(k)


def test_reverse_frequency_choice_matches_independent_enumeration():
    """减小重排常数后，阈值和两类交点必须重新计算，不能沿用前向 329.11。"""
    constants=dict(pm1=F('15.56'),pm2=F('13.03'),reorder=F('112.36'),inlet=F('58.11'))
    parameters=[F('321.52'),F('321.520001'),F(400),F(1000),F(2500)]
    for k in (88,119,356):
        crossing=reverse.family.switch_parameter(constants,k)
        parameters.extend((crossing-F(1,10**6),crossing,crossing+F(1,10**6)))
    for parameter in parameters:
        selected=reverse.family.select_repeats(constants,parameter)
        brute=min(max(F('58.11'),(k*(parameter+F('15.56'))+F('112.36'))/(3*k+1),
                      (k+1)*(parameter+F('13.03'))/(3*k+1)) for k in range(2,1201))
        assert F(selected['boundSecondsPerProduct'])==brute
        assert not selected['achievabilityProved'] and len(selected['candidates'])<=2
    assert reverse.family.select_repeats(constants,1000)['selectedRepeats']==356
    with pytest.raises(ValueError,match='短加工段'):reverse.family.select_repeats(constants,'321.51')


@pytest.mark.dataset
@pytest.mark.integration
@pytest.mark.external_model
def test_reverse_frequency_cell_proves_real_edges_and_queries_without_search(tmp_path,monkeypatch):
    """最小结构环与新阈值首单元均须成立，读库拒绝图、区间、相位和证明标志篡改。"""
    pytest.importorskip('gurobipy')
    pressure=reverse.words.pressure
    if not pressure.DEVICE_PATH.is_file():pytest.skip('恢复 PSEV300 设备和路线后运行')
    device=tmp_path/'device.json';shutil.copyfile(pressure.DEVICE_PATH,device)
    monkeypatch.setattr(pressure,'DEVICE_PATH',device)
    snapshot=tmp_path/'overview.json'
    snapshot.write_text(json.dumps(machine_research.get_workspace_device_overview(machine_research.DEVICE_ID)),encoding='utf-8')
    monkeypatch.setattr(machine_research,'get_workspace_device_overview',lambda _:json.loads(snapshot.read_bytes()))
    timing,_=pressure.read_timing(device)
    constants=reverse.family_constants(timing)
    assert constants==dict(pm1=F('15.56'),pm2=F('13.03'),reorder=F('112.36'),inlet=F('58.11'))
    for k in (2,3,7,88,119):
        model,edges,*_=reverse.words.build_model(timing,reverse.reverse_word(k))
        cycles=reverse.structural_cycles(model,edges,k)
        mixed=[edges[i] for i in cycles['mixed']]
        assert sum(e.label=='station:PM1' for e in mixed)==k-2
        assert sum(e.label=='station:PM2' for e in mixed)==2
        for name,expected in reverse.family.lower_lines(constants,k).items():
            line=reverse.line_from_cycle(edges,cycles[name])
            assert (line.slope,line.intercept)==(expected.slope,expected.intercept)
    record=reverse.certify_cell(88);path=tmp_path/'cell.json'
    path.write_text(json.dumps(record),encoding='utf-8')
    def reject(*args,**kwargs):
        """认证后的读库和窗口禁止重新搜索相位。"""
        raise AssertionError('unexpected search')
    monkeypatch.setattr(reverse.family.full,'exact_potentials',reject)
    monkeypatch.setattr(pressure,'solve_point',reject)
    for parameter in [v['parameter'] for v in record['vertices']]+['321.7']:
        result=reverse.query_cell(path,parameter)
        assert result['physical']['passed'] and result['physical']['allProductsReturned']
        assert result['searchCalls']==0 and not result['readyForDispatch']
    with pytest.raises(ValueError,match='超出'):reverse.query_cell(path,321)
    for damage in ('word','phase','boundary','scope','future'):
        bad=deepcopy(record)
        if damage=='word':bad['word'][1],bad['word'][2]=bad['word'][2],bad['word'][1]
        elif damage=='phase':bad['vertices'][1]['offsets'][0]='-9999999'
        elif damage=='boundary':bad['vertices'][0]['parameter']='0'
        elif damage=='scope':bad['universalPhaseFeasibilityProved']=True
        else:bad['schemaVersion']=2
        path.write_text(json.dumps(bad),encoding='utf-8')
        with pytest.raises(ValueError):reverse.checked_cell(path)
