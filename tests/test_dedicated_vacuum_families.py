"""单进单出两序列族的边界：整代选优、连续双取及禁止其它锁拓扑。"""
import pytest
from tests.support.dedicated_vacuum_builders import dedicated_problem
from src.schedule.strategies.cycle.dedicated_services import DedicatedServiceMachine
from src.schedule.strategies.cycle.dedicated_sequences import (
    BACKWARD, FAMILIES, dedicated_locks, rollout_family, search_family_schedule,
)
from src.schedule.core.replay import validate_move_list


def test_two_complete_candidates_and_backward_batch_pick(monkeypatch):
    """两个完整候选独立比较；backward 不使用 Swap，入口双取不必写死片号。"""
    problem = dedicated_problem(3,include_aligner=True)
    original = DedicatedServiceMachine(problem)
    selected = search_family_schedule(original)
    moves, trace, statistics = selected.moves, selected.trace, selected.statistics
    assert original.revision == 0
    assert statistics['candidateCount']==2 and statistics['expanded']==0
    assert {row['family'] for row in statistics['candidates']}==set(FAMILIES)
    passed = [row for row in statistics['candidates'] if row['status']=='passed']
    assert len(passed)==2
    assert max(move['EndTime'] for move in moves)==min(row['makespan'] for row in passed)
    assert not validate_move_list(problem,moves,original._initial_state)
    replayed = search_family_schedule(DedicatedServiceMachine(problem),
        replay=trace,family=statistics['selectedFamily'])
    assert replayed.moves==moves and replayed.statistics['candidateCount']==0 and replayed.statistics['replay']
    _, backward = rollout_family(DedicatedServiceMachine(problem),BACKWARD,'LA')
    vacuum = [action for action in backward if action[1]=='VTR']
    assert all(action[0]!='swap' for action in vacuum)
    assert any(first[0]==second[0]=='pick' and first[3]==second[3]=='LA'
               for first,second in zip(vacuum,vacuum[1:]))


def test_same_lock_is_outside_optimization_scope():
    """共用进出锁不得误入两序列族优化。"""
    problem = dedicated_problem(2)
    for wafer in problem.wafers:
        for stage in wafer.stages:
            if stage.ll_type=='exit':
                stage.chamber='LA'
    with pytest.raises(ValueError,match='同一 LoadLock'):
        dedicated_locks(DedicatedServiceMachine(problem))
