"""统一候选选择的全轴参数域、动作权限、清洁路由、迁移和时间坐标契约。

最小数值夹具不冒充真实物理图；真实设备的完整回放由 .tmp 研究验收保存。
"""
from copy import deepcopy
from fractions import Fraction as F
import hashlib
import json
from pathlib import Path

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import steady_candidate_portfolio as portfolio
from prototypes.loadlock_research.parametric_cycles import Line, Segment

FAMILY_CONSTANTS=dict(pm1=F('15.56'),pm2=F('13.03'),reorder=F('114.89'),inlet=F('58.11'))


@pytest.mark.parametrize('parameter,expected_explicit',[
    ('317.724999',False),('317.725',False),('317.725001',True),('329.11',True),
    ('400',True),('400.4',True),('7287492/18025',False),('404.3',False),('1000000',False)])
def test_candidate_portfolio_explicit_words_compare_exact_contacts(monkeypatch,parameter,expected_explicit):
    """只作数值选择夹具：新字在开放区间改善，边界同值须保留旧候选。"""
    base_curves={name:[Segment(F(0),None,Line(F(1,3),F(389,75)))] for name in
        ('single-pressure','atomic-pair','grouped-pair','pipelined-pair')}
    monkeypatch.setattr(portfolio.pressure,'family_curves',lambda _:base_curves)
    explicit={}
    for name,q,slope,intercept,tail_slope,tail_intercept in (
        ('reverse',358,119,'1964',120,'1563.6'),('mixed',719,239,'3941.03',241,'3140.23')):
        curve=[Segment(F(0),F('400.4'),Line(F(slope),F(intercept))),
            Segment(F('400.4'),None,Line(F(tail_slope),F(tail_intercept)))]
        explicit[portfolio.EXPLICIT_PREFIX+name]=(dict(productCount=q),None,curve,{},Path(name))
    for grouped in (False,True):
        family,values=portfolio.choose_family({},dict(productCount=1),
            [Segment(F(0),None,Line(F(1),F(1000)))],F(parameter),grouped,FAMILY_CONSTANTS,explicit)
        assert family.startswith(portfolio.EXPLICIT_PREFIX)==expected_explicit
        assert values[family]==min(values.values())
        if F(parameter)==400:assert values[family]==F(9954103,71900)
        if not grouped:assert not {'grouped-pair','pipelined-pair'}&values.keys()


def test_candidate_portfolio_explicit_identity_and_reference_integrity(tmp_path,monkeypatch):
    """相同次数不同字保持独立身份，重复字、不同设备和错配身份引用均拒绝。"""
    first,second=tmp_path/'first.json',tmp_path/'second.json'
    first.write_bytes(b'{}');second.write_bytes(b'[]')
    records={first:dict(word=['PM1','PM2','PM3'],deviceSha256='device'),
        second:dict(word=['PM1','PM3','PM2'],deviceSha256='device')}
    monkeypatch.setattr(portfolio.explicit_words,'checked_curve',lambda path:(records[path],None,[],{}))
    loaded=portfolio.checked_explicit_curves([second,first],'device')
    assert len(loaded)==2 and list(loaded)==sorted(loaded)
    with pytest.raises(ValueError,match='重复'):portfolio.checked_explicit_curves([first,first],'device')
    with pytest.raises(ValueError,match='设备'):portfolio.checked_explicit_curves([first],'other')
    index=dict(explicitCurves=[dict(candidate=name,file=data[4].name,
        sha256=hashlib.sha256(data[4].read_bytes()).hexdigest()) for name,data in loaded.items()])
    path=tmp_path/'index.json'
    assert set(portfolio.read_explicit_references(index,path))==set(loaded)
    duplicated=deepcopy(index);duplicated['explicitCurves'].append(duplicated['explicitCurves'][0])
    with pytest.raises(ValueError,match='重复'):portfolio.read_explicit_references(duplicated,path)
    first.write_bytes(b'changed')
    with pytest.raises(ValueError,match='内容已变化'):portfolio.read_explicit_references(index,path)
    # 两份有效文件交换候选身份后，集合仍相同；必须核对逐项身份与文件绑定。
    first.write_bytes(b'{}')
    names=list(loaded)
    swapped={names[0]:loaded[names[1]][4],names[1]:loaded[names[0]][4]}
    path.write_text(json.dumps(dict(schemaVersion=4,artifactType=portfolio.ARTIFACT_TYPE,
        sourceHashes={},scope=portfolio.SCOPE)),encoding='utf-8')
    monkeypatch.setattr(portfolio,'source_hashes',lambda:{})
    monkeypatch.setattr(portfolio,'read_references',lambda *_:dict(catalog=first,pressure=first,unequal=first,formula=first))
    monkeypatch.setattr(portfolio,'read_explicit_references',lambda *_:swapped)
    monkeypatch.setattr(portfolio,'checked_inputs',lambda *_:(dict(deviceSha256='device'),{},{},None,None,[],{},{}))
    with pytest.raises(ValueError,match='身份与真实访问字'):portfolio.query_portfolio(path,'PreClean','parallel','D',400)

