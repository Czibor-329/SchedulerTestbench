"""串行级联合成夹具：独立双臂 VAC、真实分向桥与可配置前/后区 PM。"""
from src.model import Stage
from tests.support import cycle_builders as base


def cascade_problem(wafer_count=6, *, front_before=("PM1",), downstream=("PM3",),
                    front_after=(), **options):
    """构造有限批次级联，0.11/0.4 秒桥切压，保留独立启用槽位与门动作。"""
    chain = (*front_before, *downstream, *front_after)
    problem = base.cycle_problem(wafer_count=wafer_count,
        process_candidates=[(name,) for name in chain], **options)
    front, back = "VTR_1", "VTR2"
    del problem.robots[base.VACUUM_ROBOT]
    problem.robots[front] = base._dual_hand_robot(front,
        [base.LOAD_LOCK_A, base.LOAD_LOCK_B, "UBR", "DBR", *front_before, *front_after])
    problem.robots[back] = base._dual_hand_robot(back, ["UBR", "DBR", *downstream])
    for bridge, duration in (("UBR", 0.11), ("DBR", 0.4)):
        chamber = base._chamber(bridge, "LoadLock", capacity=2, robots=(front, back))
        chamber.pump_time, chamber.vent_time = duration, 0.0
        chamber.environment_by_robot = {front.upper(): "ATM", back.upper(): "VAC"}
        problem.chambers[bridge] = chamber
    for chamber in (*front_before, *front_after):
        for field in ("pick_prepare_time", "place_prepare_time", "pick_complete_time", "place_complete_time"):
            setattr(problem.chambers[chamber], field, {front: base.DOOR_SECONDS})
    for chamber in (base.LOAD_LOCK_A, base.LOAD_LOCK_B):
        for field in ("pick_prepare_time", "place_prepare_time", "pick_complete_time", "place_complete_time"):
            values = getattr(problem.chambers[chamber], field)
            values[front] = values.pop(base.VACUUM_ROBOT)
    for chamber in downstream:
        for field in ("pick_prepare_time", "place_prepare_time", "pick_complete_time", "place_complete_time"):
            setattr(problem.chambers[chamber], field, {back: base.DOOR_SECONDS})
    for wafer in problem.wafers:
        process = [stage for stage in wafer.stages if stage.stage_type == "process"]
        entry, exit = wafer.stages[1], wafer.stages[-2]
        stages = [wafer.stages[0], entry, *process[:len(front_before)]]
        stages.append(Stage(0, "UBR", "loadlock", 0.11, front, back, -1,
                            ll_type="entry", slot=0, cands=["UBR", "DBR"]))
        stages.extend(process[len(front_before):len(front_before)+len(downstream)])
        stages.append(Stage(0, "DBR", "loadlock", 0.0, back, front, -1,
                            ll_type="exit", slot=1, cands=["UBR", "DBR"]))
        stages.extend(process[len(front_before)+len(downstream):])
        stages.extend((exit, wafer.stages[-1]))
        transports = []
        for i, stage in enumerate(stages[:-1]):
            robot = base.ATMOSPHERE_ROBOT if i == 0 or stage is exit else (
                back if stage.chamber == "UBR" or stage.chamber in downstream else front)
            transports.append(robot)
        for i, stage in enumerate(stages):
            stage.j = stage.step_id = i
            stage.in_robot = transports[i-1] if i else ""
            stage.out_robot = transports[i] if i < len(transports) else ""
        wafer.stages, wafer.transports = stages, transports
    return problem


def parallel_cascade_problem(wafer_count=9, *, serial_front=False, **options):
    """构造前区两腔并行或串行、后区三腔并行，保留各 PM 清洁与可达性。"""
    problem = cascade_problem(wafer_count, front_before=("PM1", "PM2"),
                              downstream=("PM3", "PM4", "PM5"), **options)
    groups = (("PM1",), ("PM2",)) if serial_front else (("PM1", "PM2"),)
    groups += (("PM3", "PM4", "PM5"),)
    by_chamber = {chamber: group for group in groups for chamber in group}
    for wafer in problem.wafers:
        stages = []
        for stage in wafer.stages:
            if stage.stage_type == "process":
                group = by_chamber[stage.chamber]
                if stage.chamber != group[0]:
                    continue
                stage.cands = list(group)
                stage.process_time_by_chamber = {name: stage.proc for name in group}
            stages.append(stage)
        for index, stage in enumerate(stages):
            stage.j = stage.step_id = index
        wafer.stages = stages
        wafer.transports = [stage.out_robot for stage in stages[:-1]]
    return problem


def repeated_cascade_problem(wafer_count=7, **options):
    """五个物理 PM 重复两圈，保留四个独立桥工步及原始 StepID。"""
    from copy import deepcopy

    problem = cascade_problem(wafer_count, front_before=('PM1','PM2'),
                              downstream=('PM3','PM4','PM5'), **options)
    for wafer in problem.wafers:
        middle = wafer.stages[2:-2]
        wafer.stages = [*wafer.stages[:2], *middle, *deepcopy(middle), *wafer.stages[-2:]]
        wafer.transports = [stage.out_robot for stage in wafer.stages[:-1]]
        for index, stage in enumerate(wafer.stages):
            stage.j, stage.step_id = index, 2*index
            stage.in_robot = wafer.transports[index-1] if index else ''
            stage.out_robot = wafer.transports[index] if index < len(wafer.transports) else ''
        wafer.transport_step_ids = [2*index+1 for index in range(len(wafer.transports))]
    return problem


