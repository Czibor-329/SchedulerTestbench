"""显式访问字全轴认证的缺段发现、尾段证明、图引用和免优化查询契约。"""
from copy import deepcopy
from fractions import Fraction as F
import json

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import parallel_word_curve as curve_module
from prototypes.loadlock_research.parametric_cycles import AffineEdge


def test_parallel_word_curve_support_finds_positive_cycle_beside_zero_cycle():
    """对偶支持含零权子环时，跨期边回路仍须被找到；无跨期支持必须拒绝。"""
    edges=[AffineEdge(0,1,F(0),F(0),0),AffineEdge(1,0,F(0),F(0),0),
        AffineEdge(0,2,F(0),F(0),1),AffineEdge(2,1,F(0),F(0),0)]
    chain=curve_module.cycle_from_support(3,edges,range(4))
    assert set(chain)=={1,2,3}
    assert all(edges[a].target==edges[b].source for a,b in zip(chain,chain[1:]+chain[:1]))
    with pytest.raises(ValueError,match='正跨期'):curve_module.cycle_from_support(3,edges,[0,1])


@pytest.mark.external_model
def test_parallel_word_curve_discovers_hidden_middle_and_rejects_incomplete_budget(tmp_path,monkeypatch):
    """初始首尾两线漏掉中段，必须自适应补齐；读库逐项拒绝篡改且不搜索。"""
    pytest.importorskip('gurobipy')
    edges=[AffineEdge(0,0,F(10),F(0),1,'lock'),AffineEdge(0,0,F(8),F(1),1,'mixed'),
        AffineEdge(0,0,F(0),F(2),1,'PM')]
    with pytest.raises(ValueError,match='预算耗尽'):curve_module.certify_graph_curve(1,edges,1)
    path=tmp_path/'word.json';path.write_text('{}',encoding='utf-8')
    record=dict(actions=[dict(index=0,station='PM1',process=0)],productCount=1,deviceSha256='fixture',
        word=['PM1'],edges=[dict(source=e.source,target=e.target,constant=str(e.constant),
        coefficient=str(e.coefficient),shift=e.shift,label=e.label) for e in edges])
    monkeypatch.setattr(curve_module.words,'checked_record',lambda _:(record,None))
    payload=curve_module.certify_curve(path)
    assert [(r['start'],r['end'],r['slope'],r['intercept']) for r in payload['curve']]==[
        ('0','2','0','10'),('2','8','1','8'),('8',None,'2','0')]
    assert payload['certificate']['refinementRounds']>1
    target=tmp_path/'curve.json';target.write_text(json.dumps(payload),encoding='utf-8')
    def reject(*args,**kwargs):
        """加载、有限段适配和尾段延伸不得再次发现相位或闭环。"""
        raise AssertionError('unexpected optimization')
    monkeypatch.setattr(curve_module,'discover_line',reject)
    monkeypatch.setattr(curve_module.full,'exact_potentials',reject)
    loaded,_,curve,certificate=curve_module.checked_curve(target)
    for p in (F(0),F(2),F(9,2),F(8),F(1000000)):
        view=curve_module.interval_view(loaded,curve,certificate,p)
        assert curve_module.words.pressure.verify_interval(view)
        period,_=curve_module.certificates.instantiate_offsets(curve,certificate,p)
        assert period==max(10,p+8,2*p)
    with pytest.raises(ValueError,match='非负'):curve_module.interval_view(loaded,curve,certificate,-1)
    for corruption in ('vertex','slope','gap','scope','future','graph'):
        bad=deepcopy(payload)
        if corruption=='vertex':bad['certificate']['vertices'][0]['period']='9'
        elif corruption=='slope':bad['certificate']['tailOffsetSlopes']=[]
        elif corruption=='gap':bad['curve'][1]['start']='3'
        elif corruption=='scope':bad['globalOptimalityProved']=True
        elif corruption=='future':bad['schemaVersion']=2
        else:bad['graph']['sha256']='0'*64
        target.write_text(json.dumps(bad),encoding='utf-8')
        with pytest.raises(ValueError):curve_module.checked_curve(target)
