"""稳态组合目录的完整性、清洁路由和本地文件绑定契约。

最小库只验证目录协议；候选图与真实物理可行性由各研究库的集成验收负责。
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import steady_sequence_catalog as catalog


@pytest.fixture
def minimal_catalog_files(tmp_path):
    """生成设备相同、16 组完整且声称限定域完成的最小协议库，不冒充物理夹具。"""
    source = Path(catalog.__file__)
    rows = [dict(id=f'{route}:{policy}', metadata={'cleaning_config': {'threshold': 2, 'seconds': 110}})
            for route in catalog.ROUTES for policy in catalog.POLICIES]
    envelopes = [dict(routeName=route, loadlockPolicy=policy, segments=[{'candidate': f'{route}:{policy}'}])
                 for route in catalog.ROUTES for policy in catalog.POLICIES]
    payload = dict(schemaVersion=1, deviceSha256='fixture-device', rows=rows, envelopes=envelopes,
                   sourceHashes={catalog.CATALOG_SOURCE: hashlib.sha256(source.read_bytes()).hexdigest()},
                   scope=dict(job='infinite-single-PJob', parameter='equal process seconds p >= 0'),
                   summary=dict(configurations=16, certified=16))
    paths = {}
    for name, kind in [('wac', catalog.wac.FREE_EXCHANGE_ARTIFACT_TYPE), ('product', catalog.product.ARTIFACT_TYPE)]:
        path = tmp_path / f'{name}.json'
        path.write_text(json.dumps(dict(**payload, artifactType=kind)), encoding='utf-8')
        paths[name] = path
    return paths


def test_catalog_routes_all_five_types_without_claiming_startup_or_dispatch(minimal_catalog_files, monkeypatch):
    """80 个组合必须唯一且完整；四类边界清洁共享产品核，WAC 独立，任何返回都不自动派发。"""
    paths = minimal_catalog_files
    result = catalog.build_catalog(paths['wac'], paths['product'])
    assert len({(e['routeName'], e['loadlockPolicy'], e['cleaning']) for e in result['entries']}) == 80
    path = paths['wac'].parent / 'catalog.json'
    path.write_text(json.dumps(result), encoding='utf-8')
    routed = []

    def capture_query(payload, *args):
        """仅记录目录选择的库，图认证与 MoveList 校验由独立能力测试承担。"""
        routed.append(payload['artifactType'])
        return dict(searchCalls=0, readyForDispatch=True)

    monkeypatch.setattr(catalog.wac, 'query_wac', capture_query)
    monkeypatch.setattr(catalog.product, 'query_product_cycle', capture_query)
    for cleaning in catalog.CLEANING_TYPES:
        query = catalog.query_catalog(path, None, None, 'fixture-device', cleaning, 'single', 'F', 35)
        assert not query['readyForDispatch'] and not query['boundaryObligationsValidated']
        assert routed[-1] == (catalog.wac.FREE_EXCHANGE_ARTIFACT_TYPE if cleaning == 'WacClean' else catalog.product.ARTIFACT_TYPE)
    with pytest.raises(ValueError, match='周期 WAC 冷启动要求零计数守恒索引'):
        catalog.query_catalog(path, None, None, 'fixture-device', 'WacClean', 'single', 'F', 35, cold_start=True)
    with pytest.raises(ValueError, match='设备不匹配'):
        catalog.query_catalog(path, None, None, 'other-device', 'WacClean', 'single', 'F', 35)
    paths['wac'].write_text(paths['wac'].read_text(encoding='utf-8') + '\n', encoding='utf-8')
    with pytest.raises(ValueError, match='内容已变化'):
        catalog.query_catalog(path, None, None, 'fixture-device', 'WacClean', 'single', 'F', 35)
    damaged = deepcopy(result)
    damaged['libraries']['product']['file'] = '../product.json'
    path.write_text(json.dumps(damaged), encoding='utf-8')
    with pytest.raises(ValueError, match='同目录'):
        catalog.query_catalog(path, None, None, 'fixture-device', 'DummyWAC', 'single', 'F', 35)


@pytest.mark.parametrize('damage', ['missing-group', 'unfinished', 'device', 'dangling-candidate'])
def test_catalog_refuses_incomplete_or_mismatched_libraries(minimal_catalog_files, damage):
    """目录只能引用组合齐全且证据闭合的同设备库，不把缺失、未决或悬空引用当作成功。"""
    paths = minimal_catalog_files
    payload = json.loads(paths['product'].read_text(encoding='utf-8'))
    if damage == 'missing-group':
        payload['envelopes'].pop()
    elif damage == 'unfinished':
        payload['summary']['certified'] -= 1
    elif damage == 'device':
        payload['deviceSha256'] = 'other-device'
    else:
        payload['envelopes'][0]['segments'][0]['candidate'] = 'missing'
    paths['product'].write_text(json.dumps(payload), encoding='utf-8')
    with pytest.raises(ValueError):
        catalog.build_catalog(paths['wac'], paths['product'])


def test_catalog_routes_wac_startup_through_conservation_query(minimal_catalog_files, monkeypatch):
    """目录协议保留请求片数，并且只有守恒查询结果进入 WAC 导出，不能调用产品核代替。"""
    paths = minimal_catalog_files
    result = catalog.build_catalog(paths['wac'], paths['product'])
    payload = json.loads(paths['wac'].read_bytes())
    payload['artifactType'] = catalog.admission.ARTIFACT_TYPE
    paths['wac'].write_text(json.dumps(payload), encoding='utf-8')
    result['libraries']['wac'].update(artifactType=payload['artifactType'],
        sha256=hashlib.sha256(paths['wac'].read_bytes()).hexdigest())
    path = paths['wac'].parent/'catalog.json'
    path.write_text(json.dumps(result), encoding='utf-8')
    # 本例仅测试目录路由；准入与物理证据由 WAC 模块的真实图场景覆盖。
    def query_admitted(data, *args):
        """用有标识的查询结果证明实际执行了准入入口。"""
        assert data['artifactType'] == catalog.admission.ARTIFACT_TYPE
        return dict(admissionChecked=True)

    def export_wac(query, timing, route, policy, count):
        """记录守恒结果及有限批量参数穿过目录边界。"""
        assert query['admissionChecked']
        assert (route,policy,count) == ('single','F',1)
        return dict(searchCalls=0,readyForDispatch=False,waferCount=count)

    monkeypatch.setattr(catalog.admission,'query_index',query_admitted)
    monkeypatch.setattr(catalog.wac_cold_start,'export_cold_start',export_wac)
    queried = catalog.query_catalog(path,None,None,'fixture-device','WacClean','single','F',0,cold_start=True,wafer_count=1)
    assert queried['boundaryObligationsValidated'] and queried['waferCount'] == 1
    assert not queried['readyForDispatch']
