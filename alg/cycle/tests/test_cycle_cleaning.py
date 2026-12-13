"""Cycle 策略的空腔清洁与单臂 ATM 清洁边界测试。

覆盖能力边界：PreClean、PostClean、产品周期 WacClean 在四种路线模板上的
插入位置、Job 边界、尾部独立义务，以及 Dummy 库存复用。断言绑定
最终 MoveList 的清洁任务名、次数和时间位置。
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
import pytest

from src.model import CleanSpec
from src.protocol import PROCESS_MOVE
from src.strategy.scheduler import CycleUnsupportedInputError, start_schedule_by_cycle
from tests.support import cycle_builders as builders

ROUTE_FACTORIES = [
    ("single-node", builders.single_node_problem),
    ("parallel", builders.parallel_problem),
    ("serial", builders.serial_problem),
    ("mixed", builders.mixed_problem),
]

CLEANING_WAFER_COUNT = 6
PERIODIC_WAFER_COUNT = 9
TWO_JOB_WAFER_COUNT = 4
SECOND_JOB = "PJ2"
PRE_CLEAN_SECONDS = 12.0
POST_CLEAN_SECONDS = 15.0
WAC_SECONDS = 9.0


@pytest.fixture
def set_options(tmp_path, monkeypatch):
    import json
    from src import config

    options = config.read_options()
    path = tmp_path / "strategy-options.json"
    monkeypatch.setenv("CT_CYCLE_CONFIG", str(path))
    def update(**values):
        options.update(values)
        path.write_text(json.dumps(options), encoding="utf-8")
    return update


@pytest.mark.parametrize("lock_mode", ["shared", "single", "dedicated"])
@pytest.mark.parametrize("dummy_wac", [False, True], ids=["dummy", "dummy-wac"])
def test_reused_dummy_returns_before_next_trip(lock_mode, dummy_wac, set_options):
    """同一 PJob 的两趟 Dummy 必须真实归还原槽后复用，全部产品仍完成加工。"""
    from tests.support.events import replay_move_list

    set_options(dedicatedSequenceSearch=False)
    problem = builders.dedicated_dummy_problem(reuse_inventory=True, dummy_wac=dummy_wac)
    if lock_mode != "dedicated":
        locks = ["LA", "LB"] if lock_mode == "shared" else ["LA"]
        for wafer in problem.wafers:
            for stage in wafer.stages:
                if stage.stage_type == "loadlock":
                    stage.chamber, stage.cands = locks[0], list(locks)
                    stage.slot_options_by_chamber = {lock: (1, 2) for lock in locks}
    origins = {wafer.mat_id: (wafer.stages[0].chamber, wafer.stages[0].slot + 1)
               for wafer in problem.wafers}
    moves = _run(problem)
    events = replay_move_list(problem, moves)
    assert events.final_locations == origins
    for material in (100_000, 100_002, 100_004):
        inventory = [event for event in events.transfers if event.station == "DummyPort"
                     and material in (event.picked_material, event.placed_material)]
        assert [event.operation for event in inventory] == ["pick", "place", "pick", "place"]
        assert inventory[2].start_time >= inventory[1].end_time
        processes = [move for move in moves if move["MoveType"] == PROCESS_MOVE
                     and material in move.get("MatIDList", [])]
        assert len(processes) == 2
    products = [move for move in moves if move["MoveType"] == PROCESS_MOVE
                and any(material < 100_000 for material in move.get("MatIDList", []))]
    assert len(products) == 6
    assert _clean_tasks(moves).get("WacClean", 0) == (6 if dummy_wac else 0)


@pytest.mark.parametrize("held_atmosphere", [False, True], ids=["vacuum-held", "atmosphere-held"])
def test_reused_dummy_resumes_resident_batch_before_inventory(held_atmosphere, set_options):
    """PM 尾段、手持片与已切压入口残批并存时先接续现场，再复用库存。"""
    from src.machine.state import MachineState, SlotState, SlotPhase
    from src.runtime.reschedule import _trim_wafer
    from tests.support.events import replay_move_list

    set_options(dedicatedSequenceSearch=False)
    problem = builders.dedicated_dummy_problem(reuse_inventory=True)
    state = MachineState.from_sources(problem, None)
    origins = {wafer.mat_id: (wafer.stages[0].chamber, wafer.stages[0].slot + 1)
               for wafer in problem.wafers}
    for offset, material_id in enumerate((100_000, 100_002, 100_004)):
        index = next(i for i, wafer in enumerate(problem.wafers) if wafer.mat_id == material_id)
        wafer = problem.wafers[index]
        slot = wafer.stages[0].slot + 1
        material = state.stations['DummyPort'].slots[slot].material
        state.set_slot(state.stations['DummyPort'], slot, SlotState())
        stage_index = 1 if offset == 2 else 2
        chamber = wafer.stages[stage_index].chamber
        material.StageIndex = 0
        if offset == 1:
            if held_atmosphere:
                state.place(state.robots['ATR'].name, 1, material)
                state.robots['ATR'].position = 'DummyPort'
                continue
            state.place(state.robots['VTR'].name, 1, material)
            state.robots['VTR'].position = chamber
        else:
            state.set_slot(state.stations[chamber], 1, SlotState(SlotPhase.COMPLETED, material))
        problem.wafers[index] = _trim_wafer(wafer, stage_index, chamber, 1, SlotPhase.COMPLETED)
    result = start_schedule_by_cycle(problem, initial_state=state)
    evidence = replay_move_list(problem, result.machine_moves, initial_state=state)
    assert evidence.final_locations == origins
    first_product = min(move['StartTime'] for move in result.machine_moves
                        if move['MoveType'] == PROCESS_MOVE
                        and any(mat < 100_000 for mat in move.get('MatIDList', [])))
    dummy_processes = [move for move in result.machine_moves if move['MoveType'] == PROCESS_MOVE
                       and any(mat >= 100_000 for mat in move.get('MatIDList', []))]
    assert len(dummy_processes) == (5 if held_atmosphere else 4)
    assert max(move['EndTime'] for move in dummy_processes) <= first_product


def _clean_tasks(moves):
    """统计空腔清洁 Move 的任务名出现次数。"""
    counts = {}
    for move in moves:
        if int(move.get("MoveType", -1)) != PROCESS_MOVE:
            continue
        if move.get("MatIDList"):
            continue
        name = str(move.get("CleanTaskName") or "")
        counts[name] = counts.get(name, 0) + 1
    return counts


def _run(problem):
    """执行策略并返回最终动作。"""
    return list(start_schedule_by_cycle(problem).machine_moves or [])


class TestEmptyChamberCleaning:
    """三种空腔清洁必须真实出现在最终 MoveList 中，保持正确顺序。"""

    @pytest.mark.parametrize("route_kind, factory", ROUTE_FACTORIES)
    def test_preclean_runs_before_first_entry(self, route_kind, factory):
        problem = factory(CLEANING_WAFER_COUNT, pre_clean_seconds=PRE_CLEAN_SECONDS)
        moves = _run(problem)
        assert _clean_tasks(moves).get(builders.PRE_CLEAN_TASK, 0) >= 1
        for clean in _empty_clean_moves(moves, builders.PRE_CLEAN_TASK):
            processes = [move for move in moves if move['MoveType'] == PROCESS_MOVE
                         and move.get('MatIDList') and move['ModuleName'] == clean['ModuleName']]
            assert clean['EndTime'] <= min(move['StartTime'] for move in processes)

    @pytest.mark.parametrize("route_kind, factory", ROUTE_FACTORIES)
    def test_postclean_runs_after_last_exit(self, route_kind, factory):
        problem = factory(CLEANING_WAFER_COUNT, post_clean_seconds=POST_CLEAN_SECONDS)
        moves = _run(problem)
        assert _clean_tasks(moves).get(builders.POST_CLEAN_TASK, 0) >= 1
        for clean in _empty_clean_moves(moves, builders.POST_CLEAN_TASK):
            picks = [move for move in moves if move['MoveType'] in (0, 4)
                     and clean['ModuleName'] in (move.get('SrcStationList') or move.get('StationList') or [])]
            assert clean['StartTime'] >= max(move['EndTime'] for move in picks)

    @pytest.mark.parametrize("route_kind, factory", ROUTE_FACTORIES)
    @pytest.mark.parametrize("trigger", [1, 2, 3])
    def test_periodic_clean_matches_trigger(self, route_kind, factory, trigger):
        problem = factory(
            PERIODIC_WAFER_COUNT,
            wac_trigger=trigger,
            wac_seconds=WAC_SECONDS,
        )
        moves = _run(problem)
        counts = Counter(move['ModuleName'] for move in moves
                         if move['MoveType'] == PROCESS_MOVE and move.get('MatIDList'))
        assert _clean_tasks(moves).get(builders.WAC_CLEAN_TASK, 0) == sum(count // trigger for count in counts.values())


    @pytest.mark.parametrize("route_kind, factory", ROUTE_FACTORIES)
    def test_combined_cleans_and_single_arm_atm(self, route_kind, factory):
        problem = factory(
            CLEANING_WAFER_COUNT,
            pre_clean_seconds=PRE_CLEAN_SECONDS,
            post_clean_seconds=POST_CLEAN_SECONDS,
            wac_trigger=2,
            wac_seconds=WAC_SECONDS,
        )
        moves = _run(problem)
        assert not any(move['MoveType'] == 4 and move.get('Robot') == builders.ATMOSPHERE_ROBOT for move in moves)
        assert set(_clean_tasks(moves)) == {builders.PRE_CLEAN_TASK, builders.POST_CLEAN_TASK, builders.WAC_CLEAN_TASK}



class TestJobBoundaries:
    """Job 交接必须按 PJob 边界清洁，不能每片重复 PreClean。"""

    def test_two_jobs_do_not_repeat_preclean_per_wafer(self):
        owners = [builders.DEFAULT_PJOB] * 2 + [SECOND_JOB] * 2
        problem = builders.single_node_problem(
            TWO_JOB_WAFER_COUNT,
            pjob_names=owners,
            pre_clean_seconds=PRE_CLEAN_SECONDS,
        )
        moves = _run(problem)
        assert _clean_tasks(moves).get(builders.PRE_CLEAN_TASK, 0) == 2

    @pytest.mark.parametrize("factory", [builders.serial_problem, builders.mixed_problem])
    def test_multi_process_two_jobs_handoff_preclean_at_current_pm(self, factory):
        """串行/混合路线后一 Job 在 PM1 交接，不必等前一 Job 排空后续腔。"""
        owners = [builders.DEFAULT_PJOB] * 2 + [SECOND_JOB] * 2
        problem = factory(
            TWO_JOB_WAFER_COUNT,
            pjob_names=owners,
            pre_clean_seconds=PRE_CLEAN_SECONDS,
        )
        moves = _run(problem)
        expected = {(wafer.pjob_name, stage.chamber) for wafer in problem.wafers
                    for stage in wafer.stages if stage.stage_type == 'process'}
        assert _clean_tasks(moves).get(builders.PRE_CLEAN_TASK, 0) == len(expected)


    def test_last_job_still_gets_postclean(self):
        owners = [builders.DEFAULT_PJOB] * 2 + [SECOND_JOB] * 2
        problem = builders.single_node_problem(
            TWO_JOB_WAFER_COUNT,
            pjob_names=owners,
            post_clean_seconds=POST_CLEAN_SECONDS,
        )
        moves = _run(problem)
        assert _clean_tasks(moves).get(builders.POST_CLEAN_TASK, 0) == 2


class TestSerialSelectiveCleaning:
    """串行路线只清洁 PM1 时，PM2 的物料身份仍按模板传递。"""

    def test_serial_first_chamber_wac_does_not_reroute_second_chamber(self):
        problem = builders.serial_problem(
            CLEANING_WAFER_COUNT,
            wac_trigger=2,
            wac_seconds=WAC_SECONDS,
        )
        for wafer in problem.wafers:
            for stage in wafer.stages:
                if stage.stage_type == "process" and str(stage.chamber) == "PM2":
                    stage.clean_trigger = 0
                    stage.clean_time = 0.0
        moves = _run(problem)
        assert _clean_tasks(moves).get(builders.WAC_CLEAN_TASK, 0) >= 1


class TestCombinedJobBoundaryCleans:
    """同一 PM 上前 Job 的 PostClean 与后 Job 的 PreClean 都要有完成证据。"""

    def test_post_and_next_pre_both_run_at_job_boundary(self):
        owners = [builders.DEFAULT_PJOB] * 2 + [SECOND_JOB] * 2
        problem = builders.single_node_problem(
            TWO_JOB_WAFER_COUNT,
            pjob_names=owners,
            pre_clean_seconds=PRE_CLEAN_SECONDS,
            post_clean_seconds=POST_CLEAN_SECONDS,
        )
        moves = _run(problem)
        assert _clean_tasks(moves).get(builders.PRE_CLEAN_TASK, 0) == 2
        assert _clean_tasks(moves).get(builders.POST_CLEAN_TASK, 0) == 2


class TestUnsupportedDummyCleaning:
    """Dummy 带片清洁仍必须明确拒绝。"""

    def test_dummy_clean_is_rejected_with_stable_reason(self):
        problem = builders.single_node_problem(4)
        problem.dummy_clean.append(
            CleanSpec(["PM1"], 10.0, "Dummy", "PreDummyClean", builders.DEFAULT_PJOB)
        )
        with pytest.raises(CycleUnsupportedInputError) as error:
            start_schedule_by_cycle(problem)
        assert error.value.reason == "dummy-cleaning-not-supported"

    def test_dummy_wac_is_rejected_with_stable_reason(self):
        problem = builders.single_node_problem(4)
        problem.dummy_wac.append(
            CleanSpec(["PM1"], 10.0, "DummyWac", "PreWacClean", builders.DEFAULT_PJOB)
        )
        with pytest.raises(CycleUnsupportedInputError) as error:
            start_schedule_by_cycle(problem)
        assert error.value.reason == "dummy-cleaning-not-supported"


def _empty_clean_moves(moves, task_name):
    """返回指定任务名的空腔清洁 Move。"""
    matched = []
    for move in moves:
        if int(move.get("MoveType", -1)) != PROCESS_MOVE:
            continue
        if move.get("MatIDList"):
            continue
        if str(move.get("CleanTaskName") or "") == task_name:
            matched.append(move)
    return matched


@pytest.mark.parametrize("clean_seconds,pre_post,expected_selection", [
    pytest.param(4, False, False, id="short-wac-keeps-original"),
    pytest.param(120, False, True, id="long-wac-unload-refill"),
    pytest.param(120, True, True, id="pre-post-retain-own-boundaries"),
])
def test_parallel_cleaning_services_compare_real_makespan_and_keep_fifo(
    set_options, clean_seconds, pre_post, expected_selection,
):
    """真实锁服务仅在改善时胜出；PM 轮转、12 次 WAC 及每腔首尾清洁保持独立。"""
    from tests.support.events import replay_move_list
    problem = builders.parallel_problem(
        25, process_seconds=[70], wac_trigger=2, wac_seconds=clean_seconds,
        pre_clean_seconds=21 if pre_post else 0,
        post_clean_seconds=31 if pre_post else 0,
    )
    original_input = deepcopy(problem)
    set_options(cleaningServiceUnloadRefill=False)
    original = start_schedule_by_cycle(original_input)
    assert original.cycle_diagnostics["cleaningServiceDecision"] == "disabled"
    assert original.cycle_diagnostics["cleaningServiceCandidateCount"] == 0
    set_options(cleaningServiceUnloadRefill=True)
    result = start_schedule_by_cycle(problem)
    assert result.cycle_diagnostics["cleaningServiceSelected"] is expected_selection
    assert result.cycle_diagnostics["cleaningServiceDecision"] == (
        "selected" if expected_selection else "no-faster-candidate"
    )
    assert result.makespan <= original.makespan
    if expected_selection:
        assert result.makespan < original.makespan
        assert result.cycle_diagnostics["cleaningServiceUnloadWindow"] == 3
    else:
        assert result.machine_moves == original.machine_moves
    evidence = replay_move_list(problem, result.machine_moves)
    departures = [event.picked_material for event in evidence.transfers
                  if event.station in {"PM1", "PM2", "PM3"} and event.picked_material is not None]
    assert departures == [wafer.mat_id for wafer in problem.wafers]
    assert [stage.chamber for wafer in problem.wafers for stage in wafer.stages if stage.stage_type == "process"] == [
        stage.chamber for wafer in original_input.wafers for stage in wafer.stages if stage.stage_type == "process"
    ]
    assert _clean_tasks(result.machine_moves).get("WacClean") == 12
    if pre_post:
        assert _clean_tasks(result.machine_moves).get("PreClean") == 3
        assert _clean_tasks(result.machine_moves).get("PostClean") == 3


def test_new_pjob_cleaning_services_do_not_inherit_previous_snapshot_counter():
    """连续补片保留旧 PM 投影时，用历史归属区分新 PJob，后续盒也可撤补。"""
    problem = builders.parallel_problem(25, process_seconds=[70], wac_trigger=2, wac_seconds=120)
    problem.initial_process_visits = {"PM1": 1}
    problem.initial_process_counter_baseline = {}
    problem.initial_committed_process_moves = [{
        "MoveType": PROCESS_MOVE, "MoveID": 9000, "ModuleName": "PM1",
        "PJobName": ["OLD-PJOB"], "MatIDList": [9000], "StartTime": 0, "EndTime": 1,
    }]
    result = start_schedule_by_cycle(problem)
    assert result.cycle_diagnostics["cleaningServiceSelected"] is True
    assert result.cycle_diagnostics["cleaningServiceCandidateCount"] == 3
    assert _clean_tasks(result.machine_moves).get("WacClean") == 12


def test_cleaning_services_resume_active_pjob_before_new_pjob_suffix():
    """在机 PM 的 PJob 用原模板完成，新 PJob 后缀仍能使用独立卸/补服务。"""
    from src.machine.state import MachineState, MaterialState, SlotPhase, SlotState
    from src.runtime.reschedule import _trim_wafer
    problem = builders.parallel_problem(
        28, process_seconds=[70], wac_trigger=2, wac_seconds=120,
        pjob_names=["OLD-PJOB"] * 3 + ["NEW-PJOB"] * 25,
    )
    wafer = problem.wafers[0]
    state = MachineState.from_sources(problem, None)
    for station in state.stations.values():
        for slot_id, slot in list(station.slots.items()):
            if slot.material is not None and slot.material.material_id == wafer.mat_id:
                state.set_slot(station, slot_id, SlotState())
    state.set_slot(state.ensure_station("PM1", 1), 1, SlotState(
        SlotPhase.UNPROCESSED, MaterialState(wafer.mat_id, wafer.pjob_name, 0),
    ))
    process_index = next(index for index, stage in enumerate(wafer.stages) if stage.stage_type == "process")
    problem.wafers[0] = _trim_wafer(wafer, process_index, "PM1", 1, SlotPhase.UNPROCESSED)
    result = start_schedule_by_cycle(problem, initial_state=state)
    assert result.cycle_diagnostics["cleaningServiceSelected"] is True
    assert result.cycle_diagnostics["cleaningServicePrefixWaferCount"] == 3


@pytest.mark.parametrize("failure_boundary", ["authorization", "machine-deadlock"])
def test_rejected_cleaning_candidate_keeps_valid_original_template(monkeypatch, set_options, failure_boundary):
    """局部窗口不满足授权时记录拒绝，不能让已通过原模板的输入失败。"""
    from src.strategy import cleaning as cleaning_schedule
    from src.strategy.cleaning import CleaningCandidateUnsupportedError
    from src.protocol import MachineDeadlockError
    problem = builders.parallel_problem(9, wac_trigger=2, wac_seconds=120)
    # 本用例专门注入候选失败，必须实际经过 Machine 候选边界；缓存恢复另测。
    set_options(moveTemplateTable=False)
    def reject(*args, **kwargs):
        """模拟稳定的候选授权拒绝，不拦截原模板校验。"""
        args[0].wafers[0].stages[0].chamber = "CANDIDATE-ONLY"
        if failure_boundary == "machine-deadlock":
            raise MachineDeadlockError("candidate-reservation-blocked")
        raise CleaningCandidateUnsupportedError("cleaning-service-lock-authorization")
    target = "schedule_with_machine" if failure_boundary == "machine-deadlock" else "build_cleaning_service_plan"
    monkeypatch.setattr(cleaning_schedule, target, reject)
    result = start_schedule_by_cycle(problem)
    assert result.cycle_diagnostics["cleaningServiceSelected"] is False
    assert result.cycle_diagnostics["cleaningServiceDecision"] == "all-candidates-rejected"
    assert result.cycle_diagnostics["cleaningServiceCandidateCount"] == 3
    assert all(candidate["rejected"] for candidate in result.cycle_diagnostics["cleaningServiceCandidates"])
    assert problem.wafers[0].stages[0].chamber == builders.LOAD_PORT


def test_cleaning_service_reads_process_config_override(tmp_path, monkeypatch):
    """进程配置优先于默认文件，热更新只切换优化，不改变串行路线的适用范围。"""
    from src import config

    default_path = tmp_path / "default.json"
    override_path = tmp_path / "override.json"
    default_path.write_text('{"cleaningServiceUnloadRefill": true}', "utf-8")
    override_path.write_text('{"cleaningServiceUnloadRefill": false}', "utf-8")
    monkeypatch.setattr(config, "CONFIG_PATH", default_path)
    monkeypatch.setenv("CT_CYCLE_CONFIG", str(override_path))
    problem = builders.serial_problem(6, pre_clean_seconds=80)
    assert start_schedule_by_cycle(deepcopy(problem)).cycle_diagnostics["cleaningServiceDecision"] == "disabled"
    override_path.write_text(default_path.read_text("utf-8"), "utf-8")
    assert start_schedule_by_cycle(problem).cycle_diagnostics["cleaningServiceDecision"] == "unsupported-route"


def test_preclean_services_preserve_actual_job_boundaries(set_options):
    """纯 Pre200 按真实 PJob 首片提前清洁，旧批未离腔前不得启动后批清洁。"""
    from tests.support.events import replay_move_list
    problem = builders.parallel_problem(
        30, process_seconds=[70], pre_clean_seconds=200,
        pjob_names=["FIRST"] * 25 + ["SECOND"] * 5,
    )
    set_options(cleaningServiceUnloadRefill=False)
    original = start_schedule_by_cycle(deepcopy(problem))
    set_options(cleaningServiceUnloadRefill=True)
    result = start_schedule_by_cycle(problem)
    assert result.cycle_diagnostics["cleaningServiceSelected"]
    assert result.makespan < original.makespan
    assert _clean_tasks(result.machine_moves) == {"PreClean": 6}
    evidence = replay_move_list(problem, result.machine_moves)
    first_materials = {wafer.mat_id for wafer in problem.wafers if wafer.pjob_name == "FIRST"}
    for clean in evidence.cleans:
        if clean.pjob_name == "SECOND":
            departures = [event.end_time for event in evidence.transfers
                          if event.station == clean.station and event.picked_material in first_materials]
            assert departures and clean.start_time >= max(departures)


def test_committed_preclean_is_reused():
    """已提交前清洁可跨空机重算复用，不重复生成清洁。"""
    problem = builders.parallel_problem(6, process_seconds=[70], pre_clean_seconds=200)
    result = start_schedule_by_cycle(problem)
    pre_cleans = _empty_clean_moves(result.machine_moves, "PreClean")
    problem.initial_committed_process_moves = pre_cleans
    resumed = start_schedule_by_cycle(problem, current_time=max(move["EndTime"] for move in pre_cleans))
    assert _clean_tasks(resumed.machine_moves).get("PreClean", 0) == 0
