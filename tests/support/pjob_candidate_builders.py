"""候选展开的最小领域设备：双臂 VAC、单臂 ATM、两锁、五种路线及产品 WAC。"""

from src.model import Chamber, Problem, Robot, Stage, Wafer


def candidate_problem(wafer_count=3, *, policy="dedicated-entry-exit", route_kind="parallel", wac_threshold=0):
    """返回隔离小任务，逐片回原槽；WAC 每腔每 PJob 独立计数，清洁耗时七秒。

    policy 选择分向两片或共享单片；route_kind 选择五类路线之一。加工工序
    耗时为五秒起、逐级增加，时长不依赖随机数或外部公司数据。
    """
    patterns = {"single-node": (("PM1",),), "parallel": (("PM1", "PM2", "PM3"),),
                "serial": (("PM1",), ("PM2",)), "mixed": (("PM1",), ("PM2", "PM3")),
                "reentrant": (("PM1",), ("PM2",), ("PM1",), ("PM2",))}
    pattern = patterns[route_kind]
    names = ["LP", "LA", "LB", *sorted({name for stage in pattern for name in stage})]
    chambers = {}
    for name in names:
        kind = "LoadPort" if name == "LP" else "LoadLock" if name in ("LA", "LB") else "ProcessChamber"
        capacity = wafer_count if name == "LP" else 2 if kind == "LoadLock" else 1
        chambers[name] = Chamber(name, kind, capacity,
            pump_time=3 if kind == "LoadLock" else None, vent_time=4 if kind == "LoadLock" else None,
            pick_prepare_time={"ATR": 1, "VTR": 1}, pick_complete_time={"ATR": 1, "VTR": 1},
            place_prepare_time={"ATR": 1, "VTR": 1}, place_complete_time={"ATR": 1, "VTR": 1},
            environment_by_robot={"ATR": "ATM", "VTR": "VAC"} if kind == "LoadLock" else {})
    scopes = {"ATR": ["LP", "LA", "LB"], "VTR": names[1:]}
    robots = {name: Robot(name, scope, 1 if name == "ATR" else 2, name == "VTR",
                         {site: 1.0 for site in scope}, {site: 1.0 for site in scope}, [])
              for name, scope in scopes.items()}
    wafers = []
    shared = policy == "shared-bidirectional"
    for number in range(wafer_count):
        stages = [Stage(0, "LP", "source", 0, "", "ATR", -1, slot=number),
                  Stage(1, "LA", "loadlock", 3, "ATR", "VTR", -1, "entry",
                        cands=["LA", "LB"] if shared else ["LA"],
                        slot_options_by_chamber={"LA": (1, 2), "LB": (1, 2)})]
        for index, choices in enumerate(pattern):
            stages.append(Stage(len(stages), choices[number % len(choices)], "process", 5 + index,
                                "VTR", "VTR", -1, cands=list(choices),
                                clean_trigger=wac_threshold, clean_time=7 if wac_threshold else 0,
                                clean_task="WacClean" if wac_threshold else ""))
        stages.extend([Stage(len(stages), "LB", "loadlock", 4, "VTR", "ATR", -1, "exit",
                             cands=["LA", "LB"] if shared else ["LB"],
                             slot_options_by_chamber={"LA": (1, 2), "LB": (1, 2)}),
                       Stage(len(stages) + 1, "LP", "sink", 0, "ATR", "", -1, slot=number)])
        wafers.append(Wafer(number, number, route_kind, number, stages,
                            [stage.out_robot for stage in stages[:-1]], pjob_name="P1", cjob_id="C1"))
    return Problem(chambers, robots, wafers)
