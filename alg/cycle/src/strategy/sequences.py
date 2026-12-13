"""生产 Cycle 单进单出两片批的有限序列族比较，不展开逐动作搜索树。

从同一现场分别完整展开前向 Swap 与双臂 backward。两者共享固定大气和
压力规则，清洁、驻留及手槽约束由 Machine 保证；失败候选不回退到自由搜索。
每代只选择一条完整序列，以最终工期比较，不跨代宣称全局最优。
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from time import perf_counter

from src.machine.engine import result_from_moves
from src.protocol import TIME_TOLERANCE, MachineDeadlockError
from src.machine.state import LoadLockState
from src.strategy.batch import BATCH_SIZE, DedicatedServiceMachine

# 单候选最多提交的原子动作数，避免错误输入导致无界推演。
MAXIMUM_ACTIONS = 20000

FORWARD_SWAP = 'forward-swap'
BACKWARD = 'dual-arm-backward'
FAMILIES = (FORWARD_SWAP, BACKWARD)


@dataclass
class FamilySchedule:
    """完整候选的输出、物理终态及比较证据；终态持有所选领域副作用。"""

    moves: list
    action_count: int
    family: str
    candidates: list
    seconds: float
    machine: object


class FamilySearchInfeasibleError(ValueError):
    """两个确定性序列族均失败，保留结构化拒绝证据供原 Cycle 接续。"""

    def __init__(self, candidates):
        """保存逐族错误，不把失败候选伪装成可行结果。"""
        self.candidates = candidates
        super().__init__(f'两个序列族均不可行：{candidates}')


def remaining_steps(machine, action):
    """按该片剩余真空加工级数排序，避免把串行中间片误认为最终成品。"""
    wafer = machine._wafer_by_material[action.material_ids[0]]
    remaining = 0
    for stage in wafer.stages[action.stage_index + 1:]:
        if stage.stage_type=='loadlock' and stage.ll_type=='exit':
            break
        remaining += int(stage.stage_type=='process' and stage.in_robot==action.robot)
    return remaining


def stable_order(action):
    """同一服务有多个等价物理候选时按真实完成时间、物料及槽位确定选择。"""
    return (action.finish_time, action.wafer_id, action.destination_station or '',
            action.destination_slot or 0, action.robot_slots)


def held_materials(machine):
    """读取真空两手的实际持片，不把大气持片计入真空容量。"""
    return [material.material_id for robot in machine.state.robots.values()
            if machine._primitive_actor(robot.name)=='vacuum'
            for material in robot.hands.values() if material is not None]


def next_process_stage(machine, material, index=None):
    """返回当前趟的下一个加工步骤；越过出口或归库后不借用未来复用趟的目标。"""
    wafer = machine._wafer_by_material[material]
    if index is None:
        state = machine.state.Materials[material]
        index = machine._stage_index(wafer, state, state.CurrentModuleName)
    for stage in wafer.stages[index + 1:]:
        if stage.ll_type == 'exit' or stage.stage_type in ('source', 'sink', 'buffer'):
            break
        if stage.stage_type == 'process':
            return stage
    return None


def next_process_chamber(machine, material, index=None):
    stage = next_process_stage(machine, material, index)
    return stage.chamber if stage is not None else None


def supports_batch_backward(machine):
    """判断每趟真空路线是否至多一道加工，且产品存在多个并行目标。"""
    parallel = False
    for wafer in machine.task.wafers:
        count = 0
        for stage in wafer.stages:
            if stage.ll_type == 'exit' or stage.stage_type in ('source', 'buffer', 'sink'):
                count = 0
            if stage.stage_type == 'process' and machine._primitive_actor(stage.in_robot) == 'vacuum':
                count += 1
                if count > 1:
                    return False
                if not stage.dummy_owner and len(stage.stations) > 1:
                    parallel = True
    return parallel


class ParallelBackwardBatch:
    """从真实现场恢复批次，逐批执行取入口、放 PM、取 PM、放出口四阶段。"""

    def __init__(self, machine, inlet):
        """保存入口与现场已有持片；初始持片先按原规则恢复落位。"""
        self.inlet = inlet
        self.phase = 'feed'
        self.members = []
        self.completed = set()
        self.expected = 0
        self.recovering = bool(held_materials(machine))

    def allowed_actions(self, machine, actions):
        """只返回当前批次当前阶段的真空动作；不提交 Machine 动作。"""
        if self.recovering:
            if held_materials(machine):
                return actions
            self.recovering = False
        if self.phase == 'feed' and not self.members:
            # 续排可能从旧模板的多个 PM 驻片起步，先逐批排出实际旧片。
            residents = [(action.wafer_id, action.material_ids[0]) for action in actions
                         if action.kind == 'pick' and action.source_station != self.inlet]
            if residents:
                self.members = list(dict.fromkeys(material for _, material in sorted(residents)))[:BATCH_SIZE]
                self.phase = 'unload'
                self.completed.clear()
        if self.phase == 'feed':
            return [action for action in actions if action.kind == 'pick' and action.source_station == self.inlet]
        next_material = next((material for material in self.members if material not in self.completed), None)
        if self.phase == 'unload':
            return [action for action in actions if action.kind == 'pick'
                    and action.material_ids[0] == next_material and action.source_station != self.inlet]
        return [action for action in actions if action.kind == 'place'
                and action.material_ids[0] == next_material
                and isinstance(machine.state.stations.get(action.destination_station), LoadLockState)
                == (self.phase == 'deliver')]

    def before_apply(self, machine, action):
        """首取时固定本批成员数；同腔重复访问按单片子段推进，避免占满两手。"""
        if self.recovering or action.actor != 'vacuum' or self.phase != 'feed' or self.members:
            return
        source = machine.state.stations[self.inlet]
        materials = [slot.material.material_id for slot in source.slots.values() if slot.material is not None]
        targets = {next_process_chamber(machine, material) for material in materials}
        self.expected = min(len(materials), len(targets))

    def after_apply(self, action):
        """仅在真实真空动作完成后推进批次，出口整批交付前不进入下一轮。"""
        if self.recovering or action.actor != 'vacuum':
            return
        material = action.material_ids[0]
        if self.phase == 'feed':
            self.members.append(material)
            if len(self.members) == self.expected:
                self.phase = 'place'
                self.completed.clear()
            return
        self.completed.add(material)
        if len(self.completed) == len(self.members):
            self.phase = {'place': 'unload', 'unload': 'deliver', 'deliver': 'feed'}[self.phase]
            self.completed.clear()
            if self.phase == 'feed':
                self.members.clear()


def forward_refill_pending(machine, action):
    """同腔同归属仍有后继访问时保留旧片，等待前向换片而非抢先排空。

    只约束空手卸片；手持生片后的独立卸片仍可满足 DummyWAC/空腔清洁。
    下一 PJob 的前缀不阻挡本任务尾片归库，也不预借未来 Dummy 库存。
    """
    current = machine._wafer_by_material[action.material_ids[0]]
    stage = current.stages[action.stage_index]
    owner = stage.dummy_owner or current.pjob_name
    if stage.dummy_owner and any(following.ll_type == 'entry'
                                for following in current.stages[action.stage_index + 1:]):
        # 同一库存片还需归库后再出库，不能为了等待产品换入而扣住它。
        return False
    for material, wafer in machine._wafer_by_material.items():
        location = machine.state.located(material)
        if material == current.mat_id or location is None:
            continue
        following = next_process_stage(machine, material, machine._stage_index(wafer, location))
        if (following is not None and following.chamber == action.source_station
                and (following.dummy_owner or wafer.pjob_name) == owner):
            return True
    return False


def family_actions(machine, actions, family, inlet, previous, *, parallel_clean_handoff=False):
    """先限定该族服务，再与固定大气服务合流，避免禁用动作占住事件队头。

    parallel_clean_handoff 仅在已识别的单工序并行路线开放入口受阻时的目标腔卸片。
    返回当前 revision 的候选引用，不提交动作或改变物理占用。
    """
    held = held_materials(machine)
    # 单工序并行入口已有后继片但其 Pick 被 PM 清洁守卫挡住时，允许先卸目标腔。
    # 不能坚持“先拿新片再卸旧片”而互等，也不扩大为卸掉其它 PM 的整批 backward。
    entry_picks = {action.material_ids[0] for action in actions
                   if action.kind == 'pick' and action.source_station == inlet}
    blocked_entry_targets = set()
    if parallel_clean_handoff:
        blocked_entry_targets = {next_process_chamber(machine, slot.material.material_id)
            for slot in machine.state.stations[inlet].slots.values()
            if slot.material is not None and slot.material.material_id not in entry_picks}
    returning = family == BACKWARD and any(
        action.kind == 'place' and remaining_steps(machine, action) == 0
        and machine._wafer_by_material[action.material_ids[0]].stages[action.stage_index + 1].ll_type == 'exit'
        for action in actions)
    allowed = []
    for action in actions:
        if family==BACKWARD and action.kind=='swap':
            continue
        if (family == FORWARD_SWAP and not held and action.kind == 'pick'
                and action.source_station != inlet and forward_refill_pending(machine, action)
                and action.source_station not in blocked_entry_targets):
            continue
        if family == BACKWARD and action.kind == 'pick' and action.source_station == inlet:
            target = next_process_chamber(machine, action.material_ids[0], action.stage_index)
            occupied = target and any(slot.material is not None
                for slot in machine.state.stations[target].slots.values())
            promised = target is not None and any(next_process_chamber(machine, material) == target for material in held)
            if returning or occupied or promised:
                continue
        if held and action.kind=='pick' and action.source_station==inlet:
            if family!=BACKWARD or len(held)!=1 or not previous or previous.kind!='pick' or previous.source_station!=inlet:
                continue
            probe = machine.fork(include_history=False)
            probe._current_actions = dict(machine._current_actions)
            probe.apply_action(action.action_id)
            if not any(candidate.kind=='place' and candidate.actor=='vacuum'
                       for candidate in probe.get_actions() if probe._batch_allowed(candidate)):
                continue
        allowed.append(action)
    return allowed


def select_action(machine, actions, family, inlet, previous):
    """依据固定序列族选择下一服务；backward 禁止 Swap，前向优先接力。

    连续入口 Pick 仅在第一片尚在手中时考虑，第二次取片后必须至少有一个
    合法 Place；该局部落位检查不产生新的序列候选。所有决策保持确定性。
    """
    if actions[0].actor == 'atmosphere':
        return actions[0]
    allowed = [action for action in actions if family != BACKWARD or action.kind != 'swap']
    if not allowed:
        raise ValueError('该序列族在当前现场无合法动作')
    held = held_materials(machine)
    entry = [action for action in allowed if action.kind=='pick' and action.source_station==inlet]
    placements = [action for action in allowed if action.kind in ('place','swap')]
    if family == BACKWARD and len(held)==1 and previous and previous.kind=='pick' and previous.source_station==inlet:
        # 双臂入口批服务连续取空；没有下游落位则不能为了取空而占满两手。
        if entry:
            return min(entry,key=stable_order)
    if family == BACKWARD:
        # 旧片先送出口；只有下游已卸净才给入口生片和 PM 补片让路。
        returns = [action for action in placements
            if machine._wafer_by_material[action.material_ids[0]].stages[action.stage_index + 1].ll_type == 'exit']
        if returns:
            return min(returns, key=stable_order)
    if held and placements:
        if family == FORWARD_SWAP:
            return min(placements,key=lambda action:(action.kind!='swap',*stable_order(action)))
        return min(placements,key=lambda action:(remaining_steps(machine,action),machine.feed_rank(action),*stable_order(action)))
    picks = [action for action in allowed if action.kind=='pick'
             and (not held or action.source_station!=inlet)]
    if not picks:
        raise ValueError('序列族持片无落位且没有合法卸片服务')
    if family == FORWARD_SWAP and not held and entry:
        return min(entry,key=stable_order)
    earliest = min(action.earliest_start for action in picks)
    ready = [action for action in picks if action.earliest_start<=earliest+TIME_TOLERANCE]
    return min(ready,key=lambda action:(action.source_station==inlet,
        remaining_steps(machine,action),*stable_order(action)))


def rollout_family(machine, family, inlet):
    """在独立 Machine 完整展开一个确定性序列族，输出真实 MoveList 与提交动作数。"""
    machine.continuous_entry_pick = family == BACKWARD
    parallel_route = supports_batch_backward(machine)
    batch = ParallelBackwardBatch(machine, inlet) if family == BACKWARD and parallel_route else None
    previous = None
    for action_count in range(MAXIMUM_ACTIONS):
        if machine._is_done():
            machine._close_orphan_doors()
            return machine.export_movelist(), action_count
        def vacuum_actions(available):
            """先应用序列族守卫，再实施并行 backward 的整批阶段屏障。"""
            allowed = family_actions(machine, available, family, inlet, previous,
                                     parallel_clean_handoff=parallel_route)
            return batch.allowed_actions(machine, allowed) if batch is not None else allowed
        actions = machine.eligible_actions(vacuum_filter=vacuum_actions)
        if not actions:
            raise machine._deadlock_error()
        action = select_action(machine,actions,family,inlet,previous)
        if batch is not None:
            batch.before_apply(machine, action)
        machine.apply_action(action.action_id)
        if batch is not None:
            batch.after_apply(action)
        if action.actor=='vacuum':
            previous = action
    raise ValueError('序列族展开超过最大动作数')


def search_family_schedule(machine, inlet):
    """仅评估两个完整候选，返回合法且工期最短者及逐族成败证据。

    输入现场不被修改；每个候选独立克隆并完整推演，没有合法候选时明确
    失败。候选的未来清洁与排空均纳入比较，不只评价入口锁的局部取空时刻。
    """
    started = perf_counter()
    reports, accepted = [], []
    for family in FAMILIES:
        candidate = machine.fork(include_history=True)
        try:
            moves, action_count = rollout_family(candidate,family,inlet)
        except (MachineDeadlockError, ValueError) as error:
            reports.append(dict(family=family,status='infeasible',error=str(error)))
            continue
        makespan = max((move['EndTime'] for move in moves),default=machine.current_time)
        reports.append(dict(family=family,status='passed',makespan=makespan,actions=action_count))
        accepted.append((makespan,family,moves,action_count,candidate))
    if not accepted:
        raise FamilySearchInfeasibleError(reports)
    _, family, moves, action_count, selected = min(accepted,key=lambda item:(item[0],FAMILIES.index(item[1])))
    return FamilySchedule(moves, action_count, family, reports, perf_counter() - started, selected)


def dedicated_search_scope(problem):
    """返回适用范围的实际资源映射；其它拓扑返回 None，不放宽其现有语义。"""
    if problem.dual_view or not problem.wafers:
        return None
    inlet, outlet, vacuum, atmosphere = set(), set(), set(), set()
    route_kinds = set()
    for wafer in problem.wafers:
        nodes = []
        for stage in wafer.stages:
            if stage.qtime>=0:
                return None
            if stage.stage_type=='loadlock':
                if stage.ll_type=='entry':
                    inlet.update(stage.stations)
                    vacuum.add(stage.out_robot)
                    atmosphere.add(stage.in_robot)
                elif stage.ll_type=='exit':
                    outlet.update(stage.stations)
                    vacuum.add(stage.in_robot)
                    atmosphere.add(stage.out_robot)
        # Dummy 的重复库存访问不属于产品重入；产品自身不能重复访问 PM。
        if wafer.is_dummy:
            continue
        nodes = [set(stage.stations) for stage in wafer.stages
                 if stage.stage_type=='process' and stage.in_robot in vacuum and stage.out_robot in vacuum]
        if any(first & second for i,first in enumerate(nodes) for second in nodes[i+1:]):
            return None
        if len(nodes)>1 and any(len(node)>1 for node in nodes):
            return None
        if any(problem.chambers[name].capacity!=1 for node in nodes for name in node):
            return None
        route_kinds.add('parallel' if len(nodes)==1 and len(nodes[0])>1 else 'serial' if len(nodes)>1 else 'single-node')
    if any(len(values)!=1 for values in (inlet,outlet,vacuum,atmosphere)):
        return None
    inlet, outlet, vacuum, atmosphere = (next(iter(values)) for values in (inlet,outlet,vacuum,atmosphere))
    if inlet==outlet or vacuum==atmosphere or vacuum not in problem.robots or atmosphere not in problem.robots:
        return None
    if problem.robots[vacuum].capacity!=2 or problem.robots[atmosphere].capacity!=1:
        return None
    # 其它真空机器人/桥属于级联，不能在本入口中漏掉其服务。
    actors = {robot for wafer in problem.wafers for stage in wafer.stages
              for robot in (stage.in_robot,stage.out_robot) if robot}
    if actors!={vacuum,atmosphere} or any(problem.chambers[lock].capacity<2 for lock in (inlet,outlet)):
        return None
    return dict(inlet=inlet,outlet=outlet,vacuum=vacuum,atmosphere=atmosphere,
                routeKind='serial' if 'serial' in route_kinds else 'parallel' if 'parallel' in route_kinds else 'single-node')


def choose_dedicated_schedule(problem, scope, original_scheduler, *, initial_state=None, current_time=0.0, initial_move_id=0):
    """比较两个隔离候选与可用原模板，返回 SolveResult 并同步所选领域副作用。

    原模板和候选使用相同初态、起点与 MoveID；由 Machine 执行动作约束，
    按完整工期选择结果，规划失败记录在候选诊断中。
    """
    from src.strategy.cache import _restore_domain
    from src.strategy.scheduler import ALGORITHM_SCHEMA_VERSION, CycleTemplateInfeasibleError

    started = perf_counter()
    baseline_problem = deepcopy(problem)
    baseline = None
    baseline_error = None
    try:
        baseline = original_scheduler(baseline_problem,initial_state=deepcopy(initial_state),
                                      current_time=current_time,initial_move_id=initial_move_id)
    except (ValueError,CycleTemplateInfeasibleError,MachineDeadlockError) as error:
        baseline_error = error
    # 并行 DummyWAC 的旧模板混合逐片卸补，不能作为两序列搜索之外的第三种服务词。
    # 它只保留工期对照；本范围的最终结果必须来自真实展开的两个候选之一。
    baseline_selectable = not (scope['routeKind'] == 'parallel' and problem.dummy_wac)

    candidate = None
    try:
        # 原模板已经恢复现场轮转并写入逐片目标，候选须继承这些领域承诺。
        machine = DedicatedServiceMachine(deepcopy(baseline_problem),deepcopy(initial_state),
            current_time=current_time,initial_move_id=initial_move_id)
        candidate = search_family_schedule(machine, inlet=scope["inlet"])
        candidates = candidate.candidates
    except FamilySearchInfeasibleError as error:
        candidates = error.candidates
    except (MachineDeadlockError,ValueError) as error:
        candidates = [dict(family=family,status='infeasible',error=str(error)) for family in FAMILIES]
    decision = 'selected'
    if candidate is None or baseline_selectable and baseline is not None and max((move['EndTime'] for move in candidate.moves),default=current_time)+TIME_TOLERANCE>=baseline.makespan:
        if not baseline_selectable:
            raise ValueError(f'并行 DummyWAC 的两种序列均不可行，旧逐片卸补模板不满足批次服务契约：{candidates}')
        if baseline is None:
            raise baseline_error
        result = baseline
        selected_problem = baseline_problem
        family = 'original-cycle'
        decision = 'all-candidates-rejected' if candidate is None else 'no-faster-candidate'
    else:
        selected_problem = candidate.machine.task
        family = candidate.family
        result = result_from_moves(selected_problem, candidate.moves, current_time, machine=candidate.machine)
        result.cycle_plan = None
        result.cycle_diagnostics = dict(algorithmSchemaVersion=ALGORITHM_SCHEMA_VERSION,strategy='cycle',
            architecture='cycle-dedicated-sequences',routeKind=scope['routeKind'],
            atmosphereRobot=scope['atmosphere'],vacuumRobot=scope['vacuum'],
            pressureDomainAliases={'I':scope['inlet'],'O':scope['outlet']},
            loadLockMode='dedicated-entry-exit',loadLockBatchSize=BATCH_SIZE,maximumWafersPerPressureDomain=BATCH_SIZE,
            planningRuntimeSeconds=0.0,
            rolloutRuntimeSeconds=candidate.seconds,actionCount=candidate.action_count,
            dedicatedSequenceScope=scope)
    _restore_domain(problem,selected_problem)
    result.cycle_diagnostics.update(dedicatedSequenceSearchEnabled=True,dedicatedSequenceDecision=decision,
        dedicatedSequenceOriginalSelectable=baseline_selectable,
        dedicatedSequenceSelectedFamily=family,dedicatedSequenceCandidateCount=2,dedicatedSequenceCandidates=candidates,
        dedicatedSequenceOriginalMakespan=float(baseline.makespan) if baseline is not None else None,
        dedicatedSequenceOriginalError=str(baseline_error) if baseline_error is not None else None,
        dedicatedSequenceComparisonSeconds=perf_counter()-started)
    return result
