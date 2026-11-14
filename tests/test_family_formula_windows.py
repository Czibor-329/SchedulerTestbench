"""次数族窗口的随机物料反查、完整图等价性及大周期有界事件访问契约。"""
from fractions import Fraction as F

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import family_formula_windows as windows
from tests.support.frequency_family_certificate import build_frequency_family_certificate


def test_family_random_window_visit_inverse_matches_actual_material_word():
    """跨切口的一步、三步、四步访问必须与真实物料排序一致，不用固定流水延迟替代。"""
    family=windows.formulas.proof.template.family
    for k in (2,90):
        q=3*k+1;rows=family.pressure.material_word([k,k+1,k])
        for r in range(-q,2*q):
            cycle,position=divmod(r,q)
            assert windows.previous_visit(r,q)==rows[position]['pmOutgoing']+cycle*q
            assert windows.previous_visit(windows.next_visit(r,q),q)==r
            assert windows.next_visit(windows.previous_visit(r,q),q)==r


@pytest.mark.dataset
@pytest.mark.integration
@pytest.mark.external_model
def test_family_random_window_matches_full_graph_and_never_expands_large_period(tmp_path,monkeypatch):
    """逐项核对切口、双归盒和内部窗口；大加工参数下实际执行仍只读取窗口相关事件。"""
    path,_=build_frequency_family_certificate(tmp_path,monkeypatch)
    formulas=windows.formulas;family=formulas.proof.template.family
    _,values,timing,constants=formulas.proof.checked_certificate(path)
    for parameter in ('329.11','1000.5'):
        query=formulas.select_formula(values,constants,parameter)
        record,dense_query=formulas.materialize_graph(query,values,timing,constants)
        q=query['productCount']
        for origin in (-2*q+5,-12,0,1,2,3,123,q//2,q-12,q-3,q-1,q,q+1):
            actual,evidence=windows.window_operations(query,values,timing,constants,origin)
            expected=family.full.windows.window_operations(record,dense_query,origin)
            assert len(actual)==len(expected)
            base=min(row['ideal'] for row in expected)
            for left,right in zip(actual,expected):
                assert {key:left[key] for key in ('event','cycle','kind','send','receive','action')}=={
                    key:right[key] for key in ('event','cycle','kind','send','receive','action')}
                assert abs(left['ideal']-(right['ideal']-base))<1e-7
            assert evidence['eventReferences']<=8*24 and not evidence['cycleGraphMaterialized']
    original=family.pressure.build_model
    def small_constant_graph_only(timing,counts):
        """在线窗口只允许为设备常数读取 k=2 小图。"""
        assert counts==[2,3,2]
        return original(timing,counts)
    def reject(*_args,**_kwargs):
        """完整图物化、旧全周期裁剪及相位发现均不允许进入随机窗口入口。"""
        raise AssertionError('unexpected full-period work')
    monkeypatch.setattr(family.pressure,'build_model',small_constant_graph_only)
    monkeypatch.setattr(formulas,'materialize_graph',reject)
    monkeypatch.setattr(family.full.windows,'window_operations',reject)
    monkeypatch.setattr(formulas.proof,'prove_maximum_nonnegative',reject)
    q=formulas.select_formula(values,constants,'1000000')['productCount']
    for origin in (-2*q-12,-12,q//2,q-12,q+4):
        result=windows.query_library(path,'1000000',origin)
        assert result['physical']['passed'] and result['physical']['allProductsReturned']
        assert result['interiorEvidence']['events'] and result['interiorEvidence']['maximumDelay']<windows.PHASE_TOLERANCE
        assert result['randomAccessEvidence']['eventReferences']<=192
        assert result['randomAccessEvidence']['materializedGraphEvents']<=193
        assert result['randomAccessEvidence']['periodEventCount']==7*q
        assert not result['phaseEvidence']['observedFullCycle'] and not result['cycleGraphMaterialized']
    query=formulas.select_formula(values,constants,'1000000')
    for count in (0,25):
        with pytest.raises(ValueError,match='1..24'):windows.window_operations(query,values,timing,constants,0,count)
