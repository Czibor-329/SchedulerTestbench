"""将串行级联及固定 PM 重复环编为三条真实机器人队列。

产品 PM 与两桥均由串行符号推演保存驻片，后区不是固定延时的单槽 PM。
桥符号交换按真实机器人拆成分向 LoadLock 的 Pick/Place，门、切压、清洁及动作预算仍由
Machine 判定。桥固定 UBR 前向、DBR 返向，重入每圈保留独立桥访问与 StepID。
"""
from __future__ import annotations
from collections import defaultdict, deque
from dataclasses import replace
from src.planning.topology import CycleUnsupported
from src.planning.flow import OPERATION_PICK, OPERATION_PLACE, OPERATION_SWAP


def analyze_cascade_segment(problem, wafer, atmosphere, front, nodes, entry, exit):
    """识别一次或重复的 V1→UBR→V2→DBR→V1，核对可达性及真实双臂。"""
    start = entry if entry is not None else 0
    robots = {str(robot) for robot in wafer.transports[start:exit]}
    if robots <= {front}:
        return {}
    bridge_indices = [i for i in range(start + 1, exit)
                      if wafer.stages[i].stage_type == "loadlock"]
    if not bridge_indices:
        # 旧单集群的错误 Robot 仍由原检查报告，不按不存在的级联解释。
        return {}
    if len(robots) != 2 or atmosphere in robots:
        return CycleUnsupported("cascade-robot-shape", "级联首版只支持两台真空机器人。")
    downstream = next(iter(robots - {front}))
    robot = problem.robots.get(downstream)
    if robot is None or robot.capacity < 2 or not robot.can_swap or robot.disable_swap:
        return CycleUnsupported("cascade-vacuum-swap-capability", "后区机器人需要两个持片位和 Swap。")
    chambers = [chamber for node in nodes for chamber in node.chambers]
    repeated = len(chambers) != len(set(chambers))
    if repeated:
        unique = list(dict.fromkeys(chambers))
        repetitions, remainder = divmod(len(chambers), len(unique))
        if (remainder or repetitions < 2 or chambers != unique * repetitions
                or any(len(node.chambers) != 1 for node in nodes)):
            return CycleUnsupported('cascade-pm-reentry-not-supported', '级联重入仅开放固定 PM 重复串行环。')
        expected_bridges = repetitions * 2
    else:
        expected_bridges = 2
    if len(bridge_indices) != expected_bridges:
        return CycleUnsupported("cascade-bridge-shape", "每次级联加工环需要一次前向和一次返向桥交接。")
    owners = {}
    for position, index in enumerate(bridge_indices):
        bridge, before, after = (('UBR', front, downstream) if position % 2 == 0
                                 else ('DBR', downstream, front))
        stage = wafer.stages[index]
        if bridge not in (stage.stations):
            return CycleUnsupported("cascade-bridge-direction", f"路线没有授权分向桥 {bridge}。")
        if tuple(wafer.transports[index - 1:index + 1]) != (before, after):
            return CycleUnsupported("cascade-bridge-direction", "内部桥的机器人方向不符合串行级联。")
        chamber = problem.chambers.get(bridge)
        if chamber is None or str(chamber.type).lower() != "loadlock" or chamber.capacity < 1:
            return CycleUnsupported("cascade-invalid-bridge", f"{bridge} 必须保留真实 LoadLock。")
    for node in nodes:
        index = node.stage_index
        incoming = str(wafer.transports[index - 1])
        outgoing = str(wafer.transports[index])
        if incoming != outgoing or incoming not in robots:
            return CycleUnsupported("cascade-process-robot", "PM 取放必须属于同一个真空机器人。")
        for chamber in node.chambers:
            owners[chamber] = incoming
    # 对完整及残留产品真路线钉桥，不扩大任何候选。
    for item in problem.wafers:
        for index, stage in enumerate(item.stages):
            candidates = set(stage.stations)
            if stage.stage_type not in {"loadlock", "source"} or not candidates & {"UBR", "DBR"}:
                continue
            outgoing = str(item.transports[index]) if index < len(item.transports) else ""
            bridge = "UBR" if outgoing == downstream else "DBR"
            # 当前桥占用是物理事实，不改其位置；后续候选按批准方向收窄。
            if index == 0 and str(stage.chamber) in {"UBR", "DBR"}:
                bridge = str(stage.chamber)
            if bridge not in candidates:
                return CycleUnsupported("cascade-bridge-direction", f"物料 {item.mat_id} 未授权 {bridge}。")
            stage.chamber = bridge
            stage.cands = [bridge]
            chamber = problem.chambers[bridge]
            stage.proc = float((chamber.pump_time if stage.ll_type == "entry" else chamber.vent_time) or 0.0)
    return {"downstream_robot": downstream, "cascade_bridges": ("UBR", "DBR"),
            "cascade_chamber_robots": owners}


