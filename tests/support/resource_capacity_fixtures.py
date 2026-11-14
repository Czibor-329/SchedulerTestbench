"""资源上界的最小标准输入 builder，固定采用物理单片与双向锁语义。

默认设备：双臂 VTR、单臂 ATR、两把双槽锁、候选 PM；门与转位不参与资源放松。
所有返回值独立，不读取工作区数据，也不生成特定 Cycle 排程。
"""

from copy import deepcopy


def resource_capacity_recording(
    process_seconds: tuple[float, ...] = (40,), *, lock_capacity: int = 2,
    pressure_seconds: float = 0, handling_seconds: float = 2,
    material_count: int = 160, can_multi_transfer: bool = False,
) -> dict:
    """构造冻结 init/update；并行 PM 各自使用指定加工时间，允许单独手算资源界。"""
    stations = {"LP1": {"Type": "LoadPort", "Capacity": 25, "Slots": list(range(1, 26))}}
    for name in ("LA", "LB"):
        stations[name] = {
            "Type": "LoadLock", "Capacity": lock_capacity, "Slots": list(range(1, lock_capacity + 1)),
            "PrePrepareTime": [
                {"LastItem": "ATR", "CurrentItem": "VTR", "PrePrepareType": "PumpTime", "Time": pressure_seconds},
                {"LastItem": "VTR", "CurrentItem": "ATR", "PrePrepareType": "VentTime", "Time": pressure_seconds},
            ],
        }
    process_names = [f"PM{index + 1}" for index in range(len(process_seconds))]
    stations.update({name: {"Type": "ProcessChamber", "Capacity": 1, "Slots": [1]} for name in process_names})
    robots = {name: {
        "Capacity": capacity, "CanMultiTrans": can_multi_transfer,
        "PickTime": {station: handling_seconds for station in stations},
        "PlaceTime": {station: handling_seconds for station in stations},
        "ArmInfo": {f"Arm{index}": {"IsEnable": True, "SlotIDs": [index], "AccessibleStations": list(stations)}
                    for index in range(1, capacity + 1)},
    } for name, capacity in (("ATR", 1), ("VTR", 2))}
    stages = [("LP1",), ("ATR",), ("LA", "LB"), ("VTR",), tuple(process_names),
              ("VTR",), ("LA", "LB"), ("ATR",), ("LP1",)]
    route = {"Name": "产品路线", "RouteSteps": [{
        "StepID": index, "PostStepID": [index + 1] if index + 1 < len(stages) else [],
        "NeedProcess": index == 4,
        "Visits": [{"StationName": name, "SlotID": [1], "ProcessRecipe": "加工" if index == 4 else "",
                    "MoveTimeOffset": {}} for name in names],
    } for index, names in enumerate(stages)]}
    return {"plan": {"device": {"Stations": stations, "Robots": robots}}, "updates": [{
        "Materials": [{"ID": index, "PJobName": "T.P1", "SrcPortName": "LP1", "Route": deepcopy(route)}
                      for index in range(material_count)],
        "ProcessRecipes": [{"Name": "加工", "ModuleName": name, "Time": duration, "Weight": {"ProcessCount": 1}}
                           for name, duration in zip(process_names, process_seconds)],
    }]}


def resource_capacity_moves(count: int = 160, interval: float = 50) -> list[dict]:
    """仅构造用于官方产能采样的回盒事件；事件次序不参与资源上界推导。"""
    return [{"MoveType": 1, "ModuleName": "ATR", "DestStationList": ["LP1"],
             "MatIDList": [index], "StartTime": (index + 1) * interval - 1,
             "EndTime": (index + 1) * interval} for index in range(count)]


