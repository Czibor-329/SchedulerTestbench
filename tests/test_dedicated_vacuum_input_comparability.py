"""历史基线的输入可比性：显示改名可审计，工步与测试变化必须拒绝。"""
import hashlib
import json
import pytest
import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.dedicated_vacuum_search.input_comparability import check_inputs


@pytest.mark.parametrize('change,accepted', [('display-name',True),('stage',False),('test',False)])
def test_catalog_rename_does_not_hide_scheduling_change(tmp_path,change,accepted):
    """正式别名链只能改变显示引用，新增目录项不允许替换已使用的路由实体。"""
    originals = {
        'routes.json':dict(schemaVersion=9,routes=[dict(name='old',group='G',stages=[dict(stepId=0)])],routeAliases={},cleans=[]),
        'metadata.json':dict(updatedAt='before',initOptions={'seed':0}),
        'test.json':dict(rounds=[dict(cjobs=[dict(pjobs=[dict(routeRef='old')])])],routeConfigs={'old':{}}),
    }
    sources = []
    for name,payload in originals.items():
        before=tmp_path/('before-'+name)
        current=tmp_path/name
        content=json.dumps(payload).encode()
        before.write_bytes(content)
        current.write_bytes(content)
        sources.append(dict(path=str(current),snapshot=str(before),sha256=hashlib.sha256(content).hexdigest()))
    catalog=originals['routes.json']
    catalog['routes'][0]['name']='new'
    catalog['routeAliases']={'old':'new'}
    catalog['routes'].append(dict(name='unused',group='unused',stages=[]))
    if change=='stage':catalog['routes'][0]['stages'][0]['stepId']=1
    (tmp_path/'routes.json').write_text(json.dumps(catalog),encoding='utf-8')
    if change=='test':(tmp_path/'test.json').write_text('{}',encoding='utf-8')
    baseline=dict(inputHashes=sources)
    with pytest.raises(ValueError,match='原始输入已变化'):
        check_inputs(baseline)
    if accepted:
        rows=check_inputs(baseline,allow_catalog_renames=True)
        assert rows[0]['schedulingSemanticsEqual'] and not rows[0]['byteIdentical']
    else:
        with pytest.raises(ValueError,match='语义不一致'):
            check_inputs(baseline,allow_catalog_renames=True)