@pytest.mark.parametrize('parameter,grouped,expected', [
    ('0',False,'atomic-pair'), ('0',True,'pipelined-pair'),
    ('329.109',False,'single-pressure'), ('329.11',False,'single-pressure'),
    ('329.111',False,'frequency-family-formula'), ('899.999',False,'frequency-family-formula'),
    ('1000.25',True,'frequency-family-formula'), ('1100',False,'frequency-family-formula'),
    ('1100.001',False,'frequency-family-formula'),('1113.86',False,'unequal-frequency'),
    ('1114.6',False,'frequency-family-formula'),('1506.234',False,'frequency-family-formula'),
    ('1506.235',False,'frequency-family-formula'),('1506.236',False,'frequency-family-formula'),
    ('1000000',True,'frequency-family-formula')])
def test_candidate_portfolio_full_axis_contacts_and_action_permission(monkeypatch, parameter, grouped, expected):
    """无界次数族替代更差的旧固定次数，k=400 同值单元仍保持旧归档顺序。"""
    curves = {
        'single-pressure':[Segment(F(0),None,Line(F(1,3),F(389,75)))],
        'atomic-pair':[Segment(F(0),None,Line(F(1,2),F(1)))],
        'grouped-pair':[Segment(F(0),None,Line(F(1,2),F(2)))],
        'pipelined-pair':[Segment(F(0),None,Line(F(1,2),F(1,2)))]}
    monkeypatch.setattr(portfolio.pressure,'family_curves',lambda _:curves)
    record = dict(productCount=1201)
    curve=[Segment(F(0),F('1113.86'),Line(F(400),F('6338.89'))),
           Segment(F('1113.86'),None,Line(F(401),F('5225.03')))]
    family, values = portfolio.choose_family({},record,curve,F(parameter),grouped,FAMILY_CONSTANTS)
    assert family == expected
    assert values[family] == min(values.values())
    assert 'unequal-frequency' in values
    if not grouped:
        assert not {'grouped-pair','pipelined-pair'} & values.keys()


def test_candidate_portfolio_boundary_shifts_absolute_phase_only(monkeypatch):
    """有限清洁时间移位不能留下旧相位原点，也不能二次移动延迟或改变输入。"""
    witness = dict(actionTrace=[dict(start=2.,ideal=2.,phaseOrigin=1.,phaseShiftAfter=3.)],
                   phaseEvidence=dict(phaseOrigin=1.,phaseOriginSpread=0.))
    original = deepcopy(witness)

    def shifted(source, *_args, **_kwargs):
        """模拟公共边界已移动动作绝对时间的稳定契约。"""
        result = deepcopy(source)
        for row in result['actionTrace']:
            row['start'] += 110
            row['ideal'] += 110
        return result

    monkeypatch.setattr(portfolio.boundary,'attach_finite_cleaning',shifted)
    result = portfolio.attach_boundary(witness,'PreClean',110,2,20)
    assert witness == original
    assert result['actionTrace'][0] == dict(start=112.,ideal=112.,phaseOrigin=111.,phaseShiftAfter=3.)
    assert result['phaseEvidence'] == dict(phaseOrigin=111.,phaseOriginSpread=0.)


def test_candidate_portfolio_equal_optima_keep_deterministic_archive_order(monkeypatch):
    """双成员两族同值时稳定选第一个归档族；不能把某个同值名称当作唯一最优。"""
    curves = {name:[Segment(F(0),None,Line(F(0),value))] for name,value in
        (('single-pressure',F(58)),('grouped-pair',F('34.245')),
         ('atomic-pair',F(40)),('pipelined-pair',F('34.245')))}
    monkeypatch.setattr(portfolio.pressure,'family_curves',lambda _:curves)
    record = dict(productCount=1)
    family,values = portfolio.choose_family({},record,[Segment(F(0),None,Line(F(0),F(100)))],F(0),True,FAMILY_CONSTANTS)
    assert family == 'grouped-pair'
    assert values[family] == values['pipelined-pair'] == min(values.values())


