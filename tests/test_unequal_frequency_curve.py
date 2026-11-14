"""长周期全轴证书的精确顶点、无穷尾段及查询免优化契约。"""
from copy import deepcopy
from fractions import Fraction as F
import json

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import unequal_frequency_curve as curve_module
from prototypes.loadlock_research import validate_unequal_curve as validation
from prototypes.loadlock_research.parametric_cycles import AffineEdge, Line, Segment


@pytest.fixture
def exact_curve_graph(tmp_path,monkeypatch):
    """二事件最小图具有 T=max(10,p+6)，用于验证拐点和尾段而非模拟实际设备。"""
    path=tmp_path/'graph.json'
    path.write_text('{}',encoding='utf-8')
    record=dict(actions=[dict(index=0,station='PM1',process=0),dict(index=1,station='LB',process=0)],
        edges=[dict(source=0,target=1,constant='2',coefficient='1',shift=0,label='PM'),
               dict(source=1,target=0,constant='4',coefficient='0',shift=1,label='robot'),
               dict(source=0,target=0,constant='10',coefficient='0',shift=1,label='lock')],
        productCount=1,deviceSha256='fixture',counts={'PM1':1,'PM2':0,'PM3':0})
    monkeypatch.setattr(curve_module.windows,'checked_record',lambda _:(record,None))
    return path,record


@pytest.mark.external_model
def test_unequal_curve_certifies_exact_breakpoint_and_infinite_tail(exact_curve_graph,monkeypatch):
    """种子不等于拐点；必须在精确交点检查约束，并用尾导数支持任意大参数。"""
    pytest.importorskip('gurobipy')
    path,record=exact_curve_graph
    payload=curve_module.certify_curve(path,('0','10'))
    assert [(r['start'],r['end'],r['slope'],r['intercept']) for r in payload['curve']] == [
        ('0','4','0','10'),('4',None,'1','6')]
    target=path.with_name('curve.json')
    target.write_text(json.dumps(payload),encoding='utf-8')

    def reject(*_args,**_kwargs):
        """载入和查询必须只核对与插值，不再进入生成阶段的优化。"""
        raise AssertionError('unexpected optimization')

    monkeypatch.setattr(curve_module,'exact_potentials',reject)
    monkeypatch.setattr(curve_module.pressure,'solve_point',reject)
    loaded,_,curve,certificate=curve_module.checked_curve(target)
    for parameter in (F(0),F(1,3),F(4),F(1000000)):
        result=curve_module.instantiate(loaded,curve,certificate,parameter)
        assert result['secondsPerProduct']==float(max(F(10),parameter+6))
        assert result['witness']['graph']['actions'][0]['process']==float(parameter)
    with pytest.raises(ValueError,match='非负'):
        curve_module.instantiate(loaded,curve,certificate,-1)
    damaged=deepcopy(payload)
    damaged['certificate']['tailOffsetSlopes']=['0','0']
    target.write_text(json.dumps(damaged),encoding='utf-8')
    with pytest.raises(ValueError,match='尾段斜率'):
        curve_module.checked_curve(target)
    target.write_text(json.dumps(payload),encoding='utf-8')
    path.write_text('{}\n',encoding='utf-8')
    with pytest.raises(ValueError,match='图内容已变化'):
        curve_module.checked_curve(target)


@pytest.mark.external_model
def test_unequal_curve_rejects_missing_regime_instead_of_extrapolating(exact_curve_graph):
    """只有长加工时间种子会漏掉锁限制；只有短时间种子会漏掉无穷尾，均须拒绝。"""
    pytest.importorskip('gurobipy')
    path,_=exact_curve_graph
    for seeds in (('10',),('0',)):
        with pytest.raises(ValueError,match='不可行'):
            curve_module.certify_curve(path,seeds)


@pytest.mark.external_model
def test_unequal_curve_potential_grid_keeps_fractional_weights_exact():
    """分界分母超过旧的有限分母重建上限时，仍须逐边满足原始有理数约束。"""
    pytest.importorskip('gurobipy')
    edges=[AffineEdge(0,1,F(0),F(0),0),AffineEdge(1,0,F(0),F(0),1)]
    weights=[F(1234567,39700),-F(1234567,39700)]
    offsets=curve_module.exact_potentials(2,edges,weights)
    assert offsets[1]-offsets[0]==weights[0]
    with pytest.raises(ValueError,match='精确有理数'):
        curve_module.exact_potentials(2,edges,[0.1,-0.1])


def test_unequal_curve_comparison_distinguishes_graph_breakpoint_from_family_contacts():
    """图在 p=10 换限制链，候选之间在 p=9 和 p=11 换优劣；等值端点不能算严格改善。"""
    candidate=[Segment(F(0),F(10),Line(F(0),F(10))),Segment(F(10),None,Line(F(2),F(-10)))]
    reference=[Segment(F(0),None,Line(F(1),F(1)))]
    rows=validation.compare_curves(candidate,reference)
    assert [(r['start'],r['end'],r['relation']) for r in rows]==[
        ('0','9','worse'),('9','10','better'),('10','11','better'),('11',None,'worse')]
    assert rows[1]['equalAtStart'] and not rows[1]['equalAtEnd']
    assert not rows[2]['equalAtStart'] and rows[2]['equalAtEnd']