def validate_cascade_snapshot(problem, topology, initial_state):
    """核对桥驻片和后区持片已被裁为在制路线，拒绝伪装成 LP 新片的现场。"""
    if initial_state is None:
        return None
    from src.machine.state import MachineState
    # 本检查只读取现场；已是 MachineState 时无需复制 Route 与通知历史。
    state = initial_state if isinstance(initial_state, MachineState) else MachineState.from_sources(problem, initial_state)
    occupied = [name for name in topology.cascade_bridges
                if any(slot.material is not None for slot in state.stations[name].slots.values())]
    robot = state.robots.get(topology.downstream_robot)
    if robot is not None and any(material is not None for material in robot.hands.values()):
        occupied.append(topology.downstream_robot)
    # 只恢复编译器已经裁到真实驻片点的续排路线；完整 LP 路线不能伪装现场。
    wafers = {wafer.mat_id: wafer for wafer in problem.wafers}
    invalid = []
    for name in occupied:
        materials = (state.robots[name].hands.values() if name in state.robots else
                     (slot.material for slot in state.stations[name].slots.values()))
        for material in materials:
            if material is None:
                continue
            wafer = wafers.get(material.material_id)
            if wafer is None or not wafer.already_released:
                invalid.append(name)
    if invalid:
        return CycleUnsupported("cascade-recompute-bridge-state-not-supported",
            "桥驻片或后区持片缺少在制路线标识，不能当作 LP 新片：" + "、".join(invalid))
    return None


def select_cascade_resume_material(topology, occupancy, held, contents, cursors, paths):
    """找出可经合法换片链落入空槽的现场持片，返回物料 ID 或 None。

    两台 VAC 的手槽独立计数；当前目标有片不等于不能推进，例如前手
    持生片可先交换 PM，再将旧片放进空 UBR，随后后手才向 DBR 交接。
    仅探测符号占用，不修改现场；每次 PM Swap 仍需一个空手槽。
    """
    front, back = topology.vacuum_robot, topology.downstream_robot
    for candidate in held:
        hand_counts = {front: 0, back: 0}
        for material in held:
            hand_counts[occupancy.held_robot_by_material.get(material, front)] += 1
        material = candidate
        visited = set()
        while material not in visited:
            visited.add(material)
            cursor = cursors[material]
            if cursor >= len(paths[material]):
                break
            chamber = paths[material][cursor]
            previous = contents.get(chamber)
            if previous is None:
                return candidate
            if chamber in topology.cascade_bridges:
                producer, consumer = ((front, back) if chamber == topology.cascade_bridges[0]
                                      else (back, front))
                if hand_counts[consumer] >= 2:
                    break
                hand_counts[producer] -= 1
                hand_counts[consumer] += 1
            elif hand_counts[topology.cascade_chamber_robots[chamber]] >= 2:
                break
            material = previous
    return None


