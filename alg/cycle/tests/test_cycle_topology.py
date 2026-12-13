"""Cycle 策略的路线识别与适用性边界测试。

覆盖能力边界：``src/planning/topology.py`` 把编译后的
Problem 解释成四种路线模板所需的事实（路线类型、A/B 压力域别名、PM 别名、
ATM/VAC 身份），并在前提不成立时给出稳定错误码。

断言只绑定稳定契约：错误码与别名映射。中文文案不作为断言目标，避免把
措辞变化误报成回归。
"""

from __future__ import annotations

import pytest

from src.planning.topology import (
    ROUTE_KIND_MIXED, ROUTE_KIND_PARALLEL, ROUTE_KIND_SERIAL, ROUTE_KIND_SINGLE_NODE,
    STARTUP_ROUND_COUNT, CycleTopology, CycleUnsupported, analyze_cycle_topology,
)
from tests.support import cycle_builders as builders


@pytest.mark.parametrize("released", [False, True], ids=["waiting-at-port", "in-transit"])
@pytest.mark.parametrize("prefix_count", [0, 1, 3])
def test_parallel_assignment_survives_recompute_without_product_in_pm(released, prefix_count):
    """旧批次即使尚未发片，也保留原轮转；持片时不能改派到 Dummy 占用腔。"""
    from src.runtime.reschedule import _trim_wafer
    from src.machine.state import SlotPhase
    from copy import deepcopy
    from dataclasses import replace
    from src.planning.topology import apply_cycle_chamber_assignments, restore_cycle_assignment_phase
    problem = builders.cycle_problem(wafer_count=6, process_candidates=[["PM1", "PM2", "PM3"]])
    topology = _topology(problem)
    apply_cycle_chamber_assignments(problem, topology)
    remaining = problem.wafers[2:]
    problem.wafers = [_trim_wafer(wafer, 0, wafer.stages[0].chamber, wafer.stages[0].slot + 1,
                                  SlotPhase.COMPLETED) for wafer in remaining]
    for wafer in problem.wafers:
        wafer.already_released = released
    prefix = []
    for index in range(prefix_count):
        dummy = deepcopy(problem.wafers[0])
        dummy.mat_id = 100000 + index
        dummy.already_released = True
        dummy.cycle_parallel_chamber = ""
        dummy.stages[2].dummy_owner = "PJ1"
        prefix.append(dummy)
    topology = replace(_topology(problem), feed_order=tuple(prefix + problem.wafers))
    restored = restore_cycle_assignment_phase(topology, {})
    assert restored.assignment_phase == (2 - prefix_count) % 3
    apply_cycle_chamber_assignments(problem, restored)
    assert [wafer.stages[2].chamber for wafer in problem.wafers] == ["PM3", "PM1", "PM2", "PM3"]

# 用于构造拒绝分支的合成上限值；具体数值无业务含义，只需大于 0 触发约束。
RESIDENCY_LIMIT_SECONDS = 30.0
QTIME_LIMIT_SECONDS = 45.0


def _topology(problem, **options) -> CycleTopology:
    """断言输入被支持，并返回识别结果。"""
    result = analyze_cycle_topology(problem, **options)
    assert isinstance(result, CycleTopology), getattr(result, "detail", result)
    return result


def _rejection(problem, **options) -> CycleUnsupported:
    """断言输入被拒绝，并返回结构化原因。"""
    result = analyze_cycle_topology(problem, **options)
    assert isinstance(result, CycleUnsupported), "期望拒绝该输入，但识别成功"
    return result


