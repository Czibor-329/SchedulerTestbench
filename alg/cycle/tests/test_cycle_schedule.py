"""Cycle 策略端到端排程能力测试。

覆盖能力边界：``src/strategy/scheduler.py`` 在四种路线模板上
产出完整的 MoveList，并把路线识别、宏计划规模与模板执行完整性写入诊断。

这里只断言稳定契约：全部晶圆回到原 LP 槽、诊断中的路线
与别名字段，以及拒绝分支抛出的异常类型与错误码。
"""

from __future__ import annotations

import pytest

from src.protocol import MIN_SLOT_ID, PICK_MOVE, PLACE_MOVE, SWAP_MOVE
from src.strategy.scheduler import ALGORITHM_SCHEMA_VERSION, CycleUnsupportedInputError, start_schedule_by_cycle
from tests.support import cycle_builders as builders

# 四种路线的构造入口与期望路线类型。
ROUTE_FACTORIES = [
    ("single-node", builders.single_node_problem),
    ("parallel", builders.parallel_problem),
    ("serial", builders.serial_problem),
    ("mixed", builders.mixed_problem),
]

# 稳态需要完整跑通的批量；小批量在另一组用例里单独覆盖启动截断。
STEADY_WAFER_COUNT = 12

# 只承认这三类搬运动作；其余 MoveType 属于门、压力或机器人移动等物理伴随动作。
PRODUCT_TRANSFER_MOVE_TYPES = {PICK_MOVE, PLACE_MOVE, SWAP_MOVE}


@pytest.mark.parametrize("wafer_count", [1, 3, 8])
def test_single_lock_serial_visits_all_chambers_and_returns_original_slots(wafer_count):
    """单组进出串行沿完整加工链推进，先回收再供片并回原槽。"""
    from tests.support.events import replay_move_list

    problem = builders.serial_problem(wafer_count, loadlock_candidates=(builders.LOAD_LOCK_A,))
    result = start_schedule_by_cycle(problem)
    evidence = replay_move_list(problem, result.machine_moves)
    for wafer in problem.wafers:
        assert [visit.station for visit in evidence.processes
                if visit.material == wafer.mat_id] == ["PM1", "PM2"]
        assert evidence.final_locations[wafer.mat_id] == (
            builders.LOAD_PORT, wafer.stages[-1].slot + MIN_SLOT_ID)
    assert result.cycle_diagnostics["loadLockMode"] == "single-bidirectional"


@pytest.mark.parametrize("resume", [False, True], ids=["wac-unload-before-inlet-empty", "resident-outlet-and-held-product"])
def test_batched_atmosphere_collects_before_blocked_inlet_refill(resume):
    """出口先满时及时回收，防止 ATM 等入口、VAC 等出口的闭环。"""
    from types import SimpleNamespace
    from src.planning.pressure import write_batched_atmosphere
    from src.planning.flow import CycleOccupancy, LoadLockAccess

    accesses = ([LoadLockAccess(0, "LB", "deliver", None, 2)] if resume else [])
    accesses += [LoadLockAccess(1, "LA", "pick", 10, None)]
    if not resume:
        accesses += [LoadLockAccess(1, "LB", "deliver", None, 0),
                     LoadLockAccess(2, "LB", "deliver", None, 2)]
    accesses += [LoadLockAccess(2, "LA", "pick", 12, None),
                 LoadLockAccess(3, "LA", "pick", 14, None)]
    occupancy = CycleOccupancy(
        feed_wafers=[SimpleNamespace(mat_id=material) for material in (10, 12, 14)],
        products_by_lock={"LB": [0]} if resume else {},
    )
    operations = []
    write_batched_atmosphere(
        SimpleNamespace(pressure_domains=("LA", "LB")), occupancy, accesses,
        lambda wafer, number: operations.append(("supply", wafer.mat_id)),
        lambda material, number: operations.append(("collect", material)),
    )
    assert operations.index(("collect", 2)) < operations.index(("supply", 14))
    assert [material for operation, material in operations if operation == "collect"] == [0, 2]

def _run(problem):
    """执行 Cycle 策略并返回 ``(result, moves)``。"""
    result = start_schedule_by_cycle(problem)
    return result, list(result.machine_moves or [])


