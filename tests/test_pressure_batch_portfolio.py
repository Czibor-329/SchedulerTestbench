"""压力批组合索引的动作权限、精确切换和不可变引用边界。

最小协议库不冒充物理图；各族 MoveList 校验由其独立集成测试覆盖。
"""
from copy import deepcopy
import json

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import pressure_batch_portfolio as portfolio
from prototypes.loadlock_research.parametric_reference_schedules import ROUTES


@pytest.fixture
def pressure_portfolio_files(tmp_path, monkeypatch):
    """构造单片 10、双成员 p+2、逐片 p+4、流水 p/2+3，覆盖权限和三族接替。"""
    segment = dict(start='0', end=None, slope='0', intercept='10', criticalEdges=[], candidate='single')
    product = dict(schemaVersion=1, artifactType=portfolio.single.ARTIFACT_TYPE,
        deviceSha256='fixture-device', sourceHashes=portfolio.single.source_hashes(),
        scope=dict(job='infinite-single-PJob', parameter='equal process seconds p >= 0'),
        rows=[dict(id='single')], summary=dict(configurations=16, certified=16),
        envelopes=[dict(routeName=route, loadlockPolicy=policy, segments=[segment])
                   for route in ROUTES for policy in ('F', 'R', 'X', 'D')])
    paired = dict(schemaVersion=1, artifactType=portfolio.pair.ARTIFACT_TYPE,
        deviceSha256='fixture-device', sourceHashes=portfolio.pair.source_hashes(),
        scope=dict(**portfolio.BASE_SCOPE, firstLock='LA', pressureBatch=2, lockAccess='grouped-two-members'),
        envelopes=[dict(routeName='parallel', loadlockPolicy='D',
            segments=[dict(segment, slope='1', intercept='2', candidate='pair')])])
    atomic = deepcopy(paired)
    atomic.update(artifactType=portfolio.atomic.ARTIFACT_TYPE, sourceHashes=portfolio.atomic.source_hashes())
    atomic['scope']['lockAccess'] = 'individual'
    atomic['envelopes'][0]['segments'][0].update(intercept='4', candidate='atomic')
    pipeline = deepcopy(paired)
    pipeline.update(artifactType=portfolio.pipeline.ARTIFACT_TYPE, sourceHashes=portfolio.pipeline.source_hashes())
    pipeline['envelopes'][0]['segments'][0].update(slope='1/2', intercept='3', candidate='pipeline')
    paths = [tmp_path / name for name in ('single.json', 'pair.json', 'atomic.json', 'pipeline.json', 'portfolio.json')]
    for path, payload in zip(paths, (product, paired, atomic, pipeline)):
        path.write_text(json.dumps(payload), encoding='utf-8')
    index = portfolio.build_portfolio(*paths[:4])
    paths[-1].write_text(json.dumps(index), encoding='utf-8')
    device_path = tmp_path / 'device.json'
    device_path.write_text('{}', encoding='utf-8')
    monkeypatch.setattr(portfolio, 'DEVICE_PATH', device_path)
    monkeypatch.setattr(portfolio, 'read_timing', lambda _: (None, 'fixture-device'))
    return paths, index


def test_pressure_portfolio_obeys_grouped_access_and_exact_crossing(pressure_portfolio_files, monkeypatch):
    """未允许双成员动作时不选它；允许时在精确交点切换，保留族初态契约。"""
    paths, index = pressure_portfolio_files
    calls = []

    def single_query(*args):
        """替代图实例化，仅观测索引路由；故意返回可派发以测试上层强制研究边界。"""
        calls.append(portfolio.SINGLE)
        return dict(secondsPerProduct=10., searchCalls=0, readyForDispatch=True)

    def pair_query(payload, parameter):
        """提供协议曲线的实例数值，物理正确性不由本夹具声称。"""
        calls.append(portfolio.PAIR)
        return dict(secondsPerProduct=float(parameter + 2), searchCalls=0, readyForDispatch=True)

    def atomic_query(payload, parameter):
        """逐片两片仍是双片压力批，权限关闭时必须保留此独立候选。"""
        calls.append(portfolio.ATOMIC)
        return dict(secondsPerProduct=float(parameter + 4), searchCalls=0, readyForDispatch=True)

    def pipeline_query(payload, parameter):
        """流水在双成员分支中跨过两片族后成为最优，直到与单片交叉。"""
        calls.append(portfolio.PIPELINE)
        return dict(secondsPerProduct=float(parameter / 2 + 3), searchCalls=0, readyForDispatch=True)

    monkeypatch.setattr(portfolio.single, 'query_selection', single_query)
    monkeypatch.setattr(portfolio.pair, 'query_library', pair_query)
    monkeypatch.setattr(portfolio.atomic, 'query_library', atomic_query)
    monkeypatch.setattr(portfolio.pipeline, 'query_library', pipeline_query)
    for allowed, parameter, expected in ((False, '0', portfolio.ATOMIC), (False, '5.999', portfolio.ATOMIC),
                                         (False, '6', portfolio.SINGLE), (True, '1.999', portfolio.PAIR),
                                         (True, '2.001', portfolio.PIPELINE), (True, '13.999', portfolio.PIPELINE),
                                         (True, '14', portfolio.SINGLE), (True, '1000', portfolio.SINGLE)):
        result = portfolio.query_portfolio(paths[-1], parameter, allow_grouped_access=allowed)
        assert calls[-1] == result['selectedFamily'] == expected
        assert not result['readyForDispatch']
        assert result['boundaryContract'] == portfolio.BOUNDARY_CONTRACTS[expected]
    with pytest.raises(ValueError, match='布尔值'):
        portfolio.query_portfolio(paths[-1], '0', allow_grouped_access=1)
    damaged = deepcopy(index)
    damaged['envelopes'][0]['segments'][0]['candidate'] = portfolio.PAIR
    paths[-1].write_text(json.dumps(damaged), encoding='utf-8')
    with pytest.raises(ValueError, match='动作权限'):
        portfolio.query_portfolio(paths[-1], '0')