def cascade_dummy_problem(wafer_count=6, *, visits_per_chamber=2, dummy_wac=False,
                          downstream=("PM3",), front_before=("PM1",)):
    """追加真实原槽 Dummy 库存，A 为前区短路线，B 每趟过 UBR/DBR。"""
    from copy import deepcopy
    from src.model import CleanSpec

    problem = cascade_problem(wafer_count, downstream=downstream, front_before=front_before)
    template = problem.wafers[0]
    atmosphere = base.ATMOSPHERE_ROBOT
    problem.chambers["DummyPort"] = base._chamber("DummyPort", "LoadPort", capacity=10,
                                                 robots=(atmosphere,))
    robot = problem.robots[atmosphere]
    robot.scope.append("DummyPort")
    robot.pick_time["DummyPort"] = robot.place_time["DummyPort"] = 1.0
    targets = [stage.chamber for stage in template.stages if stage.stage_type == "process"]
    material_offset = 0
    for target in targets:
        for _ in range(visits_per_chamber):
            wafer = deepcopy(template)
            wafer.mat_id = wafer.wid = 100000 + material_offset
            wafer.pjob_name = f"dummy-{target}-{material_offset}"
            stages = [deepcopy(stage) for stage in template.stages
                      if stage.stage_type != "process" or stage.chamber == target]
            if target not in downstream:
                stages = [stage for stage in stages if stage.chamber not in {"UBR", "DBR"}]
            for index, stage in enumerate(stages):
                stage.j = stage.step_id = index
                if index in (0, len(stages) - 1):
                    stage.chamber = "DummyPort"
                    stage.cands = ["DummyPort"]
                    stage.slot = material_offset
                if stage.stage_type == "process":
                    stage.proc = 6.0
                    stage.process_time_by_chamber = {target: 6.0}
                    stage.dummy_owner = template.pjob_name
            transports = [atmosphere if index == 0 or index == len(stages)-2 else
                          "VTR2" if stage.chamber == "UBR" or stage.chamber in downstream else "VTR_1"
                          for index, stage in enumerate(stages[:-1])]
            for index, stage in enumerate(stages):
                stage.in_robot = transports[index-1] if index else ""
                stage.out_robot = transports[index] if index < len(transports) else ""
            wafer.stages, wafer.transports = stages, transports
            problem.dummy_owner[wafer.pjob_name] = template.pjob_name
            problem.wafers.append(wafer)
            material_offset += 1
    if dummy_wac:
        problem.dummy_wac.append(CleanSpec(targets, 8.0, "DummyWacRecipe", "WacClean", template.pjob_name))
    return problem


def reused_parallel_dummy_problem(wafer_count=8, *, dummy_wac=False, dedicated=False, return_buffers=False):
    """五 PM 各两次访问仅用八片库存；低 ID 复用于第二轮后区，不复制物料。"""
    from copy import deepcopy

    problem = cascade_dummy_problem(wafer_count, front_before=("PM1", "PM2"),
                                    downstream=("PM3", "PM4", "PM5"), dummy_wac=dummy_wac)
    products = parallel_cascade_problem(wafer_count).wafers
    source_trips = problem.wafers[wafer_count:]
    inventory = {}
    targets = ["PM1", "PM2", "PM3", "PM4", "PM5"]
    for order, (visit, target) in enumerate((visit, target) for visit in range(2) for target in targets):
        trip = deepcopy(source_trips[targets.index(target) * 2 + visit])
        material = 100000 + order % 8
        for stage in trip.stages:
            if stage.chamber == "DummyPort":
                stage.slot = order % 8
            if stage.stage_type == "process":
                stage.dummy_visit_order = order + 1
        if material not in inventory:
            trip.mat_id = trip.wid = material
            trip.pjob_name = f"dummy-inventory-{material}"
            inventory[material] = trip
        else:
            existing = inventory[material]
            existing.stages[-1].stage_type = "buffer"
            existing.stages[-1].out_robot = trip.stages[0].out_robot
            existing.stages.extend(trip.stages[1:])
            existing.transports.extend(trip.transports)
    for wafer in inventory.values():
        for index, stage in enumerate(wafer.stages):
            stage.j = stage.step_id = index
    problem.wafers = [*products, *inventory.values()]
    if dedicated:
        for wafer in problem.wafers:
            for stage in wafer.stages:
                if stage.stage_type == "loadlock" and stage.chamber in {"LA", "LB"}:
                    stage.chamber = "LA" if stage.ll_type == "entry" else "LB"
                    stage.cands = [stage.chamber]
    if return_buffers:
        # 中间 Buffer 容量为一，必须动态选站；每趟仍需真实回 DummyPort。
        atmosphere = problem.robots[base.ATMOSPHERE_ROBOT]
        buffers = ("Cooler1", "Cooler2")
        for name in buffers:
            problem.chambers[name] = base._chamber(name, "Buffer", robots=(base.ATMOSPHERE_ROBOT,))
            atmosphere.scope.append(name)
            atmosphere.pick_time[name] = atmosphere.place_time[name] = 1.0
        for wafer in problem.wafers:
            stages = []
            for index, stage in enumerate(wafer.stages):
                if index and (stage.chamber == "DummyPort" or stage.stage_type == "sink"):
                    stages.append(Stage(0, buffers[0], "buffer", 0.0,
                                        base.ATMOSPHERE_ROBOT, base.ATMOSPHERE_ROBOT, -1,
                                        cands=list(buffers), slot_options_by_chamber={name: (1,) for name in buffers}))
                stages.append(stage)
            for index, stage in enumerate(stages):
                stage.j = index
                stage.step_id = 2 * index
            wafer.stages = stages
            wafer.transports = [stage.out_robot for stage in stages[:-1]]
            wafer.transport_step_ids = [2 * index + 1 for index in range(len(wafer.transports))]
    return problem
