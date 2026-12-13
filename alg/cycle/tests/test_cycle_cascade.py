"""级联的外锁压力批、Dummy 归库和不可行时间上限回归。"""

import pytest

from src.strategy.scheduler import start_schedule_by_cycle, CycleUnsupportedInputError
from src.planning.limits import find_impossible_time_limit
from tests.support import cascade_builders as cascade
from tests.support.events import replay_move_list


@pytest.mark.parametrize("dummy_wac", [False, True], ids=["dummy", "dummy-wac"])
def test_dedicated_cascade_drains_dummy_prefix_before_product_batch(dummy_wac):
    """两片外锁保留独立 Dummy 尾批，真实单片桥与产品供片不互锁。"""
    problem = cascade.cascade_dummy_problem(5, visits_per_chamber=1, dummy_wac=dummy_wac,
                                            downstream=("PM3", "PM4"))
    for wafer in problem.wafers:
        for stage in wafer.stages:
            if stage.stage_type == "loadlock" and stage.chamber in {"LA", "LB"}:
                stage.chamber = "LA" if stage.ll_type == "entry" else "LB"
                stage.cands = [stage.chamber]
                stage.slot_options_by_chamber = {stage.chamber: (1, 2)}
    result = start_schedule_by_cycle(problem)
    events = replay_move_list(problem, result.machine_moves)
    for wafer in problem.wafers:
        assert events.final_locations[wafer.mat_id] == (wafer.stages[-1].chamber, wafer.stages[-1].slot + 1)
    assert all(len(event.occupied_material_ids) <= 1 for event in events.pressures
               if event.station in {"UBR", "DBR"})
    assert any(len(event.occupied_material_ids) == 2 for event in events.pressures
               if event.station in {"LA", "LB"})


@pytest.mark.parametrize("constraint,limit,expected", [
    ("residency", 2.0, "residency-infeasible"),
    ("qtime", 1.0, "qtime-infeasible"),
])
def test_cascade_rejects_provably_impossible_time_limit(constraint, limit, expected):
    """只拒绝必要动作下界已超限的输入，不能靠取消检查获得通过。"""
    problem = cascade.cascade_problem(2)
    stage = next(stage for stage in problem.wafers[0].stages if stage.stage_type == "process")
    setattr(stage, constraint, limit)
    violation = find_impossible_time_limit(problem)
    assert violation.reason == expected
    assert violation.minimum > violation.limit
    with pytest.raises(CycleUnsupportedInputError) as error:
        start_schedule_by_cycle(problem)
    assert error.value.reason == expected


def test_optimistic_time_bound_does_not_certify_schedule_feasibility():
    """未发现物理矛盾仍保留有限时间模板的明确适用边界。"""
    problem = cascade.cascade_problem(2)
    stage = next(stage for stage in problem.wafers[0].stages if stage.stage_type == "process")
    stage.residency = 100.0
    assert find_impossible_time_limit(problem) is None
    with pytest.raises(CycleUnsupportedInputError) as error:
        start_schedule_by_cycle(problem)
    assert error.value.reason == "residency-not-supported"


def test_dummy_return_buffers_preserve_each_inventory_return_before_reuse():
    """普通 Buffer 不截断 Dummy 单趟，后继任务未发片也不能阻止旧趟归库。"""
    problem = cascade.reused_parallel_dummy_problem(5, return_buffers=True)
    result = start_schedule_by_cycle(problem)
    events = replay_move_list(problem, result.machine_moves)
    for wafer in problem.wafers:
        assert events.final_locations[wafer.mat_id] == (wafer.stages[-1].chamber, wafer.stages[-1].slot + 1)
    for wafer in problem.wafers[5:]:
        path = [event.station for event in events.transfers
                if event.operation == "place" and event.placed_material == wafer.mat_id]
        assert path[-1] == "DummyPort"
        assert any(name.startswith("Cooler") for name in path)