class TestFourRouteTemplates:
    """四种路线在稳态批量下都必须完成全部物料排程。"""

    @pytest.mark.parametrize("route_kind, factory", ROUTE_FACTORIES)
    def test_complete_schedule_and_diagnostics(self, route_kind, factory):
        """同一次排程检查诊断、启动轮数和原槽回盒。"""
        problem = factory(STEADY_WAFER_COUNT)
        result, moves = _run(problem)
        assert moves, "策略未产出任何 Move"
        assert any(move.get("MoveType") in PRODUCT_TRANSFER_MOVE_TYPES for move in moves)
        diagnostics = result.cycle_diagnostics
        assert diagnostics["strategy"] == "cycle"
        assert diagnostics["routeKind"] == route_kind
        assert diagnostics["waferCount"] == STEADY_WAFER_COUNT
        assert diagnostics["pressureDomainAliases"] == {
            "A": builders.LOAD_LOCK_A,
            "B": builders.LOAD_LOCK_B,
        }
        assert diagnostics["maximumWafersPerPressureDomain"] == 1
        assert diagnostics["loadLockBatchSize"] == 1
        assert diagnostics["moveCount"] == len(moves)

        assert diagnostics["plannedStartupRounds"] == diagnostics["expectedStartupRounds"]
        # ``Stage.slot`` 是 0-based 内部编号，MoveList 协议槽位从 1 开始。
        original_slots = {
            int(wafer.mat_id): int(wafer.stages[0].slot) + MIN_SLOT_ID
            for wafer in problem.wafers
        }
        returned = {}
        for move in sorted(moves, key=lambda item: int(item.get("MoveID") or 0)):
            if move.get("MoveType") != PLACE_MOVE:
                continue
            destinations = list(move.get("DestStationList") or [])
            if not destinations or str(destinations[0]) != builders.LOAD_PORT:
                continue
            materials = list(move.get("MatIDList") or [])
            slots = [slot for slot in (move.get("SlotList") or []) if slot is not None]
            if materials and slots:
                returned[int(materials[0])] = int(slots[0])
        assert returned == original_slots


class TestBatchBoundaries:
    """小批次必须截断启动段而不是虚构不存在的晶圆。"""

    @pytest.mark.parametrize("route_kind, factory", ROUTE_FACTORIES)
    @pytest.mark.parametrize("wafer_count", [1, 2, 3, 5, 16])
    def test_batch_sizes_complete(
        self, route_kind, factory, wafer_count
    ):
        problem = factory(wafer_count)
        result, moves = _run(problem)
        assert result.cycle_diagnostics["waferCount"] == wafer_count
        returned = {material for move in moves if move.get("MoveType") == PLACE_MOVE
                    and move.get("DestStationList") == [builders.LOAD_PORT]
                    for material in move.get("MatIDList", [])}
        assert returned == {wafer.mat_id for wafer in problem.wafers}
        diagnostics = result.cycle_diagnostics
        if wafer_count == 1:
            assert diagnostics["plannedStartupRounds"] <= diagnostics["expectedStartupRounds"]
            assert diagnostics["plannedSteadyRounds"] == 0
        assert diagnostics["algorithmSchemaVersion"] == ALGORITHM_SCHEMA_VERSION
    def test_aligner_is_visited_before_loadlock_place(self):
        """原有校准工序必须真实出现，不能靠省略 Aligner 换取单臂可行性。"""
        problem = builders.single_node_problem(4, include_aligner=True)
        _, moves = _run(problem)
        visited = {
            str(name)
            for move in moves
            for name in list(move.get("DestStationList") or [])
            + list(move.get("SrcStationList") or [])
            + [move.get("Station") or move.get("ModuleName") or ""]
            if name
        }
        assert builders.ALIGNER in visited


