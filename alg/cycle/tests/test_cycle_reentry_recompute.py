"""Cycle 重入快照按剩余工序身份续排，保持多 PM 和双持片现场物料守恒。

同 PM 的第一次和第二次访问不能互换；加工中、加工完成和 VAC 持片分别
保留真实进度，使用正式裁剪函数而不伪造完整冷启动路线。
"""

from copy import deepcopy

import pytest

from tests.support.events import replay_move_list
from src.machine.state import MachineState, MaterialState, SlotPhase, SlotState
from src.runtime.reschedule import _trim_wafer
from src import config
from src.strategy.scheduler import start_schedule_by_cycle
from tests.support.cycle_builders import cycle_problem


ROUTE = (("PM1",), ("PM2",), ("PM1",), ("PM2",))


@pytest.fixture(autouse=True)
def single_unit_pressure_config(tmp_path, monkeypatch):
    """重算回归固定单单元压力批，不读写用户配置。"""
    path = tmp_path / "cycle.json"
    path.write_text('{}', encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_PATH", path)


def _remove_source_material(state, material_id):
    """将指定物料从原 LP 占用移出，供具名现场测试放入 PM 或手槽。"""
    for station in state.stations.values():
        for slot_id, slot in list(station.slots.items()):
            if slot.material and slot.material.material_id == material_id:
                state.set_slot(station, slot_id, SlotState())


@pytest.mark.parametrize("process_visit", [0, 2])
@pytest.mark.parametrize("location", ["completed-pm", "unprocessed-pm", "vacuum-hand"])
def test_reentry_recompute_preserves_first_or_second_same_chamber_visit(process_visit, location):
    """同 PM 不同访问位置的残余片只加工尚未完成工序，现场快照不被修改。"""
    problem = cycle_problem(process_candidates=ROUTE, wafer_count=3, process_seconds=[13, 17, 19, 23])
    for wafer in problem.wafers:
        for index, stage in enumerate(wafer.stages):
            stage.step_id = 2 * index
        wafer.transport_step_ids = [2 * index + 1 for index in range(len(wafer.transports))]
    state = MachineState.from_sources(problem, None)
    wafer = problem.wafers[0]
    process_stages = [stage for stage in wafer.stages if stage.stage_type == "process"]
    stage_index = 2 + process_visit
    stage = wafer.stages[stage_index]
    _remove_source_material(state, wafer.mat_id)
    phase = SlotPhase.UNPROCESSED if location == "unprocessed-pm" else SlotPhase.COMPLETED
    material = MaterialState(wafer.mat_id, wafer.pjob_name, stage.step_id)
    material.StageIndex = 0
    if location == "vacuum-hand":
        state.place(state.robots["VTR"].name, 2, material)
        state.robots["VTR"].position = stage.chamber
    else:
        state.set_slot(state.stations[stage.chamber], 1, SlotState(phase, material))
    problem.wafers[0] = _trim_wafer(wafer, stage_index, stage.chamber, 1, phase)
    original = deepcopy(state)
    result = start_schedule_by_cycle(problem, initial_state=state)
    assert state == original
    evidence = replay_move_list(problem, result.machine_moves, initial_state=state)
    first_pending = process_visit if location == "unprocessed-pm" else process_visit + 1
    visits = [event for event in evidence.processes if event.material == wafer.mat_id]
    assert [(event.station, event.step_id) for event in visits] == [(stage.chamber, stage.step_id) for stage in process_stages[first_pending:]]
    assert not any(event.robot == "ATR" and event.station == "LP1" and event.operation == "pick" and event.picked_material == wafer.mat_id for event in evidence.transfers)
    assert evidence.final_locations[wafer.mat_id] == ("LP1", 1)


def test_reentry_recompute_keeps_atmosphere_raw_wafer_without_picking_twice():
    """ATM 已取生片时从真实手槽续排，不能再次去 LP 取同一片。"""
    problem = cycle_problem(process_candidates=ROUTE, wafer_count=2)
    state = MachineState.from_sources(problem, None)
    wafer = problem.wafers[0]
    _remove_source_material(state, wafer.mat_id)
    state.place(state.robots["ATR"].name, 1, MaterialState(wafer.mat_id, wafer.pjob_name, 0))
    problem.wafers[0] = _trim_wafer(wafer, 0, "LP1", 1, SlotPhase.COMPLETED)
    original = deepcopy(state)
    result = start_schedule_by_cycle(problem, initial_state=state)
    assert state == original
    evidence = replay_move_list(problem, result.machine_moves, initial_state=state)
    assert not any(event.robot == "ATR" and event.station == "LP1" and event.operation == "pick" and event.picked_material == wafer.mat_id for event in evidence.transfers)
    assert evidence.final_locations[wafer.mat_id] == ("LP1", 1)


@pytest.mark.parametrize("location", ["completed-pm", "unprocessed-pm", "vacuum-hand"])
def test_reentry_recompute_restores_phase_from_later_overlapping_process(location):
    """后次 PM1 在候选中的次序不同，必须按后道身份恢复轮转而非首道腔名。"""
    route = (("PM1", "PM2"), ("PM2", "PM1"))
    problem = cycle_problem(process_candidates=route, wafer_count=4)
    state = MachineState.from_sources(problem, None)
    completed, resident = problem.wafers[:2]
    _remove_source_material(state, completed.mat_id)
    _remove_source_material(state, resident.mat_id)
    phase = SlotPhase.UNPROCESSED if location == "unprocessed-pm" else SlotPhase.COMPLETED
    current_stage = 3
    material = MaterialState(resident.mat_id, resident.pjob_name, current_stage)
    material.StageIndex = 0
    if location == "vacuum-hand":
        state.place(state.robots["VTR"].name, 2, material)
        state.robots["VTR"].position = "PM1"
    else:
        state.set_slot(state.stations["PM1"], 1, SlotState(phase, material))
    problem.wafers = [
        _trim_wafer(resident, current_stage, "PM1", 1, phase),
        *problem.wafers[2:],
    ]
    original = deepcopy(state)
    result = start_schedule_by_cycle(problem, initial_state=state)
    assert state == original
    assert result.cycle_diagnostics["assignmentPhase"] == 1
    evidence = replay_move_list(problem, result.machine_moves, initial_state=state)
    following = problem.wafers[1:]
    assert [(event.material, event.station) for event in evidence.processes if event.material != resident.mat_id] == [
        (following[0].mat_id, "PM1"), (following[0].mat_id, "PM2"),
        (following[1].mat_id, "PM2"), (following[1].mat_id, "PM1"),
    ]


def test_reentry_recompute_preserves_phase_for_different_candidate_counts():
    """两候选驻片只确定奇偶；保留原计划后道三候选分配才能恢复完整相位。"""
    route = (("PM1", "PM2"), ("PM1", "PM2", "PM3"))
    problem = cycle_problem(process_candidates=route, wafer_count=6)
    start_schedule_by_cycle(problem)
    state = MachineState.from_sources(problem, None)
    for wafer in problem.wafers[:4]:
        _remove_source_material(state, wafer.mat_id)
    resident = problem.wafers[3]
    remaining = problem.wafers[4:]
    # 首排第四片确实选择 PM2→PM1；删除前三片后，其相位必须仍为 3。
    assert [stage.chamber for stage in resident.stages if stage.stage_type == "process"] == ["PM2", "PM1"]
    expected = {resident.mat_id: ["PM1"]}
    expected.update({wafer.mat_id: [stage.chamber for stage in wafer.stages if stage.stage_type == "process"] for wafer in remaining})
    material = MaterialState(resident.mat_id, resident.pjob_name, 2)
    material.StageIndex = 0
    state.set_slot(state.stations["PM2"], 1, SlotState(SlotPhase.COMPLETED, material))
    problem.wafers = [_trim_wafer(resident, 2, "PM2", 1, SlotPhase.COMPLETED), *remaining]
    original = deepcopy(state)
    result = start_schedule_by_cycle(problem, initial_state=state)
    assert state == original
    assert result.cycle_diagnostics["assignmentPhase"] == 3
    evidence = replay_move_list(problem, result.machine_moves, initial_state=state)
    for material_id, chambers in expected.items():
        assert [event.station for event in evidence.processes if event.material == material_id] == chambers


@pytest.mark.parametrize("location", ["two-pms", "two-vacuum-hands"])
def test_reentry_resumes_multiple_unfinished_vacuum_materials_without_discard(location):
    """两 PM 驻片和清洁双持片按原工序接续，所有物料仍回原槽且现场不变。"""
    problem = cycle_problem(process_candidates=ROUTE, wafer_count=3)
    state = MachineState.from_sources(problem, None)
    for index, stage_index in enumerate((3, 2)):
        wafer = problem.wafers[index]
        stage = wafer.stages[stage_index]
        _remove_source_material(state, wafer.mat_id)
        material = MaterialState(wafer.mat_id, wafer.pjob_name, stage.step_id)
        material.StageIndex = 0
        if location == "two-pms":
            state.set_slot(state.stations[stage.chamber], 1, SlotState(SlotPhase.COMPLETED, material))
        else:
            state.place(state.robots["VTR"].name, index + 1, material)
        problem.wafers[index] = _trim_wafer(wafer, stage_index, stage.chamber, 1, SlotPhase.COMPLETED)
    original = deepcopy(state)
    result = start_schedule_by_cycle(problem, initial_state=state)
    evidence = replay_move_list(problem, result.machine_moves, initial_state=state)
    assert len(evidence.processes) == 9
    for index, wafer in enumerate(problem.wafers):
        assert evidence.final_locations[wafer.mat_id] == ('LP1', index+1)
    assert state == original


def test_reentry_recompute_keeps_held_atmosphere_destination_free_during_wac_unload():
    """两台 Robot 已持新片且 PM 留有旧片时，卸片不能占住 ATM 的预约锁。"""
    problem = cycle_problem(process_candidates=ROUTE, wafer_count=4, wac_trigger=1, wac_seconds=25)
    state = MachineState.from_sources(problem,None)
    first, vacuum_raw, atmosphere_raw = problem.wafers[:3]
    for wafer in (first,vacuum_raw,atmosphere_raw):
        _remove_source_material(state,wafer.mat_id)
    old_stage = first.stages[3]
    material = MaterialState(first.mat_id,first.pjob_name,old_stage.step_id)
    material.StageIndex=0
    state.set_slot(state.stations['PM2'], 1, SlotState(SlotPhase.COMPLETED,material))
    for wafer,robot,index in ((vacuum_raw,'VTR',1),(atmosphere_raw,'ATR',0)):
        material = MaterialState(wafer.mat_id,wafer.pjob_name,wafer.stages[index].step_id)
        material.StageIndex=0
        state.place(state.robots[robot].name, 1, material)
    problem.wafers[0] = _trim_wafer(first,3,'PM2',1,SlotPhase.COMPLETED)
    problem.wafers[1] = _trim_wafer(vacuum_raw,1,'LA',1,SlotPhase.COMPLETED)
    original=deepcopy(state)
    result=start_schedule_by_cycle(problem,initial_state=state)
    evidence=replay_move_list(problem,result.machine_moves,initial_state=state)
    atmosphere=evidence.transfers_by_robot('ATR')
    assert atmosphere[0].operation == 'place'
    assert atmosphere[0].placed_material == atmosphere_raw.mat_id
    for index,wafer in enumerate(problem.wafers):
        assert evidence.final_locations[wafer.mat_id] == ('LP1',index+1)
    assert state == original