def dedicated_lock_recording(*, grouped_vacuum: bool = True, alignment_seconds: float = 0) -> dict:
    """构造 LA 进/LB 出、单槽 ATR 和双槽 VTR 的手算夹具，独立声明四次批门动作。

grouped_vacuum 为真时显式构造单个双槽 Arm；双臂单槽仍必须逐片取放。
入口两片组合取片周期为 68.49 秒：切压 44.98、门 3.48、放片 6.58、
LP 往返 7.09、组合取片 6.36；不含加工与清洁，也不读取真实设备主数据。
    """
    recording = resource_capacity_recording((0, 0, 0), can_multi_transfer=grouped_vacuum)
    device = recording["plan"]["device"]
    if grouped_vacuum:
        device["Robots"]["VTR"]["ArmInfo"] = {
            "DualSlotArm": {"IsEnable": True, "SlotIDs": [1, 2],
                            "AccessibleStations": list(device["Stations"])}}
    for material in recording["updates"][0]["Materials"]:
        steps = material["Route"]["RouteSteps"]
        steps[2]["Visits"] = [steps[2]["Visits"][0]]
        steps[6]["Visits"] = [steps[6]["Visits"][1]]
    for name, pump, vent, atmosphere, vacuum, open_atmosphere, close_atmosphere, open_vacuum, close_vacuum in (
        ("LA", 23.09, 21.89, 3.29, 6.36, .67, 1, .91, .9),
        ("LB", 20.79, 17.62, 3.49, 4.39, .47, 1.03, .78, 1),
    ):
        station = device["Stations"][name]
        station["PrePrepareTime"][0]["Time"], station["PrePrepareTime"][1]["Time"] = pump, vent
        inlet = name == "LA"
        device["Robots"]["ATR"]["PlaceTime" if inlet else "PickTime"][name] = atmosphere
        device["Robots"]["VTR"]["PickTime" if inlet else "PlaceTime"][name] = vacuum
        for field, robot, seconds in (
            ("PlacePrepareTime" if inlet else "PickPrepareTime", "ATR", open_atmosphere),
            ("PlaceCompleteTime" if inlet else "PickCompleteTime", "ATR", close_atmosphere),
            ("PickPrepareTime" if inlet else "PlacePrepareTime", "VTR", open_vacuum),
            ("PickCompleteTime" if inlet else "PlaceCompleteTime", "VTR", close_vacuum),
        ):
            station.setdefault(field, {})[robot] = seconds
    atmosphere = device["Robots"]["ATR"]
    atmosphere["PickTime"]["LP1"], atmosphere["PlaceTime"]["LP1"] = 4.78, 4.16
    transfer_times = {("LA", "LP1", 0): 1.31, ("LP1", "LA", 1): 1,
                      ("LB", "LP1", 1): 1, ("LP1", "LB", 0): 1.18}
    # 未选路线赋予明确慢时间，防止夹具暗含更短的间接朝向。
    default_other_transfer_seconds = 100
    atmosphere["PrepTransTime"] = [
        {"SrcStation": source, "DestStation": target, "TransType": kind,
         "Time": transfer_times.get((source, target, kind),
                                    0 if source == target else default_other_transfer_seconds)}
        for source in ("LP1", "LA", "LB") for target in ("LP1", "LA", "LB") for kind in (0, 1)
    ]
    device["Robots"]["VTR"]["PrepTransTime"] = [
        {"SrcStation": name, "DestStation": name, "TransType": 1, "Time": alignment_seconds}
        for name in ("LA", "LB")
    ]
    return recording


def dummy_capacity_recording(*, dummy_counts: tuple[int, ...] = (2, 2, 2),
                             product_count: int = 10, inventory_count: int = 1,
                             empty_wac: bool = False, dummy_pick_seconds: float = 4.78,
                             dummy_place_seconds: float = 4.16) -> dict:
    """构造每 PJob 固定 Dummy 趟数；默认十片产品、六趟归库且只有一片可复用库存。

默认 DummyPort 取放及转位与 LP1 一致，适合独立验证 10/16 的有效产出比例；
可分别改变出库取片和回库放片时间，验证入口/出口的往返成本不被统一折扣掩盖。
    """
    recording = dedicated_lock_recording()
    update = recording["updates"][0]
    update["Materials"] = update["Materials"][:product_count]
    device = recording["plan"]["device"]
    device["Stations"]["DummyPort"] = {"Type": "DummyPort", "Capacity": max(1, inventory_count),
                                         "Slots": list(range(1, max(1, inventory_count) + 1))}
    for robot in device["Robots"].values():
        for field in ("PickTime", "PlaceTime"):
            robot[field]["DummyPort"] = robot[field]["LP1"]
    atmosphere = device["Robots"]["ATR"]
    atmosphere["PickTime"]["DummyPort"], atmosphere["PlaceTime"]["DummyPort"] = dummy_pick_seconds, dummy_place_seconds
    original_edges = list(atmosphere["PrepTransTime"])
    atmosphere["PrepTransTime"].extend([
        {**edge, "SrcStation": "DummyPort" if edge["SrcStation"] == "LP1" else edge["SrcStation"],
         "DestStation": "DummyPort" if edge["DestStation"] == "LP1" else edge["DestStation"]}
        for edge in original_edges if "LP1" in (edge["SrcStation"], edge["DestStation"])
    ])
    for kind in (0, 1):
        for source, target in (("LP1", "DummyPort"), ("DummyPort", "LP1")):
            atmosphere["PrepTransTime"].append({"SrcStation": source, "DestStation": target,
                                               "TransType": kind, "Time": 100})
    route = deepcopy(update["Materials"][0]["Route"])
    route["PrePJob"] = {f"PM{index + 1}": [{
        "CheckConditions": {"pre-dummy": [{"TaskName": "PreWacClean" if empty_wac else "PreDummyClean",
            "CleanRecipe": "/Dummy", "MaterialCount": count,
            "EmptyCleanRecipeAfterMaterial": "/WAC" if empty_wac else ""}]},
        "ExecuteOrder": [{"Alias": "pre-dummy", "StateVariableName": "IdleTime", "ThresholdValueList": [0, 99999]}],
    }] for index, count in enumerate(dummy_counts) if count}
    update["ProcessJobs"] = [{"JobName": "T.P1", "OriginRoute": route,
                               "MatList": [material["ID"] for material in update["Materials"]]}]
    update["ProcessRecipes"].extend({"ModuleName": f"PM{index + 1}", "Name": recipe, "Time": 0}
                                    for index in range(len(dummy_counts)) for recipe in ("/Dummy", "/WAC"))
    update["Materials"].extend({"ID": 1000 + index, "SrcPortName": "DummyPort", "AccessiblePM": [],
                                "Route": {"RouteSteps": []}} for index in range(inventory_count))
    return recording