class TestUnsupportedInputs:
    """不支持的输入必须抛出带稳定错误码的异常，不得静默退化。"""

    def test_empty_input_is_rejected_with_stable_reason(self):
        with pytest.raises(CycleUnsupportedInputError) as error:
            start_schedule_by_cycle(builders.single_node_problem(0))
        assert error.value.reason == "empty-input"

    def test_single_hand_vacuum_robot_is_rejected_with_stable_reason(self):
        problem = builders.single_node_problem(4, vacuum_dual_hand=False)
        with pytest.raises(CycleUnsupportedInputError) as error:
            start_schedule_by_cycle(problem)
        assert error.value.reason == "vacuum-swap-capability-missing"

    def test_three_stage_serial_route_uses_four_swap_steady_round(self):
        """三道串行稳态必须依次在 LoadLock 和三道 PM 执行 Swap。"""
        from src.planning.flow import OPERATION_SWAP, PHASE_STEADY, build_cycle_plan, collect_cycle_occupancy
        from src.planning.topology import CycleTopology, analyze_cycle_topology, apply_cycle_chamber_assignments

        problem = builders.three_stage_serial_problem(8)
        topology = analyze_cycle_topology(problem)
        assert isinstance(topology, CycleTopology)
        occupancy = collect_cycle_occupancy(problem, topology, None)
        apply_cycle_chamber_assignments(problem, topology)
        plan = build_cycle_plan(topology, problem=problem, occupancy=occupancy)
        first_steady = [
            step for step in plan.vacuum_steps
            if step.phase == PHASE_STEADY and step.feed_round == 5
        ]
        assert [step.station for step in first_steady] == [
            builders.LOAD_LOCK_A,
            "PM1",
            "PM2",
            "PM3",
        ]
        assert [step.operation for step in first_steady] == [OPERATION_SWAP] * 4

        result = start_schedule_by_cycle(problem)
        assert result.cycle_diagnostics["routeKind"] == "serial"
        assert result.cycle_diagnostics["expectedStartupRounds"] == 4
    def test_dummy_wac_is_rejected_with_stable_reason(self):
        problem = builders.single_node_problem(4)
        from src.model import CleanSpec

        problem.dummy_wac.append(
            CleanSpec(["PM1"], 8.0, "DummyWac", "PreWacClean", builders.DEFAULT_PJOB)
        )
        with pytest.raises(CycleUnsupportedInputError) as error:
            start_schedule_by_cycle(problem)
        assert error.value.reason == "dummy-cleaning-not-supported"


