"""Cycle 产品重入的多 PM 相位、重复工序身份与清洁访问回归。

原先覆盖不同工序候选交叠的提前拒绝；现验证合法重入仍满足手槽、压力、
原槽回盒与完整工序顺序。
"""

from collections import Counter
from copy import deepcopy
from types import SimpleNamespace

import pytest

from src.model import Wafer
from tests.support.events import replay_move_list
from src.machine.state import MachineState, SlotPhase, SlotState
from src.runtime.reschedule import _trim_wafer
from src import config
from src.planning.pressure import assign_batch_slots
from src.planning.flow import CycleOccupancy
from src.strategy.scheduler import start_schedule_by_cycle
from tests.support.cycle_builders import cycle_problem, dedicated_cycle_problem
from tests.support import cycle_builders as builders
from tests.support.cascade_builders import repeated_cascade_problem


REENTRY_ROUTES = (
    (("PM1",), ("PM1",)),
    (("PM1",), ("PM2",), ("PM1",)),
    (("PM1",), ("PM2",), ("PM1",), ("PM2",)),
    (("PM1", "PM2"), ("PM2", "PM3")),
)


@pytest.fixture(autouse=True)
def single_unit_pressure_config(tmp_path, monkeypatch):
    """隔离旧单片重入协议的回归；内部常量替换不代表生产入口可配置。"""
    path = tmp_path / "cycle.json"
    path.write_text('{}', encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    monkeypatch.setattr("src.strategy.scheduler.DEDICATED_LOADLOCK_BATCH_SIZE", 1)


def _reentry_problem(route, lock_mode, count, **cleaning):
    """构造指定锁授权的重入输入，并显式区分各工序的 StepID 和时长。"""
    options = dict(process_candidates=route,
                   process_seconds=[13 + 4 * index for index in range(len(route))],
                   **cleaning)
    if lock_mode == "dedicated":
        problem = dedicated_cycle_problem(count, **options)
    else:
        problem = cycle_problem(wafer_count=count,
                                loadlock_candidates=("LA",) if lock_mode == "single" else ("LA", "LB"),
                                **options)
    for wafer in problem.wafers:
        for index, stage in enumerate(wafer.stages):
            stage.step_id = 2 * index
        wafer.transport_step_ids = [2 * index + 1 for index in range(len(wafer.transports))]
    for spec in [*problem.pre_clean, *problem.post_clean]:
        # 清洁按物理 PM 定义；两次访问同一 PM 不创建两份 Pre/Post。
        spec.visits = list(dict.fromkeys(spec.visits))
    return problem


@pytest.mark.parametrize("route", REENTRY_ROUTES)
@pytest.mark.parametrize("lock_mode", ["shared", "dedicated", "single"])
def test_reentry_process_visits_keep_identity_and_original_home(route, lock_mode):
    """重复 PM 与候选交叠保留全部工序、独立 StepID、固定候选和原槽返回。"""
    problem = _reentry_problem(route, lock_mode, 3)
    result = start_schedule_by_cycle(problem)
    assert result.cycle_diagnostics["routeKind"] == "reentrant"
    evidence = replay_move_list(problem, result.machine_moves)
    for ordinal, wafer in enumerate(problem.wafers):
        visits = [event for event in evidence.processes if event.material == wafer.mat_id]
        assert [event.station for event in visits] == [group[ordinal % len(group)] for group in route]
        stages = [stage for stage in wafer.stages if stage.stage_type == "process"]
        assert [event.step_id for event in visits] == [stage.step_id for stage in stages]
        assert [event.end_time - event.start_time for event in visits] == pytest.approx([stage.proc for stage in stages])
    if lock_mode == 'shared' and route in REENTRY_ROUTES[1:3]:
        # 新循环允许两腔真实驻片；每片访问身份和单腔容量仍须严格成立。
        assert any(event.operation == 'swap' and event.station.startswith('PM') for event in evidence.transfers)
    else:
        assert [event.material for event in evidence.processes] == [wafer.mat_id for wafer in problem.wafers for _ in route]


@pytest.mark.parametrize("lock_mode,count", [(mode, count) for mode in ("shared", "dedicated", "single") for count in (1, 2)])
def test_reentry_short_batches_and_return_protocol(lock_mode, count):
    """短批完成 ABAB 四次访问；共享锁保留换片，分向和单锁不交换。"""
    problem = _reentry_problem(REENTRY_ROUTES[2], lock_mode, count)
    result = start_schedule_by_cycle(problem)
    evidence = replay_move_list(problem, result.machine_moves)
    atmosphere = evidence.transfers_by_robot("ATR")
    vacuum = evidence.transfers_by_robot("VTR")
    assert not any(event.operation == "swap" for event in atmosphere)
    assert max(len(event.held_materials_after) for event in atmosphere) <= 1
    assert max(len(event.held_materials_after) for event in vacuum) <= 2
    lock_swaps = [event for event in evidence.transfers_by_robot("VTR") if event.station in ("LA", "LB") and event.operation == "swap"]
    assert not lock_swaps
    if lock_mode == 'shared' and count == 2:
        assert sum(event.operation == 'swap' and event.station.startswith('PM') for event in vacuum) == 2


@pytest.mark.parametrize('route,count,maximum', [
    ((('PM1',), ('PM2',), ('PM1',), ('PM2',), ('PM1',), ('PM2',)), 7, 2),
    ((('PM1',), ('PM2',), ('PM3',), ('PM1',), ('PM2',), ('PM3',)), 7, 3),
    ((('PM1','PM2'), ('PM3','PM4'), ('PM1','PM2'), ('PM3','PM4')), 9, 4),
])
def test_reentry_multichamber_cycles_keep_fifo_and_drain_odd_tail(route, count, maximum):
    """重复串行环和双通道跨完整周期仍逐片保留工序，并排空奇数尾片。"""
    problem = _reentry_problem(route, 'shared', count)
    result = start_schedule_by_cycle(problem)
    evidence = replay_move_list(problem, result.machine_moves)
    for ordinal, wafer in enumerate(problem.wafers):
        visits = [event for event in evidence.processes if event.material == wafer.mat_id]
        assert [event.station for event in visits] == [group[ordinal % len(group)] for group in route]
        assert evidence.final_locations[wafer.mat_id] == ('LP1', ordinal+1)


@pytest.mark.parametrize('count', [1,5,7])
def test_reentry_cascade_runs_each_bridge_twice_and_returns_every_material(count):
    """双 VAC 五腔重复环保留十次 PM 访问及四次真实桥交接，短批不虚构来片。"""
    problem = repeated_cascade_problem(count)
    initial = MachineState.from_sources(problem,None)
    result = start_schedule_by_cycle(problem)
    evidence = replay_move_list(problem, result.machine_moves,initial_state=initial)
    for index, wafer in enumerate(problem.wafers):
        assert [event.station for event in evidence.processes if event.material == wafer.mat_id] == ['PM1','PM2','PM3','PM4','PM5']*2
        for bridge in ('UBR','DBR'):
            events = [event for event in evidence.transfers if event.station == bridge and event.placed_material == wafer.mat_id]
            assert len(events) == 2
        assert evidence.final_locations[wafer.mat_id] == ('LP1', index+1)


@pytest.mark.parametrize("lock_mode", ["shared", "dedicated", "single"])
@pytest.mark.parametrize("cleaning,expected", [
    ({"pre_clean_seconds": 7}, {"PreClean": 2}),
    ({"post_clean_seconds": 11}, {"PostClean": 2}),
    ({"wac_trigger": 2, "wac_seconds": 9}, {"WacClean": 4}),
])
def test_reentry_cleaning_counts_every_visit_and_preserves_job_boundary(lock_mode, cleaning, expected):
    """两片 ABAB 共八次加工；WAC 每次访问累积，Pre/Post 各 PM 只执行一次。"""
    problem = _reentry_problem(REENTRY_ROUTES[2], lock_mode, 2, **cleaning)
    result = start_schedule_by_cycle(problem)
    evidence = replay_move_list(problem, result.machine_moves)
    assert Counter(event.task_name for event in evidence.cleans) == expected
    for chamber in ("PM1", "PM2"):
        processes = [event for event in evidence.processes if event.station == chamber]
        assert len(processes) == 4
        for clean in [event for event in evidence.cleans if event.station == chamber]:
            if clean.task_name == "PreClean":
                assert clean.end_time <= processes[0].start_time
            elif clean.task_name == "PostClean":
                assert clean.start_time >= processes[-1].end_time


def test_reentry_wac_uses_current_visit_step_threshold():
    """同 PM 两次访问阈值不同，不能用腔名拿到第一次工序的 WAC 配置。"""
    problem = _reentry_problem(REENTRY_ROUTES[2], "shared", 2, wac_trigger=2, wac_seconds=9)
    for wafer in problem.wafers:
        process_stages = [stage for stage in wafer.stages if stage.stage_type == "process"]
        process_stages[2].clean_trigger = 3
        process_stages[3].clean_trigger = 3
    result = start_schedule_by_cycle(problem)
    evidence = replay_move_list(problem, result.machine_moves)
    assert Counter(event.station for event in evidence.cleans if event.task_name == "WacClean") == {"PM1": 1, "PM2": 1}


def test_reentry_dedicated_two_unit_pressure_batches_keep_odd_tail(monkeypatch):
    """分向两片重入依授权槽组批，第三片作为单片尾批且每片仍完成 ABAB。"""
    monkeypatch.setattr("src.strategy.scheduler.DEDICATED_LOADLOCK_BATCH_SIZE", 2)
    problem = dedicated_cycle_problem(3, process_candidates=REENTRY_ROUTES[2], loadlock_capacity=2)
    for wafer in problem.wafers:
        for stage in wafer.stages:
            if stage.stage_type == "loadlock":
                stage.slot_options_by_chamber = {stage.chamber: (1, 2)}
    result = start_schedule_by_cycle(problem)
    evidence = replay_move_list(problem, result.machine_moves)
    materials = [wafer.mat_id for wafer in problem.wafers]
    expected = [frozenset(materials[:2]), frozenset(materials[2:])]
    for station in ("LA", "LB"):
        assert [frozenset(event.occupied_material_ids) for event in evidence.pressures_at_station(station) if event.occupied_material_ids] == expected
    assert [event.material for event in evidence.processes] == [material for material in materials for _ in REENTRY_ROUTES[2]]


@pytest.mark.parametrize("owners", [("PJ1",), ("PJ1", "PJ2")])
def test_reentry_dedicated_two_unit_dummy_batches_assign_each_real_visit(monkeypatch, owners):
    """Dummy 的真实路线每趟独立选槽，跨 PJob 反转批内次序仍能复用库存。"""
    monkeypatch.setattr("src.strategy.scheduler.DEDICATED_LOADLOCK_BATCH_SIZE", 2)
    problem = dedicated_cycle_problem(len(owners), process_candidates=REENTRY_ROUTES[1],
                                      loadlock_capacity=2, pjob_names=owners)
    problem.chambers["DummyPort"] = builders._chamber("DummyPort", "LoadPort", capacity=2, robots=("ATR",))
    robot = problem.robots["ATR"]
    robot.scope.append("DummyPort")
    robot.pick_time["DummyPort"] = robot.place_time["DummyPort"] = 2.0
    for slot, chamber in enumerate(("PM1", "PM2")):
        trip, transports = builders.cycle_route_stages(
            load_port="DummyPort", process_candidates=((chamber,),), load_port_slot=slot,
            process_seconds=(6.0,),
        )
        for stage in trip:
            if stage.stage_type == "loadlock":
                stage.chamber = "LA" if stage.ll_type == "entry" else "LB"
                stage.cands, stage.slot = [stage.chamber], 0
        stages = []
        for owner in owners:
            current = deepcopy(trip)
            current[2].dummy_owner = owner
            if stages:
                stages[-1].stage_type, stages[-1].out_robot = "buffer", "ATR"
                stages.extend(current[1:])
            else:
                stages = current
        for index, stage in enumerate(stages):
            stage.j, stage.step_id = index, 100 + index * 10
        problem.wafers.append(Wafer(
            wid=100000 + slot, mat_id=100000 + slot, route_name=f"dummy-{chamber}", route_rank=0,
            stages=stages, transports=transports * len(owners), pjob_name=f"dummy-{slot}",
            transport_step_ids=[105 + index * 10 for index in range(len(stages) - 1)],
        ))
    for wafer in problem.wafers:
        for stage in wafer.stages:
            if stage.stage_type == "loadlock":
                stage.slot_options_by_chamber = {stage.chamber: (1, 2)}
    result = start_schedule_by_cycle(problem)
    evidence = replay_move_list(problem, result.machine_moves)
    for ordinal, wafer in enumerate(problem.wafers[-2:]):
        for station in ("LA", "LB"):
            expected_slots = [ordinal if visit == 0 else 1 - ordinal for visit in range(len(owners))]
            assert [stage.slot for stage in wafer.stages if stage.chamber == station] == expected_slots
            assert [event.placed_slot for event in evidence.transfers if event.station == station
                    and event.operation == "place" and event.placed_material == wafer.mat_id] == [slot + 1 for slot in expected_slots]
    for station in ("LA", "LB"):
        assert [frozenset(event.occupied_material_ids) for event in evidence.pressures_at_station(station)
                if event.occupied_material_ids] == [batch for owner_index in range(len(owners))
                    for batch in (frozenset((100000, 100001)), frozenset((problem.wafers[owner_index].mat_id,)))]


@pytest.mark.parametrize("held", [False, True])
def test_reentry_dummy_batch_slots_preserve_real_snapshot_and_match_next_trip(held):
    """驻锁 Dummy 保留第二槽；持离锁则跳过旧 source，后续趟仍能选第一槽。"""
    problem = dedicated_cycle_problem(2, loadlock_capacity=2)
    for index, wafer in enumerate(problem.wafers):
        wafer.mat_id = 100000 + index
        later = deepcopy(wafer.stages)
        wafer.stages[-1].stage_type, wafer.stages[-1].out_robot = "buffer", "ATR"
        wafer.stages.extend(later[1:])
        wafer.transports *= 2
        for stage in wafer.stages:
            if stage.stage_type == "loadlock":
                stage.slot_options_by_chamber = {stage.chamber: (1, 2)}
    problem.wafers[0] = _trim_wafer(problem.wafers[0], 1, "LA", 2, SlotPhase.COMPLETED)
    state = MachineState.from_sources(problem, None)
    if held:
        state.place(state.robots["VTR"].name, 1, state.stations["LA"].slots[2].material)
        state.set_slot(state.stations["LA"], 2, SlotState())
    else:
        # 真实快照优先于路线上的旧默认槽，不能将已驻第二槽的片改排到第一槽。
        problem.wafers[0].stages[0].slot = 0
    initial = deepcopy(state)
    plan = SimpleNamespace(pressure_batches=(("LA", (100001,) if held else (100000, 100001)),
                                             ("LA", (100000, 100001))))
    assign_batch_slots(plan, CycleOccupancy(), problem, state)
    assert [stage.slot for stage in problem.wafers[0].stages if stage.chamber == "LA"] == [1, 0]
    assert [stage.slot for stage in problem.wafers[1].stages if stage.chamber == "LA"] == [0, 1]
    assert state == initial