class TestRouteKindIdentification:
    """四种受支持路线必须被区分开，且别名映射可复现。"""

    @pytest.mark.parametrize(
        "factory, expected_kind, expected_chambers",
        [
            (builders.single_node_problem, ROUTE_KIND_SINGLE_NODE, {"PM1": "PM1"}),
            (
                builders.parallel_problem,
                ROUTE_KIND_PARALLEL,
                {"PM1": "PM1", "PM2": "PM2", "PM3": "PM3"},
            ),
            (builders.serial_problem, ROUTE_KIND_SERIAL, {"PM1": "PM1", "PM2": "PM2"}),
            (
                builders.mixed_problem,
                ROUTE_KIND_MIXED,
                {"PM1": "PM1", "PM2": "PM2", "PM3": "PM3"},
            ),
        ],
    )
    def test_route_kind_and_chamber_aliases(
        self, factory, expected_kind, expected_chambers
    ):
        topology = _topology(factory(6))
        assert topology.route_kind == expected_kind
        assert dict(topology.chamber_aliases) == expected_chambers

    def test_startup_round_count_matches_route_kind(self):
        for factory, kind in (
            (builders.single_node_problem, ROUTE_KIND_SINGLE_NODE),
            (builders.parallel_problem, ROUTE_KIND_PARALLEL),
            (builders.serial_problem, ROUTE_KIND_SERIAL),
            (builders.mixed_problem, ROUTE_KIND_MIXED),
        ):
            topology = _topology(factory(6))
            assert topology.startup_round_count == STARTUP_ROUND_COUNT[kind]

    def test_robot_roles_and_pressure_domain_aliases(self):
        topology = _topology(builders.single_node_problem(4))
        assert topology.atmosphere_robot == builders.ATMOSPHERE_ROBOT
        assert topology.vacuum_robot == builders.VACUUM_ROBOT
        assert topology.pressure_domains == (
            builders.LOAD_LOCK_A,
            builders.LOAD_LOCK_B,
        )
        assert topology.pressure_domain_alias(builders.LOAD_LOCK_A) == "A"
        assert topology.pressure_domain_alias(builders.LOAD_LOCK_B) == "B"

    def test_feed_order_follows_compiled_input_order(self):
        problem = builders.single_node_problem(3)
        topology = _topology(problem)
        assert [wafer.mat_id for wafer in topology.feed_order] == [
            wafer.mat_id for wafer in problem.wafers
        ]


class TestFixedAssignmentRules:
    """固定分配规则是模板的一部分，必须按输入序号可复现地推导。"""

    def test_feed_lock_alternates_between_pressure_domains(self):
        topology = _topology(builders.single_node_problem(4))
        assert [topology.feed_lock(round_index) for round_index in range(1, 5)] == [
            builders.LOAD_LOCK_A,
            builders.LOAD_LOCK_B,
            builders.LOAD_LOCK_A,
            builders.LOAD_LOCK_B,
        ]

    def test_feed_lock_rejects_zero_based_round(self):
        topology = _topology(builders.single_node_problem(2))
        with pytest.raises(ValueError):
            topology.feed_lock(0)

    def test_parallel_route_rotates_three_chambers(self):
        topology = _topology(builders.parallel_problem(7))
        node = topology.process_nodes[0]
        assigned = [
            topology.assigned_chamber(ordinal, node) for ordinal in range(1, 8)
        ]
        assert assigned == ["PM1", "PM2", "PM3", "PM1", "PM2", "PM3", "PM1"]

    def test_mixed_route_alternates_second_stage_chambers(self):
        topology = _topology(builders.mixed_problem(4))
        first, second = topology.process_nodes
        assert [
            topology.assigned_chamber(ordinal, first) for ordinal in range(1, 5)
        ] == ["PM1"] * 4
        assert [
            topology.assigned_chamber(ordinal, second) for ordinal in range(1, 5)
        ] == ["PM2", "PM3", "PM2", "PM3"]

    def test_assigned_chamber_rejects_zero_based_ordinal(self):
        topology = _topology(builders.single_node_problem(2))
        with pytest.raises(ValueError):
            topology.assigned_chamber(0, topology.process_nodes[0])


