"""固定大气批服务的物理边界：双片切压、合法尾批、Aligner 与分支隔离。"""
import pytest
from tests.support.dedicated_vacuum_builders import dedicated_problem
from src.schedule.strategies.cycle.dedicated_services import DedicatedServiceMachine
import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.dedicated_vacuum_search.vacuum_search import search_schedule
from src.schedule.core.replay import validate_move_list


@pytest.mark.parametrize('wafer_count,include_aligner', [(2,False),(3,True)],
                         ids=['full-pair','odd-tail-with-aligner'])
def test_pressure_batches_and_original_slot_return(wafer_count, include_aligner):
    """两片和奇数尾批都完成原槽回盒，满批只能输出一次两片切压。"""
    problem = dedicated_problem(wafer_count,include_aligner=include_aligner)
    machine = DedicatedServiceMachine(problem)
    moves, trace, stats = search_schedule(machine)
    assert machine._is_done() and not validate_move_list(problem,moves,machine._initial_state)
    for lock in ('LA','LB'):
        batches = [m['MatIDList'] for m in moves if m['MoveType']==10 and m.get('Station')==lock and m.get('MatIDList')]
        assert [len(members) for members in batches] == ([2] if wafer_count==2 else [2,1])
    assert all(machine.state.Materials[n].CurrentModuleName=='LP' and machine.state.Materials[n].SlotID==n+1
               for n in range(wafer_count))
    assert all(action[0]!='swap' for action in trace if action[1]=='ATR')


def test_branch_preserves_fixed_queue_and_does_not_mutate_parent():
    """搜索复制后推进大气原子动作，不得改变父分支的游标、物料和历史。"""
    machine = DedicatedServiceMachine(dedicated_problem(2))
    action = machine.eligible_actions()[0]
    cloned = machine.fork(include_history=False,share_input_metadata=True)
    cloned._current_actions = dict(machine._current_actions)
    cloned._current_primitive_actions = dict(machine._current_primitive_actions)
    cloned.apply_action(action.action_id)
    assert machine.atmosphere_batch is None and machine.revision==0
    assert cloned.atmosphere_batch[0]=='feed' and cloned.revision==1
    assert machine.state.Materials[0].CurrentModuleName=='LP'
