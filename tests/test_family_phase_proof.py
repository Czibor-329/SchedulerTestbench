"""次数族无界域证明的精确组合、完整结构覆盖与免展开查询契约。"""
from copy import deepcopy
from fractions import Fraction as F
import json

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import family_phase_formulas as formulas
from tests.support.frequency_family_certificate import build_frequency_family_certificate


def test_family_proof_exact_dual_combines_forms_and_rejects_unbounded_counterexample():
    """max(x,1-x) 的非负性需要组合；有限点看似可行的 100-x 不能通过无界域证明。"""
    proof=formulas.proof
    forms=[(F(1),F(0)),(F(-1),F(1))];domain=[((F(1),),F(0))]
    certificate=proof.prove_maximum_nonnegative(forms,domain)
    rows,bounds,_=proof.inequality_system(forms,domain)
    assert F(certificate['lowerBound'])==F(1,2)
    assert proof.verify_dual(rows,bounds,certificate)
    for damage in ('sign','missing','bound'):
        bad=deepcopy(certificate)
        if damage=='sign':bad['multipliers'][0]='-1'
        elif damage=='missing':bad['multipliers'].pop()
        else:bad['lowerBound']='1'
        with pytest.raises(ValueError,match='乘子|组合'):proof.verify_dual(rows,bounds,bad)
    with pytest.raises(ValueError,match='没有精确'):
        proof.prove_maximum_nonnegative([(F(-1),F(100))],[((F(1),),F(90))])


@pytest.mark.dataset
@pytest.mark.integration
@pytest.mark.external_model
def test_family_proof_all_patterns_and_large_query_without_cycle_expansion(tmp_path,monkeypatch):
    """实际图与符号规则一致；百万秒查询不展开周期；缺项、假域及篡改证书均拒绝。"""
    proof=formulas.proof;template=proof.template;family=template.family
    path,certificate=build_frequency_family_certificate(tmp_path,monkeypatch)
    assert certificate['universalFeasibilityProved'] and certificate['inequalitiesProved']==924
    assert len(certificate['patterns'])==243 and not certificate['failures']

    def reject(*_args,**_kwargs):
        """查询只可校验证书，不能重新发现证明或构造旧相位。"""
        raise AssertionError('unexpected discovery')

    for module,name in ((proof,'prove_maximum_nonnegative'),(proof,'certify_formulas'),
            (template,'construct_offsets'),(template,'minimum_offsets'),(family,'certify_cell'),
            (family.pressure,'solve_point'),(family.full,'exact_potentials')):monkeypatch.setattr(module,name,reject)
    _,loaded,timing,constants=proof.checked_certificate(path)
    for parameter in ('329.11','1000.01','1000.5','3000'):
        query=formulas.select_formula(loaded,constants,parameter)
        record,window_query=formulas.materialize_graph(query,loaded,timing,constants)
        witness=family.full.windows.cold_window(record,window_query,timing,-12)
        assert witness['physical']['passed'] and witness['physical']['allProductsReturned']
    original=family.pressure.build_model
    def small_constant_graph_only(timing,counts):
        """允许读取设备下界常数的 k=2 图，禁止随查询次数展开大图。"""
        assert counts==[2,3,2]
        return original(timing,counts)
    monkeypatch.setattr(family.pressure,'build_model',small_constant_graph_only)
    query=formulas.query_library(path,'1000000')
    assert query['repeats']==395217 and query['productCount']==1185652
    assert not query['cycleGraphMaterialized'] and len(query['phaseExamples'])==10
    assert not query['readyForDispatch'] and not query['globalOptimalityProved']
    with pytest.raises(ValueError,match='不存在'):
        formulas.phase_at(query,loaded,constants,query['repeats'],1,'PM1','VTR','swap')
    for damage in ('missing','duplicate','domain','scope','multiplier','future'):
        bad=deepcopy(certificate)
        if damage=='missing':bad['rows'][0]['certificates'].pop()
        elif damage=='duplicate':bad['rows'][0]['certificates'].append(bad['rows'][0]['certificates'][0])
        elif damage=='domain':bad['domainProof']['processStart']='0'
        elif damage=='scope':bad['scope']='all sequences'
        elif damage=='future':bad['schemaVersion']=2
        else:bad['rows'][0]['certificates'][0]['multipliers']=['0']*len(bad['rows'][0]['certificates'][0]['multipliers'])
        path.write_text(json.dumps(bad),encoding='utf-8')
        with pytest.raises(ValueError):proof.checked_certificate(path)