class TestApplicabilityRejections:
    """不满足前提的输入必须带稳定错误码明确拒绝，不能悄悄放宽约束。"""

    def test_empty_input_is_reported_as_empty_not_unsupported_shape(self):
        assert _rejection(builders.single_node_problem(0)).reason == "empty-input"

    def test_single_hand_vacuum_robot_is_rejected(self):
        """VAC 必须能换片；缺少这项能力时四条模板都不可行。"""
        problem = builders.single_node_problem(4, vacuum_dual_hand=False)
        assert _rejection(problem).reason == "vacuum-swap-capability-missing"

    def test_single_hand_atmosphere_robot_is_accepted(self):
        """ATM 单臂不可换片是目标设备的真实能力，不得在路线规划前拒绝。"""
        problem = builders.single_node_problem(4)
        atmosphere = problem.robots[builders.ATMOSPHERE_ROBOT]
        assert int(atmosphere.capacity) == builders.SINGLE_HAND_COUNT
        assert not bool(atmosphere.can_swap)
        assert isinstance(analyze_cycle_topology(problem), CycleTopology)

    def test_single_slot_loadlock_cannot_host_swap_transaction(self):
        problem = builders.single_node_problem(4, loadlock_capacity=1)
        assert _rejection(problem).reason == "loadlock-swap-unreachable"

    def test_single_shared_loadlock_uses_distinct_mode(self):
        """单组进出已开放，必须识别成独立模式，不能冒充 A/B 双锁。"""
        problem = builders.single_node_problem(
            4, loadlock_candidates=(builders.LOAD_LOCK_A,)
        )
        topology = analyze_cycle_topology(problem)
        assert isinstance(topology, CycleTopology)
        assert topology.lock_mode == "single-bidirectional"
        assert topology.pressure_domains == (builders.LOAD_LOCK_A,)
        assert topology.startup_round_count == 1

    def test_three_single_chamber_process_stages_are_serial(self):
        """三道唯一腔工序属于串行，启动轮数等于三个驻留位加持成品位。"""
        topology = _topology(builders.three_stage_serial_problem(6))
        assert topology.route_kind == ROUTE_KIND_SERIAL
        assert topology.startup_round_count == 4
        assert dict(topology.chamber_aliases) == {
            "PM1": "PM1",
            "PM2": "PM2",
            "PM3": "PM3",
        }

    def test_three_stage_route_with_parallel_node_remains_rejected(self):
        """只开放纯串行，不顺带放宽三层混合或并行路线。"""
        problem = builders.cycle_problem(
            process_candidates=[["PM1"], ["PM2", "PM3"], ["PM4"]],
            wafer_count=4,
        )
        assert _rejection(problem).reason == "unsupported-route-shape"

    def test_three_stage_dedicated_serial_is_supported(self):
        """固定单进单出沿三道唯一腔接力，启动轮数等于三个驻留位。"""
        problem = builders.dedicated_cycle_problem(
            4,
            process_candidates=(("PM1",), ("PM2",), ("PM3",)),
        )
        topology = _topology(problem)
        assert topology.lock_mode == "dedicated-entry-exit"
        assert topology.route_kind == ROUTE_KIND_SERIAL
        assert topology.startup_round_count == 3

    def test_parallel_first_stage_with_single_second_stage_is_mixed(self):
        """首工序两腔、后工序单腔属于混合路线，不能误拒绝。"""
        problem = builders.cycle_problem(
            process_candidates=[["PM1", "PM2"], ["PM3"]],
            wafer_count=4,
        )
        topology = analyze_cycle_topology(problem)
        assert isinstance(topology, CycleTopology)
        assert topology.route_kind == "mixed"
        assert topology.startup_round_count == 4

    def test_both_stages_parallel_remain_rejected(self):
        """本次不扩大到两层均并行，保留复杂路线准入边界。"""
        problem = builders.cycle_problem(
            process_candidates=[["PM1", "PM2"], ["PM3", "PM4"]], wafer_count=4,
        )
        assert _rejection(problem).reason == "unsupported-route-shape"

    def test_residency_limit_is_rejected(self):
        problem = builders.single_node_problem(4)
        process_stage = next(
            stage for stage in problem.wafers[0].stages if stage.stage_type == "process"
        )
        process_stage.residency = RESIDENCY_LIMIT_SECONDS
        assert _rejection(problem).reason == "residency-not-supported"

    def test_qtime_limit_is_rejected(self):
        problem = builders.single_node_problem(4)
        process_stage = next(
            stage for stage in problem.wafers[0].stages if stage.stage_type == "process"
        )
        process_stage.qtime = QTIME_LIMIT_SECONDS
        assert _rejection(problem).reason == "qtime-not-supported"

    def test_empty_chamber_cleaning_is_accepted(self):
        """PreClean / PostClean / 产品周期清洁是本轮承接的空腔清洁。"""
        problem = builders.single_node_problem(
            4,
            pre_clean_seconds=12.0,
            post_clean_seconds=15.0,
            wac_trigger=2,
            wac_seconds=9.0,
        )
        assert isinstance(analyze_cycle_topology(problem), CycleTopology)

    def test_dummy_cleaning_is_still_rejected(self):
        """打开空腔清洁不得误放行需要 Dummy 搬运的输入。"""
        from src.model import CleanSpec

        problem = builders.single_node_problem(4)
        problem.dummy_clean.append(
            CleanSpec(["PM1"], 10.0, "Dummy", "PreDummyClean", "PJ1")
        )
        assert _rejection(problem).reason == "dummy-cleaning-not-supported"

    def test_dummy_wac_is_still_rejected(self):
        """DummyWAC 需要 Dummy 搬运，不能当成产品空腔 WacClean 放行。"""
        from src.model import CleanSpec

        problem = builders.single_node_problem(4)
        problem.dummy_wac.append(
            CleanSpec(["PM1"], 10.0, "DummyWac", "PreWacClean", "PJ1")
        )
        assert _rejection(problem).reason == "dummy-cleaning-not-supported"

    def test_dual_chamber_logical_pairing_is_accepted(self):
        """编译后的双腔逻辑对片与单片模板同构，每个压力域仍只容纳一个单元。"""
        problem = builders.single_node_problem(4)
        problem.dual_view = {"pair_members": {"1000": [1000, 1001]}}
        assert isinstance(analyze_cycle_topology(problem), CycleTopology)

    def test_cloned_route_instance_names_are_compatible(self):
        """同一模板被平台按 CJob 克隆成不同实例名时，仍视为兼容路线。"""
        problem = builders.single_node_problem(4)
        problem.wafers[1].route_name = "PM1__2.C2.P1"
        problem.wafers[2].route_name = "PM1__1.C1.P1"
        assert isinstance(analyze_cycle_topology(problem), CycleTopology)

    def test_mixed_route_shapes_are_rejected(self):
        """真正不同的加工链形态必须拒绝，不能靠改名蒙混。"""
        problem = builders.single_node_problem(4)
        for stage in problem.wafers[1].stages:
            if stage.stage_type == "process":
                stage.cands = ["PM2"]
                stage.chamber = "PM2"
        assert _rejection(problem).reason == "mixed-routes-not-supported"

    def test_nonempty_station_snapshot_is_accepted(self):
        """CJobCycle 补片与重算允许加工腔已有在制晶圆。"""
        problem = builders.single_node_problem(4)

        class _Slot:
            material = 1000

        class _Station:
            slots = {0: _Slot()}

        class _Snapshot:
            stations = {"PM1": _Station()}
            robots = {}

        assert isinstance(
            analyze_cycle_topology(problem, initial_state=_Snapshot()),
            CycleTopology,
        )

    def test_trimmed_residual_wafer_is_compatible_with_full_route_peers(self):
        """残留晶圆裁掉入口前缀后，只要加工链是参考路线后缀就应准入。"""
        problem = builders.serial_problem(3)
        residual = problem.wafers[0]
        process_index = next(
            index
            for index, stage in enumerate(residual.stages)
            if stage.stage_type == "process"
        )
        residual.stages = residual.stages[process_index:]
        residual.transports = residual.transports[process_index:]
        for index, stage in enumerate(residual.stages):
            stage.j = index
        residual.already_released = True
        topology = _topology(problem)
        assert topology.route_kind == ROUTE_KIND_SERIAL

    def test_pinned_in_process_parallel_wafer_matches_reference_node(self):
        """编译把在制片钉到当前腔后，残留链仍对齐并行参考节点。"""
        from src.machine.state import SlotPhase
        from src.runtime.reschedule import _trim_wafer

        problem = builders.parallel_problem(4)
        residual = problem.wafers[0]
        process_index = next(
            index
            for index, stage in enumerate(residual.stages)
            if stage.stage_type == "process"
        )
        problem.wafers[0] = _trim_wafer(
            residual, process_index, "PM1", 1, SlotPhase.UNPROCESSED,
        )
        topology = _topology(problem)
        assert topology.route_kind == ROUTE_KIND_PARALLEL

    def test_pinned_foreign_chamber_residual_is_still_rejected(self):
        """残留片钉到参考路线没有的腔，仍须按混跑拒绝。"""
        from src.machine.state import SlotPhase
        from src.runtime.reschedule import _trim_wafer

        problem = builders.single_node_problem(4)
        residual = problem.wafers[0]
        process_index = next(
            index
            for index, stage in enumerate(residual.stages)
            if stage.stage_type == "process"
        )
        problem.wafers[0] = _trim_wafer(
            residual, process_index, "PM2", 1, SlotPhase.UNPROCESSED,
        )
        assert _rejection(problem).reason == "mixed-routes-not-supported"

    def test_material_in_load_port_does_not_block_cold_start(self):
        """原 LP 上的待发晶圆是正常冷启动现场，不属于在机残留。"""
        problem = builders.single_node_problem(4)

        class _Slot:
            material = 1000

        class _Station:
            slots = {0: _Slot()}

        class _Snapshot:
            stations = {builders.LOAD_PORT: _Station()}
            robots = {}

        assert isinstance(
            analyze_cycle_topology(problem, initial_state=_Snapshot()),
            CycleTopology,
        )


