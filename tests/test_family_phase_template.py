"""次数族相位模板的一次前推、跨周期复核和未归档次数的免优化查询契约。"""
from copy import deepcopy
from fractions import Fraction as F
import json
import shutil

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import family_phase_template as template
from prototypes.loadlock_research import compile_family_template as compiler
from prototypes.loadlock_research import search_dedicated_machine as machine_research
from prototypes.loadlock_research.parametric_cycles import AffineEdge


def test_family_template_forward_pass_checks_periodic_edges_and_rejects_zero_shift_cycles():
    """零跨期 DAG 可行不代表整个周期可行，必须额外检查切口边，且不能静默迭代求解。"""
    actions=[dict(index=i,round=i,station='LA',robot='VTR',kind='pick') for i in range(2)]
    constants=dict(pm1=F('15.56'),pm2=F('13.03'),reorder=F('114.89'),inlet=F('58.11'))
    anchors={name:F(0) for name in template.ANCHOR_FIELDS}
    edges=[AffineEdge(0,1,F(2),F(0),0),AffineEdge(1,0,F(3),F(0),1)]
    offsets,proof=template.construct_offsets(actions,edges,constants,anchors,90,F(330),F(5))
    assert offsets==[F(0),F(2)]
    assert proof['topologicalPasses']==1 and proof['verifiedEdges']==2
    with pytest.raises(ValueError,match='原始约束'):
        template.construct_offsets(actions,edges,constants,anchors,90,F(330),F(4))
    edges[1]=AffineEdge(1,0,F(3),F(0),0)
    with pytest.raises(ValueError,match='不是 DAG'):
        template.construct_offsets(actions,edges,constants,anchors,90,F(330),F(5))


@pytest.mark.dataset
@pytest.mark.integration
@pytest.mark.external_model
def test_family_template_unseen_counts_reach_bound_without_offline_solver(tmp_path,monkeypatch):
    """由 k=90 提取模板，直接查询未归档的 k=118、256；错误锚点或种子变化不得蒙混通过。"""
    pytest.importorskip('gurobipy')
    family=template.family
    if not family.pressure.DEVICE_PATH.is_file():pytest.skip('恢复 PSEV300 设备与路线后运行')
    device=tmp_path/'device.json'
    shutil.copyfile(family.pressure.DEVICE_PATH,device)
    monkeypatch.setattr(family.pressure,'DEVICE_PATH',device)
    overview=machine_research.get_workspace_device_overview(machine_research.DEVICE_ID)
    snapshot=tmp_path/'overview.json';snapshot.write_text(json.dumps(overview),encoding='utf-8')
    monkeypatch.setattr(machine_research,'get_workspace_device_overview',lambda _:json.loads(snapshot.read_bytes()))
    seed=tmp_path/'seed.json'
    seed.write_text(json.dumps(family.certify_cell(90)),encoding='utf-8')
    payload=template.build_template(seed)
    path=tmp_path/'template.json';path.write_text(json.dumps(payload),encoding='utf-8')

    def reject(*_args,**_kwargs):
        """在线查询不能回到任何离线相位提取或优化入口。"""
        raise AssertionError('unexpected offline calculation')

    monkeypatch.setattr(template,'minimum_offsets',reject)
    monkeypatch.setattr(family,'certify_cell',reject)
    monkeypatch.setattr(family.full,'exact_potentials',reject)
    monkeypatch.setattr(family.pressure,'solve_point',reject)
    loaded,timing,constants,anchors=template.checked_template(path)
    before=deepcopy(loaded)
    for parameter,repeats in ((F(400),118),(F(750),256)):
        record,query,proof=template.instantiate(timing,constants,anchors,parameter)
        assert record['repeats']==repeats
        assert proof['selection']['achievabilityProved'] and proof['graphFamilyOptimalAtQuery']
        assert proof['verifiedEdges']==len(record['edges']) and proof['topologicalPasses']==1
        result=family.full.windows.cold_window(record,query,timing,-12)
        assert result['physical']['passed'] and result['physical']['allProductsReturned']
        assert result['searchCalls']==0 and not result['readyForDispatch']
    assert loaded==before
    coverage=compiler.compile_range(path,90,91)
    assert coverage['complete'] and coverage['verticesVerified']==6
    assert coverage['cells'][0]['end']==coverage['cells'][1]['start']
    assert coverage['edgeChecks']==sum(3*cell['edges'] for cell in coverage['cells'])
    assert not coverage['universalFeasibilityProved'] and not coverage['readyForDispatch']
    bad_anchors=dict(anchors,pm2Start=F(1000000))
    with pytest.raises(ValueError,match='原始约束'):
        template.instantiate(timing,constants,bad_anchors,F(400))
    seed.write_bytes(seed.read_bytes()+b'\n')
    with pytest.raises(ValueError,match='种子内容已变化'):
        template.checked_template(path)