def test_candidate_portfolio_reference_rejects_changed_bytes_and_traversal(tmp_path):
    """同目录原始文件绑定阻止缓存错配及跨目录替换；不依赖真实研究档案。"""
    library = tmp_path/'input.json'
    library.write_bytes(b'{}')
    index = dict(libraries={'catalog':dict(file=library.name,sha256=hashlib.sha256(b'{}').hexdigest())})
    path = tmp_path/'index.json'
    assert portfolio.read_references(index,path,('catalog',)) == {'catalog':library}
    library.write_bytes(b'{}\n')
    with pytest.raises(ValueError,match='内容已变化'):
        portfolio.read_references(index,path,('catalog',))
    index['libraries']['catalog']['file'] = '../input.json'
    with pytest.raises(ValueError,match='同目录'):
        portfolio.read_references(index,path,('catalog',))


@pytest.mark.parametrize('selected_family',[portfolio.FORMULA,portfolio.EXPLICIT_PREFIX+'fixture'])
def test_candidate_portfolio_all_categories_preserve_wac_routing(tmp_path, monkeypatch,selected_family):
    """只有四类有限清洁的并行 D 可以换核，WAC 和其它 76 类必须走原冷启动目录。"""
    record = dict(vertices=[dict(parameter='900'),dict(parameter='1100')])
    index = dict(schemaVersion=4,artifactType=portfolio.ARTIFACT_TYPE,sourceHashes={},scope=portfolio.SCOPE,
        deviceSha256='device',unequalDomain=portfolio.UNEQUAL_DOMAIN,formulaDomain=portfolio.FORMULA_DOMAIN,
        explicitDomain=portfolio.EXPLICIT_DOMAIN,explicitCurves=[])
    path = tmp_path/'index.json'
    path.write_text(json.dumps(index),encoding='utf-8')
    device = tmp_path/'device.json'
    device.write_text('{}',encoding='utf-8')
    monkeypatch.setattr(portfolio,'source_hashes',lambda:{})
    monkeypatch.setattr(portfolio,'read_references',lambda *_:dict(catalog=path,pressure=path,unequal=path,formula=path))
    monkeypatch.setattr(portfolio,'checked_inputs',lambda *_:(dict(deviceSha256='device'),{}, {}, record,None,[],{},dict(constants={},values={})))
    monkeypatch.setattr(portfolio.pressure,'DEVICE_PATH',device)
    explicit_name=portfolio.EXPLICIT_PREFIX+'fixture'
    monkeypatch.setattr(portfolio,'read_explicit_references',lambda *_:{explicit_name:path})
    monkeypatch.setattr(portfolio,'checked_explicit_curves',lambda *_:{explicit_name:(record,None,[],{},path)})
    monkeypatch.setattr(portfolio,'choose_family',lambda *_:(selected_family,{selected_family:F(1)}))
    monkeypatch.setattr(portfolio.explicit_words,'query_library',lambda *_:dict(secondsPerProduct=1))
    monkeypatch.setattr(portfolio.family_windows.formulas,'select_formula',lambda *_:{})
    monkeypatch.setattr(portfolio.family_windows,'cold_window',lambda *_:dict(secondsPerProduct=1))
    monkeypatch.setattr(portfolio,'attach_boundary',lambda witness,*_:dict(witness,adapter='new-boundary'))
    monkeypatch.setattr(portfolio.catalog,'query_catalog',lambda *_,**kwargs:dict(adapter='catalog',cold=kwargs['cold_start']))
    selected = 0
    for route in portfolio.catalog.ROUTES:
        for policy in portfolio.catalog.POLICIES:
            for cleaning in portfolio.catalog.CLEANING_TYPES:
                result = portfolio.query_portfolio(path,cleaning,route,policy,1000)
                use_new = route == 'parallel' and policy == 'D' and cleaning != 'WacClean'
                assert result['adapter'] == ('new-boundary' if use_new else 'catalog')
                assert not result['readyForDispatch'] and not result['globalOptimalityProved']
                if not use_new:
                    assert result['cold']
                selected += use_new
    assert selected == 4