class TestCycleChamberAssignments:
    """固定分配必须钉加工腔，重算时还要钉入口 LoadLock。"""

    def test_running_prepare_singleton_keeps_committed_process_chamber(self):
        """实时层收窄的单腔候选必须优先于重算后的轮转序号。"""
        from src.planning.topology import apply_cycle_chamber_assignments

        problem = builders.parallel_problem(4)
        topology = _topology(problem)
        wafer = problem.wafers[1]
        process_stage = next(
            stage for stage in wafer.stages if stage.stage_type == "process"
        )
        process_stage.select_chamber("PM3")
        process_stage.cands = ["PM3"]

        apply_cycle_chamber_assignments(problem, topology)

        assert process_stage.chamber == "PM3"
        assert process_stage.cands == ["PM3"]

    def test_shared_parallel_recompute_restores_phase_after_running_prepare(self):
        """共享锁重算须由在制片恢复相位，使承诺片之后继续固定轮转。"""
        from src.planning.topology import apply_cycle_chamber_assignments, restore_cycle_assignment_phase

        material_ids = list(range(26, 34))
        problem = builders.parallel_problem(
            len(material_ids),
            material_ids=material_ids,
        )
        topology = _topology(problem)
        committed_stage = next(
            stage
            for stage in problem.wafers[4].stages
            if stage.stage_type == "process"
        )
        committed_stage.select_chamber("PM3")
        committed_stage.cands = ["PM3"]

        topology = restore_cycle_assignment_phase(
            topology,
            {27: "PM3", 28: "PM1", 29: "PM2"},
        )
        apply_cycle_chamber_assignments(
            problem,
            topology,
            occupied_chambers={27: "PM3", 28: "PM1", 29: "PM2"},
        )

        assigned = {
            wafer.mat_id: next(
                stage.chamber
                for stage in wafer.stages
                if stage.stage_type == "process"
            )
            for wafer in problem.wafers[4:7]
        }
        assert topology.assignment_phase == 1
        assert assigned == {30: "PM3", 31: "PM1", 32: "PM2"}

    def test_assigned_entry_lock_overrides_compiler_default(self):
        """循环分配的入口锁在候选内时，必须覆盖编译默认腔。"""
        from src.planning.topology import apply_cycle_chamber_assignments, locate_loadlock_stages

        problem = builders.single_node_problem(2)
        topology = _topology(problem)
        wafer = problem.wafers[1]
        entry_index, _ = locate_loadlock_stages(wafer)
        assert entry_index is not None
        stage = wafer.stages[entry_index]
        stage.cands = [builders.LOAD_LOCK_A, builders.LOAD_LOCK_B]
        stage.chamber = builders.LOAD_LOCK_B
        apply_cycle_chamber_assignments(
            problem,
            topology,
            assigned_locks={wafer.mat_id: builders.LOAD_LOCK_A},
        )
        assert wafer.stages[entry_index].chamber == builders.LOAD_LOCK_A

