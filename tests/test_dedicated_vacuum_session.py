"""研究标准会话的现场恢复边界：Running Swap 投影和真实位置不一致拒绝。"""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from app.backend import bootstrap
from app.backend.execution import run_state
import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.dedicated_vacuum_search.infer import scheduler
from src.schedule.core.move_fields import SWAP_MOVE, PROCESS_MOVE
from tests.support.dedicated_vacuum_builders import dedicated_problem
from src.schedule.strategies.cycle.dedicated_services import DedicatedServiceMachine


@pytest.mark.parametrize('kind,accepted',[(SWAP_MOVE,True),(PROCESS_MOVE,False)],
                         ids=['declared-running-swap-projection','other-running-move-is-not-exempt'])
def test_snapshot_location_is_checked_except_running_swap(monkeypatch,kind,accepted):
    """仅企业协议已投影的 Running Swap 成员可与完成前位置不同，其它差异必须拒绝。"""
    material=SimpleNamespace(CurrentModuleName='PM',SlotID=1)
    tracker=SimpleNamespace(_executed={},running_move_ids={4},state=SimpleNamespace(Materials={0:material}))
    runtime=SimpleNamespace(_tracker=tracker,_current_plan=[dict(MoveID=4,MoveType=kind,MatIDList=[0])],
                            apply_move_states=Mock())
    monkeypatch.setattr(scheduler.api,'_RUNTIME',runtime)
    monkeypatch.setattr(run_state,'_planned_events',lambda *args,**kwargs:[])
    incoming=dict(CurrentTime=5,Materials=[dict(ID=0,CurrentModuleName='VTR',SlotID=2)])
    if accepted:
        scheduler.restore_fixed_execution_history(incoming)
    else:
        with pytest.raises(ValueError,match='真实快照不一致'):
            scheduler.restore_fixed_execution_history(incoming)


def test_reloaded_state_boundary_keeps_actual_held_material(tmp_path,monkeypatch):
    """跨加载代的正式快照必须保留 VTR 持片，不能误按空机重新构造。"""
    problem = dedicated_problem(1)
    machine = DedicatedServiceMachine(problem)
    machine.state.move_material(0,'VTR',1)
    machine.state.Materials[0].step_id=1
    foreign_state = SimpleNamespace(to_update=machine.state.to_update)
    monkeypatch.setenv('CT_DEDICATED_SEARCH_MODE','train')
    monkeypatch.setenv('CT_DEDICATED_SEARCH_KIND','families')
    monkeypatch.setenv('CT_DEDICATED_SEARCH_LIBRARY',str(tmp_path/'library'))
    def inspect_boundary(restored,**kwargs):
        """仅检查正式输入边界，排程正确性由序列族的独立场景覆盖。"""
        assert restored.state.Materials[0].CurrentModuleName=='VTR'
        assert restored.state.robots['VTR'].hands[1].material_id==0
        assert restored.state.stations['LP'].slots[1].material is None
        return SimpleNamespace(moves=[],trace=[],statistics=dict(expanded=0,selectedFamily='forward-swap'))
    monkeypatch.setattr(scheduler,'search_family_schedule',inspect_boundary)
    rescheduler = scheduler.DedicatedVacuumRescheduler.__new__(scheduler.DedicatedVacuumRescheduler)
    moves = rescheduler._schedule_segment(problem,foreign_state,0)
    assert moves==[]
