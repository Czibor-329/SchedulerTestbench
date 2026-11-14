"""固定大气服务下真空候选的 WAC 选腔边界、双锁压力批及重入次数。"""

from copy import deepcopy

import pytest

from app.backend import bootstrap

pytest.importorskip("src.model", reason="需配置独立 Cycle 仓库才能执行领域候选测试")

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.pjob_cycle_search.case_matrix import derive_case
from prototypes.pjob_cycle_search.candidate_sequences import get_specification, process_choices, rollout_candidate
from prototypes.pjob_cycle_search.fixed_services import CandidateMachine
from tests.support.pjob_candidate_builders import candidate_problem
from src.schedule.core.protocol import PROCESS_MOVE, PRE_PREPARE_MOVE


@pytest.mark.parametrize("policy", ["dedicated-entry-exit", "shared-bidirectional"])
@pytest.mark.parametrize("route_kind,visits", [("single-node",1),("parallel",1),("serial",2),("mixed",2),("reentrant",4)])
@pytest.mark.parametrize("wac", [0,2])
def test_serial_candidate_preserves_real_visits_and_pressure_policy(policy, route_kind, visits, wac):
    """奇数尾批、单片共享锁和重入重复访问均完成原任务；WAC 不改变路线。"""
    problem = candidate_problem(3, policy=policy, route_kind=route_kind, wac_threshold=wac)
    specification = get_specification("serial-forward")
    machine = CandidateMachine(deepcopy(problem), policy=policy, specification=specification)
    initial = machine.fork(include_history=True)
    moves, trace, _ = rollout_candidate(machine, specification)
    assert machine._is_done()
    assert sum(len(move.get("MatIDList") or []) for move in moves if move.get("MoveType") == PROCESS_MOVE) == 3 * visits
    assert all(len(move.get("MatIDList") or []) <= (1 if policy == "shared-bidirectional" else 2)
               for move in moves if move.get("MoveType") == PRE_PREPARE_MOVE)
    replay_moves, replay_trace, _ = rollout_candidate(initial, specification, replay=trace)
    assert replay_trace == trace
    assert replay_moves == moves


def test_wac_assignment_is_retained_when_vacuum_word_changes():
    """WAC 带账本承诺时沿用正式 PM，NoClean 才参与反向选腔候选。"""
    specification = get_specification("forward-reverse")
    problem = candidate_problem(2, wac_threshold=2)
    wafer = problem.wafers[0]
    wafer.stages[2].chamber = "PM2"
    assert process_choices(wafer, 2, specification) == ("PM2",)
    wafer.stages[2].clean_trigger = 0
    assert process_choices(wafer, 2, specification) == ("PM3",)


@pytest.mark.parametrize("policy,locks", [("dedicated-entry-exit", (("LA",),("LB",))),
                                          ("shared-bidirectional", (("LA","LB"),("LA","LB")))])
def test_derived_noclean_keeps_box_and_processing_and_removes_clean_obligations(policy, locks):
    """纯输入派生不改来源；禁用清洁删除引用而不是把 WAC 时间改成零。"""
    stage = lambda step, names: dict(stepId=step, visits=[dict(stationName=name, slotIds="1", processTime=123)
                                                         for name in names], afterCleanRefs=["W"])
    plan = dict(routes=[dict(name="R", stages=[stage(1,["LA"]),stage(2,["PM1"]),stage(3,["LB"])])],
        rounds=[dict(cjobs=[dict(cjobCycle=4, pjobs=[dict(routeRef="R", waferCount=25,
            routeConfig=dict(stages={"1":dict(slotIds="1"),"2":dict(processTime=123,afterCleanRefs=["W"]),
                                     "3":dict(slotIds="1")}))])])],
        cleans=[dict(id="W",cleanType="wacclean",time=7,count=5)])
    source = dict(id="source-test",schemaVersion=9,times=[0])
    frozen = deepcopy(plan)
    case, routes = derive_case(plan,source,"single-node",policy,"noclean",1)
    assert plan == frozen
    assert case["cleans"] == []
    assert routes[0]["stages"][1]["visits"][0]["processTime"] == 123
    job = case["rounds"][0]["cjobs"][0]["pjobs"][0]
    assert job["waferCount"] == 25
    assert case["rounds"][0]["cjobs"][0]["cjobCycle"] == 4
    assert job["routeConfig"]["stages"]["2"]["afterCleanRefs"] == []
    assert tuple(tuple(visit["stationName"] for visit in routes[0]["stages"][index]["visits"])
                 for index in (0,2)) == locks
    assert all(visit["slotIds"] == "1,2" for index in (0,2) for visit in routes[0]["stages"][index]["visits"])