@pytest.mark.parametrize('old_version',[1,2,3])
def test_candidate_portfolio_schema_migration_preserves_backup_and_semantics(tmp_path,monkeypatch,old_version):
    """三种历史格式保留原图、已有公式和备份，拒绝未来格式和借迁移替换原图。"""
    own=Path(portfolio.__file__).relative_to(portfolio.ROOT).as_posix()
    full_name=Path(portfolio.full.__file__).relative_to(portfolio.ROOT).as_posix()
    current_hashes={own:'b'*64,full_name:'c'*64,'dependency.py':'d'*64,'formula-proof.py':'f'*64}
    monkeypatch.setattr(portfolio,'source_hashes',lambda:dict(current_hashes))
    monkeypatch.setattr(portfolio,'legacy_dependency_hashes',lambda:{full_name:'c'*64,'dependency.py':'d'*64})
    monkeypatch.setattr(portfolio.family_windows,'source_hashes',lambda:{'formula-proof.py':'f'*64})
    references={}
    for name in ('catalog','pressure',portfolio.UNEQUAL):
        target=tmp_path/(name+'.json')
        target.write_bytes(b'{}')
        references[name]=dict(file=target.name,sha256=hashlib.sha256(b'{}').hexdigest())
    old=dict(schemaVersion=old_version,artifactType=portfolio.ARTIFACT_TYPE,deviceSha256='device',scope=portfolio.SCOPE,
        unequalDomain=dict(start='900',end='1100',endpoints='closed',routeName='parallel',
            loadlockPolicy='D',cleaning='finite-boundaries-only'),libraries=references,
        sourceHashes={own:'a'*64,'dependency.py':'d'*64},
        summary=dict(categories=80,globallyCertifiedCompleteCategories=0))
    if old_version>=2:
        old['unequalDomain']=portfolio.UNEQUAL_DOMAIN
        old['sourceHashes'][full_name]='c'*64
    formula_path=tmp_path/'formula.json';formula_path.write_bytes(b'{}')
    if old_version==3:
        old['formulaDomain']=portfolio.FORMULA_DOMAIN
        old['libraries'][portfolio.FORMULA]=dict(file=formula_path.name,sha256=hashlib.sha256(b'{}').hexdigest())
        old['sourceHashes']['formula-proof.py']='f'*64
    path=tmp_path/'old.json'
    data=json.dumps(old).encode()
    path.write_bytes(data)
    full_path=tmp_path/('full.json' if old_version==1 else references[portfolio.UNEQUAL]['file'])
    if old_version==1:full_path.write_text(json.dumps(dict(graph=references[portfolio.UNEQUAL])),encoding='utf-8')
    new=deepcopy(old)
    new.update(schemaVersion=4,sourceHashes=current_hashes,unequalDomain=portfolio.UNEQUAL_DOMAIN,
        formulaDomain=portfolio.FORMULA_DOMAIN,explicitDomain=portfolio.EXPLICIT_DOMAIN,explicitCurves=[])
    new['libraries'][portfolio.UNEQUAL]=dict(file=full_path.name,sha256=hashlib.sha256(full_path.read_bytes()).hexdigest())
    new['libraries'][portfolio.FORMULA]=dict(file=formula_path.name,sha256=hashlib.sha256(formula_path.read_bytes()).hexdigest())
    monkeypatch.setattr(portfolio,'build_portfolio',lambda *_:deepcopy(new))
    monkeypatch.setattr(portfolio.unequal,'checked_record',lambda _:(dict(vertices=[
        dict(parameter='900'),dict(parameter='1100')]),None))
    result=portfolio.migrate_portfolio(path,full_path,formula_path)
    assert path.read_bytes()==data
    backup=path.with_name(path.name+f'.schema{old_version}.backup')
    assert backup.read_bytes()==data
    assert result['migration']['sourceSha256']==hashlib.sha256(data).hexdigest()
    assert portfolio.migrate_portfolio(path,full_path,formula_path)==result
    migrated=tmp_path/'new.json'
    migrated.write_text(json.dumps(result),encoding='utf-8')
    assert portfolio.migrate_portfolio(migrated,full_path,formula_path)==result
    newer=deepcopy(old)
    newer['schemaVersion']=5
    path.write_text(json.dumps(newer),encoding='utf-8')
    with pytest.raises(ValueError,match='迁移版本'):
        portfolio.migrate_portfolio(path,full_path,formula_path)
    path.write_bytes(data)
    backup.write_bytes(b'other content')
    with pytest.raises(ValueError,match='备份已有不同内容'):
        portfolio.migrate_portfolio(path,full_path,formula_path)
    backup.write_bytes(data)
    if old_version==1:
        full_path.write_text(json.dumps(dict(graph=dict(file='other.json',sha256='e'*64))),encoding='utf-8')
        with pytest.raises(ValueError,match='原图不一致'):portfolio.migrate_portfolio(path,full_path,formula_path)
    else:
        other=tmp_path/'other.json';other.write_bytes(b'{}')
        with pytest.raises(ValueError,match='不能替换'):portfolio.migrate_portfolio(path,other,formula_path)
    with pytest.raises(ValueError,match='格式'):
        portfolio.query_portfolio(path,'PreClean','parallel','D',1000)
