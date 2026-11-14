"""不等频压力图的真实物料编号、精确区间证书及免优化窗口回放契约。"""
from copy import deepcopy
from fractions import Fraction as F
import json
import shutil

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import unequal_frequency_pressure as pressure
from prototypes.loadlock_research import unequal_frequency_windows as windows
from prototypes.loadlock_research import search_dedicated_machine as machine_research
from prototypes.loadlock_research.parametric_cycles import AffineEdge


def test_unequal_pressure_word_uses_previous_chamber_visit_and_preserves_cycle_identity():
    """重复 PM2 导致非固定滞后和出片倒序；不能继续用每片减三的映射。"""
    rows = pressure.material_word([1,2,1])
    assert [row['chamber'] for row in rows] == ['PM2','PM1','PM3','PM2']
    assert [row['pmOutgoing'] for row in rows] == [-1,-3,-2,0]
    assert [row['lockOutgoing'] for row in rows] == [-4,-1,-3,-2]
    assert sorted(row['lockOutgoing']%4 for row in rows) == list(range(4))
    with pytest.raises(ValueError,match='正整数'):
        pressure.material_word([1,0,1])


def test_unequal_pressure_interval_requires_exact_closed_chain_and_feasible_vertices():
    """端点相位和真实跨期闭环共同证明整个区间，伪造任一部分必须失败。"""
    edges = [AffineEdge(0,1,F(2),F(1),0,'PM'),AffineEdge(1,0,F(4),F(0),1,'robot')]
    record = dict(actions=[{},{}],edges=[dict(source=e.source,target=e.target,constant=str(e.constant),
        coefficient=str(e.coefficient),shift=e.shift,label=e.label) for e in edges],criticalEdges=[0,1],
        vertices=[dict(parameter='10',period='16',offsets=['0','12']),
                  dict(parameter='20',period='26',offsets=['0','22'])])
    assert pressure.verify_interval(record)
    assert set(pressure.tight_cycle(2,edges,[F(0),F(12)],F(16),F(10))) == {0,1}
    for corruption in ('phase','chain','negative'):
        bad=deepcopy(record)
        if corruption=='phase':bad['vertices'][1]['offsets'][1]='21'
        elif corruption=='chain':bad['criticalEdges']=[0]
        else:bad['edges'][0]['coefficient']='-1'
        with pytest.raises(ValueError):pressure.verify_interval(bad)


def test_unequal_pressure_windows_cover_material_dependency_across_nondivisible_period(monkeypatch):
    """1201 不能整除步长 6，PM3 的 -2→5 物料跨度需要额外跨界窗口。"""
    q=1201
    monkeypatch.setattr(windows,'instantiate',lambda record,parameter:{})

    def physical_window(record,query,timing,origin):
        """只替代昂贵物理回放，覆盖判据来自实际漏检依赖的产品跨度。"""
        left,right=origin+6,origin+18
        covered=any(left<=-2+cycle*q and 5+cycle*q<right for cycle in (-1,0,1,2))
        return dict(interiorEvidence=dict(coveredEdges=[0] if covered else []))

    monkeypatch.setattr(windows,'cold_window',physical_window)
    result=windows.validate_windows(dict(productCount=q,edges=[{}]),None,[F(1000)])
    assert result['domains'][0]['allGraphDependenciesCovered']
    assert any(row['origin']< -6 and row['coveredEdges']==[0] for row in result['rows'])


@pytest.mark.dataset
@pytest.mark.integration
def test_unequal_pressure_window_replays_retained_outlet_material_without_online_solver(tmp_path,monkeypatch):
    """四片不等频周期跨多个窗口回放，保留旧成品重抽气；篡改映射或压力边被拒绝。"""
    if not pressure.DEVICE_PATH.is_file():pytest.skip('恢复 PSEV300 设备与 R-096 路线后运行')
    copied=tmp_path/'device.json'
    shutil.copyfile(pressure.DEVICE_PATH,copied)
    monkeypatch.setattr(pressure,'DEVICE_PATH',copied)
    overview=machine_research.get_workspace_device_overview(machine_research.DEVICE_ID)
    snapshot=tmp_path/'overview.json';snapshot.write_text(json.dumps(overview),encoding='utf-8')
    monkeypatch.setattr(machine_research,'get_workspace_device_overview',lambda _:json.loads(snapshot.read_bytes()))
    record=pressure.certify_interval([1,2,1],900,1100)
    path=tmp_path/'record.json';path.write_text(json.dumps(record),encoding='utf-8')

    def reject(*args,**kwargs):
        """读库、插值和物理回放不得重新搜索时序。"""
        raise AssertionError('unexpected optimization')

    monkeypatch.setattr(pressure,'solve_point',reject)
    checked,timing=windows.checked_record(path)
    query=windows.instantiate(checked,F('1000.25'))
    before=deepcopy(query)
    result=windows.cold_window(checked,query,timing,-6)
    assert result['physical']['policyAndFifoValidated'] and result['physical']['allProductsReturned']
    assert result['interiorEvidence']['maximumDelay'] < 2e-5
    assert result['interiorEvidence']['phaseOriginSpread'] < 2e-5
    assert result['searchCalls']==0 and not result['readyForDispatch'] and query==before
    assert any(row['afterReturns'] for row in checked['outletOccupancy'])
    with pytest.raises(ValueError,match='超出'):windows.instantiate(checked,899)
    for corruption in ('mapping','pressure'):
        bad=deepcopy(checked)
        if corruption=='mapping':bad['materialMapping']['0']['send']+=1
        else:bad['edges'].pop()
        path.write_text(json.dumps(bad),encoding='utf-8')
        with pytest.raises(ValueError,match='定义不一致'):windows.checked_record(path)
