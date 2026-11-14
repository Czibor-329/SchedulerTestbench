"""显式并行访问字的物料周期、旧图一致性、有限证书和真实窗口契约。"""
from copy import deepcopy
from dataclasses import asdict
from fractions import Fraction as F
import json
import shutil

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import parallel_word_pressure as word_pressure
from prototypes.loadlock_research import search_dedicated_machine as machine_research


def test_parallel_word_identity_and_invalid_cut():
    """反向字必须保留腔名及前次访问身份；不能为接受坏输入自动换切口。"""
    rows=word_pressure.material_rows(['PM2','PM3','PM1']*2+['PM2'])
    assert [r['chamber'] for r in rows]==['PM2','PM3','PM1','PM2','PM3','PM1','PM2']
    assert [r['pmOutgoing'] for r in rows]==[-1,-3,-2,0,1,2,3]
    for word in ([],['PM1','PM2'],['PM1','PM2','unknown'],['PM1','PM1','PM2','PM3']):
        with pytest.raises(ValueError):word_pressure.material_rows(word)


def test_parallel_word_supplement_covers_middle_dependency(monkeypatch):
    """固定步长 6 漏掉 353..360 的中段边，按真实产品补窗不能只补周期切口。"""
    record=dict(productCount=719,edges=[dict(source=0,target=1,shift=0)],
        materialMapping={'0':dict(send=356,receive=353),'1':dict(send=360,receive=356)})
    monkeypatch.setattr(word_pressure.windows,'validate_windows',lambda *args:dict(
        rows=[],domains=[dict(parameter='400',missingEdges=[0],allGraphDependenciesCovered=False)]))
    monkeypatch.setattr(word_pressure.windows,'instantiate',lambda *args:{})
    def physical_window(record,query,timing,origin):
        """只替代昂贵执行；保留同一内部窗口必须包含两端所有产品的判据。"""
        covered=origin+6<=353 and 360<origin+18
        return dict(interiorEvidence=dict(coveredEdges=[0] if covered else []))
    monkeypatch.setattr(word_pressure.windows,'cold_window',physical_window)
    result=word_pressure.validate_windows(record,None,[F(400)])
    assert result['domains'][0]['allGraphDependenciesCovered']
    assert result['rows'][0]['origin']==347 and result['supplementalWindows']==1
    monkeypatch.setattr(word_pressure.windows,'cold_window',lambda *args:dict(interiorEvidence=dict(coveredEdges=[])))
    failed=word_pressure.validate_windows(record,None,[F(400)])
    assert not failed['domains'][0]['allGraphDependenciesCovered'] and failed['passed']==0


@pytest.mark.dataset
@pytest.mark.integration
@pytest.mark.external_model
def test_parallel_word_certifies_faster_reverse_order_and_replays_without_solver(tmp_path,monkeypatch):
    """实际反向字严格改善旧族；读库不能丢失访问字、放宽证书或重新优化。"""
    pytest.importorskip('gurobipy')
    pressure=word_pressure.pressure
    if not pressure.DEVICE_PATH.is_file():pytest.skip('恢复 PSEV300 设备和路线后运行')
    device=tmp_path/'device.json';shutil.copyfile(pressure.DEVICE_PATH,device)
    monkeypatch.setattr(pressure,'DEVICE_PATH',device)
    overview=machine_research.get_workspace_device_overview(machine_research.DEVICE_ID)
    snapshot=tmp_path/'overview.json';snapshot.write_text(json.dumps(overview),encoding='utf-8')
    monkeypatch.setattr(machine_research,'get_workspace_device_overview',lambda _:json.loads(snapshot.read_bytes()))
    timing,_=pressure.read_timing(device)
    # 原排序器产生同一字时，整个真实图应一致，而非只比较目标值。
    for counts in ((2,3,2),(3,5,3)):
        old=pressure.build_model(timing,counts)
        word=[r['chamber'] for r in old[3]]
        new=word_pressure.build_model(timing,word)
        assert [asdict(a) for a in old[0].actions]==[asdict(a) for a in new[0].actions]
        assert old[1:]==new[1:]
    record=word_pressure.certify_interval(['PM2','PM3','PM1']*119+['PM2'],'399','400.3')
    period=F(record['vertices'][0]['periodSlope'])*400+F(record['vertices'][0]['periodIntercept'])
    assert period/358==F(24782,179)<F(4915097,35500)
    path=tmp_path/'word.json';path.write_text(json.dumps(record),encoding='utf-8')
    def reject(*args,**kwargs):
        """查询与物理回放不能调用搜索。"""
        raise AssertionError('unexpected optimizer')
    monkeypatch.setattr(pressure,'solve_point',reject)
    result=word_pressure.query_library(path,400,-12)
    assert result['physical']['passed'] and result['physical']['allProductsReturned']
    assert result['searchCalls']==0 and not result['readyForDispatch']
    for corruption in ('word','mapping','phase','scope','future'):
        bad=deepcopy(record)
        if corruption=='word':bad['word'][1],bad['word'][2]=bad['word'][2],bad['word'][1]
        elif corruption=='mapping':bad['materialMapping']['0']['send']+=1
        elif corruption=='phase':bad['vertices'][0]['offsets'][0]='-9999999'
        elif corruption=='scope':bad['globalOptimalityProved']=True
        else:bad['schemaVersion']=2
        path.write_text(json.dumps(bad),encoding='utf-8')
        with pytest.raises(ValueError):word_pressure.checked_record(path)
    path.write_text(json.dumps(record),encoding='utf-8')
    with pytest.raises(ValueError,match='超出'):word_pressure.query_library(path,'400.4')
