"""Cycle Move 依赖表的等价复用、失效隔离和故障恢复契约。

所有表写入 tmp_path；使用具名小设备验证正式入口跳过 Machine，以及修改
清洁/时长/现场后不会误命中。性能验收另用真实数据集，不断言墙钟门槛。
"""
from copy import deepcopy
import json

import pytest

from src.machine.state import MachineState
from src.strategy import scheduler
from src.strategy import cache as template_table
from tests.support import cycle_builders as builders


@pytest.fixture
def template_environment(tmp_path, monkeypatch):
    """隔离表和完整配置，返回可改写的配置路径。"""
    monkeypatch.setenv("CT_CYCLE_TEMPLATE_DIR", str(tmp_path / "templates"))
    configuration = tmp_path / "cycle.json"
    configuration.write_text(json.dumps({"cleanHandoffLoadLockOverlap": True, "cleaningServiceUnloadRefill": True,
        "moveTemplateTable": True}), encoding="utf-8")
    monkeypatch.setenv("CT_CYCLE_CONFIG", str(configuration))
    return configuration


@pytest.mark.parametrize("factory", [builders.single_node_problem, builders.parallel_problem,
                                     builders.serial_problem, builders.mixed_problem])
def test_table_reuses_complete_moves_without_machine(template_environment, monkeypatch, factory):
    """清洁和四种路线完整复用，MoveID 弧重绑定，领域副作用与原结果一致。"""
    problem = factory(6, pre_clean_seconds=12, post_clean_seconds=15,
                      wac_seconds=80, wac_trigger=2)
    original = deepcopy(problem)
    first = scheduler.start_schedule_by_cycle(problem, initial_move_id=100)
    assert first.cycle_diagnostics["moveTemplateWriteStatus"] == "stored"

    def forbidden(*args, **kwargs):
        """命中表后不得重新构建原模板或调用 Machine。"""
        pytest.fail("模板命中后仍运行原 Machine 路径")

    monkeypatch.setattr(scheduler, "_schedule_original_cycle", forbidden)
    second_problem = deepcopy(original)
    second = scheduler.start_schedule_by_cycle(second_problem, initial_move_id=1000)
    assert second.cycle_diagnostics["moveTemplateStatus"] == "hit"
    assert second.machine is None
    assert second.makespan == first.makespan
    assert second.schedule == first.schedule
    assert second_problem == problem
    expected = deepcopy(first.machine_moves)
    for move in expected:
        move["MoveID"] += 900
        if "PreMoveID" in move:
            move["PreMoveID"] = [value + 900 for value in move["PreMoveID"]]
    assert second.machine_moves == expected
    second.machine_moves[0]["StartTime"] = -100
    third = scheduler.start_schedule_by_cycle(deepcopy(original), initial_move_id=1000)
    assert third.machine_moves == expected


@pytest.mark.parametrize("change", ["process", "cleaning", "count", "configuration", "snapshot", "time"])
def test_changed_semantics_do_not_reuse_table(template_environment, change):
    """每个决定可行性或候选质量的输入维度改变时必须独立求解。"""
    problem = builders.parallel_problem(6, wac_seconds=80, wac_trigger=2)
    scheduler.start_schedule_by_cycle(deepcopy(problem))
    arguments = {}
    if change == "process":
        next(stage for stage in problem.wafers[0].stages if stage.stage_type == "process").proc += 7
    elif change == "cleaning":
        next(stage for stage in problem.wafers[0].stages if stage.stage_type == "process").clean_trigger += 1
    elif change == "count":
        problem.wafers.pop()
    elif change == "configuration":
        config = json.loads(template_environment.read_text())
        config["cleaningServiceUnloadRefill"] = False
        template_environment.write_text(json.dumps(config))
    elif change == "snapshot":
        arguments["initial_state"] = MachineState.from_sources(problem, None)
    else:
        arguments["current_time"] = 50
    result = scheduler.start_schedule_by_cycle(problem, **arguments)
    assert result.cycle_diagnostics["moveTemplateStatus"] == "miss"
def test_corrupt_table_and_disabled_mode_use_original_solver(template_environment):
    """缓存损坏时重新求解；显式关闭时不读取已有表。"""
    problem = builders.single_node_problem(3)
    first = scheduler.start_schedule_by_cycle(deepcopy(problem))
    template_table.table_path().write_bytes(b"invalid sqlite database")
    recovered = scheduler.start_schedule_by_cycle(deepcopy(problem))
    assert recovered.machine_moves == first.machine_moves
    assert recovered.cycle_diagnostics["moveTemplateStatus"].startswith("rejected:")
    config = json.loads(template_environment.read_text())
    config["moveTemplateTable"] = False
    template_environment.write_text(json.dumps(config))
    disabled = scheduler.start_schedule_by_cycle(deepcopy(problem))
    assert disabled.cycle_diagnostics["moveTemplateStatus"] == "disabled"
    assert disabled.machine_moves == first.machine_moves


def test_snapshot_hit_preserves_initial_state(template_environment):
    """快照命中保持现场不变，返回与首排相同的动作。"""
    problem = builders.parallel_problem(6, wac_seconds=80, wac_trigger=2)
    state = MachineState.from_sources(problem, None)
    initial = state.to_update()
    first = scheduler.start_schedule_by_cycle(deepcopy(problem), initial_state=state)
    second = scheduler.start_schedule_by_cycle(deepcopy(problem), initial_state=state)
    assert second.cycle_diagnostics["moveTemplateStatus"] == "hit"
    assert second.machine_moves == first.machine_moves
    assert state.to_update() == initial


def test_fingerprint_ignores_mapping_order_but_preserves_wafer_order():
    """跨进程构造字典时顺序可不同，真实发片列表顺序仍是必须区分的语义。"""
    problem = builders.parallel_problem(3)
    reordered = deepcopy(problem)
    reordered.chambers = dict(reversed(list(reordered.chambers.items())))
    reordered.robots = dict(reversed(list(reordered.robots.items())))
    original = template_table.template_key(problem, None, 0, {"a": 1, "b": 2})
    assert template_table.template_key(reordered, None, 0, {"b": 2, "a": 1}) == original
    reordered.wafers.reverse()
    assert template_table.template_key(reordered, None, 0, {"b": 2, "a": 1}) != original
