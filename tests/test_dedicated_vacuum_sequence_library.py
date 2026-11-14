"""动作序列库的免搜索重放与指纹边界，不依赖真实设备或优化器。"""
import pytest
from tests.support.dedicated_vacuum_builders import dedicated_problem
from src.schedule.strategies.cycle.dedicated_services import DedicatedServiceMachine
import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.dedicated_vacuum_search import vacuum_search
from prototypes.dedicated_vacuum_search.sequence_library import read_trace, save_trace


def test_archived_trace_replays_without_search_and_rejects_wrong_source(tmp_path, monkeypatch):
    """归档后禁用搜索仍生成同一物理计划；旧源码指纹必须拒绝。"""
    problem = dedicated_problem(3,include_aligner=True)
    moves, trace, statistics = vacuum_search.search_schedule(DedicatedServiceMachine(problem))
    path = tmp_path/'sequence.json'
    save_trace(path,'current-source',trace,statistics)
    loaded = read_trace(path,'current-source')

    def reject_search(*args,**kwargs):
        """在重放阶段调用搜索即判失败。"""
        raise AssertionError('在线不应搜索')

    monkeypatch.setattr(vacuum_search,'choose_vacuum',reject_search)
    repeated, _, stats = vacuum_search.search_schedule(DedicatedServiceMachine(problem),replay=loaded)
    assert repeated==moves and stats['expanded']==0 and stats['replay']
    with pytest.raises(ValueError,match='指纹'):
        read_trace(path,'stale-source')
    with pytest.raises(ValueError,match='不同搜索轨迹'):
        save_trace(path,'current-source',trace[:-1],statistics)