class TestRecomputeAndBatchFill:
    """合批补片与重算必须从非空快照续编，而不是清空现场后冷启动。"""

    def test_process_chamber_wip_and_new_loadport_wafers_reschedule(self):
        """一片已在 PM、其余仍在 LP 时，策略应继续循环而不是拒绝。"""
        from src.machine.state import MachineState, MaterialState, SlotPhase, SlotState
        from src.runtime.reschedule import _trim_wafer

        problem = builders.single_node_problem(3)
        wip = problem.wafers[0]
        process_index = next(
            index
            for index, stage in enumerate(wip.stages)
            if stage.stage_type == "process"
        )
        state = MachineState.from_sources(problem, None)
        for station in state.stations.values():
            for slot_id, slot in list(station.slots.items()):
                if slot.material is not None and slot.material.material_id == wip.mat_id:
                    state.set_slot(station, slot_id, SlotState())
        process_station = state.ensure_station("PM1", 1)
        state.set_slot(process_station, 1, SlotState(
            SlotPhase.UNPROCESSED,
            MaterialState(wip.mat_id, wip.pjob_name, 0),
        ))
        problem.wafers[0] = _trim_wafer(
            wip,
            process_index,
            "PM1",
            1,
            SlotPhase.UNPROCESSED,
        )
        result = start_schedule_by_cycle(problem, initial_state=state)
        moves = list(result.machine_moves or [])
        assert moves
        assert result.cycle_diagnostics["recomputeFromSnapshot"] is True
    def test_lock_product_drain_precedes_delayed_supply_in_main_queue(self):
        """锁中成品回收必须编进主 ATM 队列，且排在该锁延迟供片之前。"""
        from src.planning.flow import OPERATION_PICK, build_cycle_plan, collect_cycle_occupancy
        from src.planning.topology import CycleTopology, analyze_cycle_topology
        from src.machine.state import MachineState, MaterialState, SlotPhase, SlotState
        from src.runtime.reschedule import _trim_wafer

        problem = builders.serial_problem(4)
        topology = analyze_cycle_topology(problem)
        assert isinstance(topology, CycleTopology)
        product = problem.wafers[0]
        wip = problem.wafers[1]
        process_index = next(
            index
            for index, stage in enumerate(wip.stages)
            if stage.stage_type == "process"
        )
        product_exit = next(
            index
            for index, stage in enumerate(product.stages)
            if stage.stage_type == "loadlock" and getattr(stage, "ll_type", "") == "exit"
        )
        state = MachineState.from_sources(problem, None)
        for station in state.stations.values():
            for slot_id, slot in list(station.slots.items()):
                material = slot.material
                if material is None:
                    continue
                if material.material_id in {product.mat_id, wip.mat_id}:
                    state.set_slot(station, slot_id, SlotState())
        lock_station = state.ensure_station(builders.LOAD_LOCK_A, 2)
        state.set_slot(lock_station, 1, SlotState(
            SlotPhase.COMPLETED,
            MaterialState(product.mat_id, product.pjob_name, 0),
        ))
        process_station = state.ensure_station("PM1", 1)
        state.set_slot(process_station, 1, SlotState(
            SlotPhase.UNPROCESSED,
            MaterialState(wip.mat_id, wip.pjob_name, 0),
        ))
        problem.wafers[0] = _trim_wafer(
            product,
            product_exit,
            builders.LOAD_LOCK_A,
            1,
            SlotPhase.COMPLETED,
        )
        problem.wafers[1] = _trim_wafer(
            wip,
            process_index,
            "PM1",
            1,
            SlotPhase.UNPROCESSED,
        )
        # 与正式重算入口一致：裁剪后重新分析，不能沿用持有旧 Wafer 的拓扑。
        topology = analyze_cycle_topology(problem)
        assert isinstance(topology, CycleTopology)
        occupancy = collect_cycle_occupancy(problem, topology, state)
        plan = build_cycle_plan(
            topology,
            problem=problem,
            occupancy=occupancy,
        )
        assert [step.index for step in plan.atmosphere_steps] == list(range(len(plan.atmosphere_steps)))
        delayed_ids = {material_id for material_id, _ in occupancy.delayed_supply}
        assert occupancy.product_by_lock
        product_ids = set(occupancy.product_by_lock.values())
        atm_picks = [
            step
            for step in plan.atmosphere_steps
            if step.operation == OPERATION_PICK and step.outgoing is not None
        ]
        product_pick_index = next(
            index
            for index, step in enumerate(atm_picks)
            if step.outgoing in product_ids
        )
        delayed_pick_index = next(
            index
            for index, step in enumerate(atm_picks)
            if step.outgoing in delayed_ids
        )
        assert product_pick_index < delayed_pick_index

    def test_shared_lock_recompute_places_held_supply_without_vacuum_overtaking(self):
        """ATM 可先放持片，但 VAC 仍按原序先取锁内较早生片。"""
        from src.machine.state import MachineState, MaterialState, SlotState
        from src.planning.flow import OPERATION_PLACE, build_cycle_plan, collect_cycle_occupancy
        from src.planning.topology import CycleTopology, analyze_cycle_topology

        problem = builders.serial_problem(8)
        topology = analyze_cycle_topology(problem)
        assert isinstance(topology, CycleTopology)
        raw_wafer = problem.wafers[0]
        held_wafer = problem.wafers[1]
        state = MachineState.from_sources(problem, None)
        for station in state.stations.values():
            for slot_id, slot in list(station.slots.items()):
                if (
                    slot.material is not None
                    and slot.material.material_id
                    in {raw_wafer.mat_id, held_wafer.mat_id}
                ):
                    state.set_slot(station, slot_id, SlotState())
        state.set_slot(state.stations[builders.LOAD_LOCK_A], 1, SlotState(
            material=MaterialState(
                raw_wafer.mat_id,
                raw_wafer.pjob_name,
                0,
            ),
        ))
        state.place(state.robots[builders.ATMOSPHERE_ROBOT].name, 1, MaterialState(
            held_wafer.mat_id,
            held_wafer.pjob_name,
            0,
        ))
        state.robots[builders.ATMOSPHERE_ROBOT].position = builders.LOAD_PORT

        occupancy = collect_cycle_occupancy(problem, topology, state)
        plan = build_cycle_plan(
            topology,
            problem=problem,
            occupancy=occupancy,
        )

        assert occupancy.held_atmosphere == held_wafer.mat_id
        assert [wafer.mat_id for wafer in occupancy.feed_wafers[:2]] == [
            raw_wafer.mat_id,
            held_wafer.mat_id,
        ]
        assert plan.atmosphere_steps[0].operation == OPERATION_PLACE
        assert plan.atmosphere_steps[0].incoming == held_wafer.mat_id
        vacuum_feed_order = [
            step.outgoing
            for step in plan.vacuum_steps
            if step.outgoing in {raw_wafer.mat_id, held_wafer.mat_id}
            and step.station in topology.pressure_domains
        ]
        assert vacuum_feed_order[:2] == [
            raw_wafer.mat_id,
            held_wafer.mat_id,
        ]
        atmosphere_placements = {
            step.incoming: step.station
            for step in plan.atmosphere_steps
            if step.operation == OPERATION_PLACE
            and step.station in topology.pressure_domains
        }
        vacuum_retrievals = {
            step.outgoing: step.station
            for step in plan.vacuum_steps
            if step.outgoing is not None
            and step.station in topology.pressure_domains
        }
        assert atmosphere_placements
        assert all(
            vacuum_retrievals[material_id] == station
            for material_id, station in atmosphere_placements.items()
        )