def expand_cascade_plan(problem, plan, initial_state=None):
    """把多槽串行符号计划展开成独立 V1/V2 队列，跨站交接绝不生成 Swap。"""
    topology = plan.topology
    if initial_state is not None:
        from src.machine.state import MachineState
        if not isinstance(initial_state, MachineState):
            initial_state = MachineState.from_sources(problem, initial_state)
    front, back = topology.vacuum_robot, topology.downstream_robot
    queues = {front: [], back: []}
    front_releases = {0: 0}
    held = {}
    if initial_state is not None:
        for robot, state in getattr(initial_state, "robots", {}).items():
            for material in state.hands.values():
                if material is not None:
                    held[material.material_id] = robot
    def add(step, robot, operation=None, station=None, incoming=None, outgoing=None):
        """追加一个真实原子步骤，保持各队列独立连续编号。"""
        queues[robot].append(replace(step, index=len(queues[robot]), robot=robot,
            operation=operation or step.operation, station=station or step.station,
            incoming=step.incoming if operation is None else incoming,
            outgoing=step.outgoing if operation is None else outgoing))
        if robot == front and str(station or step.station) in topology.pressure_domains:
            front_releases[step.index + 1] = len(queues[front])
    def cross(step, material, destination):
        """在合法方向插入桥放片/取片；两个动作由真实材料因果关系连接。"""
        source = held.get(material, front)
        if source == destination:
            return
        bridge = topology.cascade_bridges[0 if destination == back else 1]
        add(step, source, OPERATION_PLACE, bridge, incoming=material)
        add(step, destination, OPERATION_PICK, bridge, outgoing=material)
        held[material] = destination
    source_steps = plan.vacuum_steps
    if initial_state is not None:
        dummy_materials = {wafer.mat_id for wafer in problem.wafers if wafer.is_dummy}
        for bridge in topology.cascade_bridges:
            station = initial_state.stations.get(bridge)
            for slot in station.slots.values() if station is not None else ():
                if slot.material is None:
                    continue
                material = slot.material.material_id
                if (material not in dummy_materials and any(
                        step.station == bridge and step.outgoing == material for step in source_steps)):
                    continue
                consumer = back if bridge == topology.cascade_bridges[0] else front
                template = next(step for step in source_steps if step.incoming == material)
                add(template, consumer, OPERATION_PICK, bridge, outgoing=material)
                held[material] = consumer
    # 同一物理片可在同一 PM 跨 PJob 复用；按复合 Route 的访问次序消费归属，
    # 不能让最后一趟覆盖早期 DummyWAC，也不能把普通趟次误认作 WAC。
    dummy_owners = defaultdict(deque)
    for wafer in problem.wafers:
        for stage in wafer.stages:
            if stage.stage_type == "process" and stage.dummy_owner:
                dummy_owners[(wafer.mat_id, str(stage.chamber))].append(str(stage.dummy_owner))
    for index, step in enumerate(source_steps):
        if step.station in topology.cascade_bridges:
            # 符号 Swap 表示消费上一轮驻片后补入新片。两侧机器人分别
            # 执行 Pick/Place，真实槽位因果保证先取后放，绝不输出桥 Swap。
            producer, consumer = ((front, back) if step.station == topology.cascade_bridges[0]
                                  else (back, front))
            if step.outgoing is not None:
                add(step, consumer, OPERATION_PICK, outgoing=step.outgoing)
                held[step.outgoing] = consumer
            if step.incoming is not None:
                add(step, producer, OPERATION_PLACE, incoming=step.incoming)
                held.pop(step.incoming, None)
            continue
        owner = topology.cascade_chamber_robots.get(step.station, front)
        visits = dummy_owners.get((step.outgoing, step.station))
        dummy_owner = (visits.popleft() if visits and step.operation in
                       {OPERATION_PICK, OPERATION_SWAP} else None)
        if (step.operation == OPERATION_SWAP and dummy_owner
                and any(step.station in spec.visits and
                        (not spec.pjob_name or spec.pjob_name == dummy_owner)
                        for spec in problem.dummy_wac)):
            # 末片 DummyWAC 也必须先出腔。后区先把旧 Dummy 送到 DBR，
            # 再从 UBR 接新片，否则入口片等待空腔 WAC 与旧片队头互锁。
            # Pick 触发真实空腔清洁，Place 仍等待完整物理内核的清洁边界。
            delayed_pick = None
            if (owner == back and queues[back]
                    and queues[back][-1].operation == OPERATION_PICK
                    and queues[back][-1].outgoing == step.incoming):
                # 短批收尾可能从同区上一 PM 直接取产品。先腾出目标 Dummy
                # 并送到 DBR，再取上游产品，避免 Pick 的完整预览被 WAC
                # 前置义务阻塞；两个真实动作保持各自资源与物料因果。
                delayed_pick = queues[back].pop()
            add(step, owner, OPERATION_PICK, outgoing=step.outgoing)
            held[step.outgoing] = owner
            if owner == back:
                cross(step, step.outgoing, front)
            if delayed_pick is not None:
                add(delayed_pick, back)
            cross(step, step.incoming, owner)
            held.pop(step.incoming, None)
            add(step, owner, OPERATION_PLACE, incoming=step.incoming)
            continue
        if step.operation in {OPERATION_PLACE, OPERATION_SWAP}:
            cross(step, step.incoming, owner)
            held.pop(step.incoming, None)
        add(step, owner)
        if step.operation in {OPERATION_PICK, OPERATION_SWAP}:
            held[step.outgoing] = owner
            if owner == back:
                following = next((future for future in source_steps[index + 1:]
                                  if future.incoming == step.outgoing), None)
                if (following is not None and following.station not in topology.cascade_bridges
                        and topology.cascade_chamber_robots.get(following.station, front) == front):
                    # Dummy 要及时归库以复用库存，不作为产品稳态的桥驻片。
                    cross(step, step.outgoing, front)
    return replace(plan, vacuum_steps=tuple(queues[front]),
                   additional_robot_steps={back: tuple(queues[back])},
                   atmosphere_vacuum_releases={index: front_releases[release]
                       for index, release in plan.atmosphere_vacuum_releases.items()})