def test_pressure_portfolio_rejects_stale_unselected_family(pressure_portfolio_files, monkeypatch):
    """另一族也参与最小值比较，源码或文件过期必须拒绝，不能静默沿用旧交点。"""
    paths, index = pressure_portfolio_files
    with monkeypatch.context() as patch:
        patch.setattr(portfolio.pair, 'source_hashes', lambda: {'different-model': 'changed'})
        with pytest.raises(ValueError, match='底层库'):
            portfolio.query_portfolio(paths[-1], '0')
    paths[1].write_text(paths[1].read_text(encoding='utf-8') + '\n', encoding='utf-8')
    with pytest.raises(ValueError, match='内容已变化'):
        portfolio.query_portfolio(paths[-1], '0')


@pytest.mark.parametrize('old_version', [1, 2], ids=['two-families', 'three-families'])
def test_pressure_portfolio_migration_preserves_backup_and_is_idempotent(pressure_portfolio_files, old_version):
    """版本 1、2 的旧数值须能重现，迁移保留原始字节且重复执行不改变版本 3。"""
    paths, index = pressure_portfolio_files
    old = deepcopy(index)
    old['schemaVersion'] = old_version
    old['sourceHashes'] = {'historical-query-module': 'historical-hash'}
    removed = (portfolio.PIPELINE, portfolio.ATOMIC) if old_version == 1 else (portfolio.PIPELINE,)
    for name in removed:
        del old['libraries'][name]
        del old['scope']['boundaryContracts'][name]
    libraries = {name: json.loads(path.read_bytes()) for name, path in
                 zip((portfolio.SINGLE, portfolio.PAIR, portfolio.ATOMIC)[:old_version + 1], paths)}
    curves = portfolio.family_curves(libraries)
    old['envelopes'] = [dict(allowGroupedAccess=allowed, segments=list(map(portfolio.serialize_segment,
        portfolio.lower_envelope(curves if allowed else {name: curve for name, curve in curves.items() if name != portfolio.PAIR}))))
        for allowed in (False, True)]
    source = paths[-1].with_name('legacy.json')
    original_bytes = json.dumps(old, ensure_ascii=False).encode('utf-8')
    source.write_bytes(original_bytes)
    migrated = portfolio.migrate_portfolio(source, paths[2], paths[3])
    assert migrated['schemaVersion'] == 3
    assert migrated['envelopes'] == index['envelopes']
    backup = source.with_name(source.name + f'.schema{old_version}.backup')
    assert backup.read_bytes() == source.read_bytes() == original_bytes
    assert portfolio.migrate_portfolio(source, paths[2], paths[3]) == migrated
    paths[-1].write_text(json.dumps(migrated), encoding='utf-8')
    assert portfolio.migrate_portfolio(paths[-1], paths[2], paths[3]) == migrated
    backup.write_bytes(b'different archive')
    with pytest.raises(ValueError, match='备份路径'):
        portfolio.migrate_portfolio(source, paths[2], paths[3])
    for field, value, error in (('schemaVersion', 4, '格式版本'), ('envelopes', [], '无法重现')):
        damaged = dict(old, **{field: value})
        source.write_text(json.dumps(damaged), encoding='utf-8')
        with pytest.raises(ValueError, match=error):
            portfolio.migrate_portfolio(source, paths[2], paths[3])
