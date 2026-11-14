"""策略无关资源上界与达成率：覆盖必要负荷、自由分配、观测口径和证书。

采用合成标准输入手算期望值，不运行 Cycle，也不读取真实测试主数据。
"""

from copy import deepcopy
from fractions import Fraction
import pytest

from app.backend.analysis import analyze_schedule_performance
from app.backend.group_analysis import analyze_test_group_performance
from app.backend.theory_capacity.resource_capacity import analyze_resource_capacity, calculate_resource_capacity_bound
from app.backend.theory_capacity.resource_linear_program import maximize_resource_flow
from tests.support.resource_capacity_fixtures import (
    resource_capacity_recording, resource_capacity_moves, dedicated_lock_recording, dummy_capacity_recording,
)


@pytest.mark.parametrize("process,pressure,handling,expected", [
    pytest.param((40,), 0, 2, Fraction(3600, 44), id="single-chamber-necessary-service"),
    pytest.param((40, 40, 40), 0, 2, Fraction(10800, 44), id="parallel-chambers"),
    pytest.param((40, 80), 0, 2, Fraction(3600, 44) + Fraction(3600, 84), id="free-unequal-chamber-allocation"),
    pytest.param((0, 0, 0), 0, 2, Fraction(3600, 8), id="robot-service-ignores-transfer-order"),
    pytest.param((0, 0, 0), 100, 0, Fraction(72), id="two-locks-ideal-full-pressure-loading"),
])
def test_resource_bound_has_exact_hand_calculated_certificate(process, pressure, handling, expected):
    """自由分配加工腔与锁，得到独立于任何算法动作顺序的手算上界。"""
    recording = resource_capacity_recording(process, pressure_seconds=pressure, handling_seconds=handling)
    original = deepcopy(recording)
    bound = calculate_resource_capacity_bound(recording)
    assert Fraction(bound["exactUpperBoundWph"]) == expected
    assert bound["upperBoundWph"] >= float(expected)
    assert bound["certificate"]["verified"] is True
    assert recording == original


def test_pressure_assignment_is_free_and_uses_capacity_instead_of_actual_batch():
    """慢锁可以少用；实际单片/双片切压序列和策略名都不改变分母。"""
    recording = resource_capacity_recording((0,), handling_seconds=0, pressure_seconds=100)
    recording["plan"]["device"]["Stations"]["LB"]["PrePrepareTime"][0]["Time"] = 300
    expected = Fraction(3600 * 2, 200) + Fraction(3600 * 2, 400)
    for strategy in ("heuristic", "cycle", "other_alg"):
        recording["plan"].update(strategy=strategy, options={"loadlockBatchSize": 1})
        bound = calculate_resource_capacity_bound(recording)
        assert Fraction(bound["exactUpperBoundWph"]) == expected
    recording["plan"]["device"]["Stations"]["LA"]["Capacity"] = 4
    recording["plan"]["device"]["Stations"]["LA"]["Slots"] = [1, 2, 3, 4]
    assert Fraction(calculate_resource_capacity_bound(recording)["exactUpperBoundWph"]) > expected


@pytest.mark.parametrize("multi_transfer,expected", [
    pytest.param(False, Fraction(360000, 3314), id="individual-lock-service"),
    pytest.param(True, Fraction(360000, 3314), id="multi-flag-keeps-dual-arm-individual-service"),
])
def test_dedicated_locks_share_pressure_and_handling_time_budget(multi_transfer, expected):
    """固定进出路线须含取放及两次放片间的 LP 取片，批取放只摊销一次。"""
    recording = resource_capacity_recording((0, 0, 0), can_multi_transfer=multi_transfer)
    device = recording["plan"]["device"]
    for name, pump, vent, place, pick in (
        ("LA", 23.09, 21.89, 6.91, 2.74),
        ("LB", 20.79, 17.62, 3.94, 3.94),
    ):
        pressure = device["Stations"][name]["PrePrepareTime"]
        pressure[0]["Time"], pressure[1]["Time"] = pump, vent
        device["Robots"]["ATR"]["PlaceTime"][name] = place
        device["Robots"]["ATR"]["PickTime"][name] = pick
        device["Robots"]["VTR"]["PickTime"][name] = pick
        device["Robots"]["VTR"]["PlaceTime"][name] = place
    for material in recording["updates"][0]["Materials"]:
        steps = material["Route"]["RouteSteps"]
        steps[2]["Visits"] = [steps[2]["Visits"][0]]
        steps[6]["Visits"] = [steps[6]["Visits"][1]]
    for actual_batch in (1, 2):
        recording["plan"]["options"] = {"loadlockBatchSize": actual_batch}
        bound = calculate_resource_capacity_bound(recording)
        assert Fraction(bound["exactUpperBoundWph"]) == expected
        assert any("LoadLock LA" in label for label in bound["limitingResources"])
        assert bound["certificate"]["verified"] is True


@pytest.mark.parametrize("grouped,alignment,expected", [
    pytest.param(True, 0, Fraction(720000, 6849), id="four-doors-and-refill"),
    pytest.param(False, 1.5, Fraction(720000, 7635), id="individual-picks-must-align"),
    pytest.param(True, 1.5, Fraction(720000, 6849), id="grouped-pick-has-no-intermediate-alignment"),
])
def test_dedicated_batch_counts_doors_once_and_necessary_robot_trips(grouped, alignment, expected):
    """四次批门动作、ATR 完整往返和 VTR 独立取片的对准不遗漏也不重复。"""
    recording = dedicated_lock_recording(grouped_vacuum=grouped, alignment_seconds=alignment)
    original = deepcopy(recording)
    bound = calculate_resource_capacity_bound(recording)
    assert Fraction(bound["exactUpperBoundWph"]) == expected
    inlet = next(item for item in bound["dedicatedLoadLocks"] if item["station"] == "LA")
    pair = next(item for item in inlet["batches"] if item["batchSize"] == 2)
    assert Fraction(pair["doorSeconds"]) == Fraction(348, 100)
    assert pair["doorActionCount"] == 4
    assert Fraction(pair["atmosphereRoundTripSeconds"]) == Fraction(709, 100)
    assert Fraction(pair["individualVacuumAlignmentSeconds"]) == Fraction(str(alignment))
    assert bound["certificate"]["verified"] is True
    assert recording == original


def test_dedicated_bound_allows_single_batches_and_shorter_indirect_refill_path():
    """上界比较两种批量；往返按最短合法路径计时，不能强制双片或直接边。"""
    recording = dedicated_lock_recording()
    robot = recording["plan"]["device"]["Robots"]["ATR"]
    for edge in robot["PrepTransTime"]:
        if (edge["SrcStation"], edge["DestStation"], edge["TransType"]) == ("LA", "LP1", 0):
            edge["Time"] = 100
    inlet = calculate_resource_capacity_bound(recording)["dedicatedLoadLocks"][0]
    assert inlet["bestBatchSize"] == 1
    assert Fraction(inlet["minimumSecondsPerWafer"]) == Fraction(5811, 100)
    robot["PrepTransTime"].extend([
        {"SrcStation": "LA", "DestStation": "turn", "TransType": 0, "Time": .2},
        {"SrcStation": "turn", "DestStation": "LP1", "TransType": 0, "Time": .3},
    ])
    # 补全其余边，避免缺少计时按零放松掩盖所要检查的间接路径。
    for source, target in (("turn", "LA"), ("turn", "LB"), ("LB", "turn"), ("LP1", "turn")):
        robot["PrepTransTime"].append({"SrcStation": source, "DestStation": target,
                                      "TransType": 0, "Time": 100})
    bound = calculate_resource_capacity_bound(recording)
    assert Fraction(bound["exactUpperBoundWph"]) == Fraction(720000, 6768)


def test_bidirectional_lock_does_not_inherit_dedicated_refill_assumption():
    """共享进出锁可交换生熟片，不能套用单向锁的补片往返下界。"""
    recording = dedicated_lock_recording()
    for material in recording["updates"][0]["Materials"]:
        material["Route"]["RouteSteps"][6]["Visits"][0]["StationName"] = "LA"
    assert calculate_resource_capacity_bound(recording)["dedicatedLoadLocks"] == []


def test_dedicated_outlet_can_limit_and_multiple_ports_use_optimistic_refill():
    """出口的卸片往返同样约束产能；多 LP 取最快必要往返，避免强套 LP1。"""
    recording = dedicated_lock_recording()
    device = recording["plan"]["device"]
    device["Stations"]["LB"]["PrePrepareTime"][0]["Time"] = 100
    bound = calculate_resource_capacity_bound(recording)
    # 两片出口批：117.62 切压 + 3.28 门 + 6.98 取片 + 6.34 卸片往返 + 4.39 放片。
    assert Fraction(bound["exactUpperBoundWph"]) == Fraction(720000, 13861)
    assert any("LoadLock LB" in label for label in bound["limitingResources"])
    recording = dedicated_lock_recording()
    device = recording["plan"]["device"]
    device["Stations"]["LP2"] = deepcopy(device["Stations"]["LP1"])
    atmosphere = device["Robots"]["ATR"]
    atmosphere["PickTime"]["LP2"], atmosphere["PlaceTime"]["LP2"] = 1, 1
    for kind in (0, 1):
        atmosphere["PrepTransTime"].extend([
            {"SrcStation": "LP2", "DestStation": target, "TransType": kind, "Time": 100}
            for target in ("LA", "LB", "LP1")
        ] + [
            {"SrcStation": source, "DestStation": "LP2", "TransType": kind, "Time": 100}
            for source in ("LA", "LB", "LP1")
        ])
    for edge in atmosphere["PrepTransTime"]:
        if (edge["SrcStation"], edge["DestStation"], edge["TransType"]) in (
            ("LA", "LP2", 0), ("LP2", "LA", 1),
        ):
            edge["Time"] = 1
    for material in recording["updates"][0]["Materials"][80:]:
        material["Route"]["RouteSteps"][0]["Visits"][0]["StationName"] = "LP2"
    bound = calculate_resource_capacity_bound(recording)
    inlet = next(item for item in bound["dedicatedLoadLocks"] if item["station"] == "LA")
    assert inlet["candidateLoadPorts"] == ["LP1", "LP2"]
    assert Fraction(inlet["minimumAtmosphereRoundTripSeconds"]) == 3
    assert Fraction(bound["exactUpperBoundWph"]) == Fraction(720000, 6440)


@pytest.mark.parametrize("empty_wac", [False, True], ids=["dummy", "dummy-wac"])
def test_dummy_traffic_consumes_capacity_without_becoming_effective_product(empty_wac):
    """十片产品加六趟 Dummy 时，满载批只有 1.25 片有效产品；空腔 WAC 不增加通行。"""
    recording = dummy_capacity_recording(empty_wac=empty_wac)
    original = deepcopy(recording)
    bound = calculate_resource_capacity_bound(recording)
    assert bound["productCount"] == 10
    assert bound["dummyTraffic"]["requiredTrips"] == 6
    assert bound["dummyTraffic"]["effectiveProductFraction"] == "5/8"
    assert Fraction(bound["exactUpperBoundWph"]) == Fraction(450000, 6849)
    assert all(item["hasEmptyWac"] == empty_wac for item in bound["dummyTraffic"]["obligations"])
    assert bound["certificate"]["verified"] is True
    assert bound["certificate"]["productMixIndependent"] is False
    assert recording == original


@pytest.mark.parametrize("pick_seconds,place_seconds,expected", [
    pytest.param(20, 4.16, Fraction(3600000, 110345), id="dummy-port-inbound-refill"),
    pytest.param(4.78, 32, Fraction(360000, 11631), id="dummy-port-outbound-unload-and-robot-travel"),
])
def test_dummy_port_round_trips_are_separate_and_allow_most_favorable_mixed_batches(pick_seconds, place_seconds, expected):
    """混批允许最有利次序；入口补片、出口卸片及归库带片搬运分别消耗必要资源。"""
    recording = dummy_capacity_recording(dummy_counts=(20,), dummy_pick_seconds=pick_seconds,
                                         dummy_place_seconds=place_seconds)
    bound = calculate_resource_capacity_bound(recording)
    assert Fraction(bound["exactUpperBoundWph"]) == expected
    locks = {item["station"]: item for item in bound["dedicatedLoadLocks"]}
    assert Fraction(locks["LA"]["portRoundTripSeconds"]["DummyPort"]) == Fraction(str(pick_seconds)) + Fraction(231, 100)
    assert Fraction(locks["LB"]["portRoundTripSeconds"]["DummyPort"]) == Fraction(str(place_seconds)) + Fraction(218, 100)


def test_dummy_inventory_reuse_and_repeated_updates_do_not_change_required_trips():
    """同一库存复用六次仍收费六趟；重算重复的 PJob/物料不再次生成清洁义务。"""
    one = dummy_capacity_recording(inventory_count=1)
    many = dummy_capacity_recording(inventory_count=6)
    one["updates"].append(deepcopy(one["updates"][0]))
    first, second = calculate_resource_capacity_bound(one), calculate_resource_capacity_bound(many)
    assert first["exactUpperBoundWph"] == second["exactUpperBoundWph"]
    assert first["dummyTraffic"]["requiredTrips"] == second["dummyTraffic"]["requiredTrips"] == 6


def test_dummy_obligations_repeat_per_pjob_but_optional_idle_cleaning_is_relaxed():
    """新 PJob 必须重新承担六趟；条件可能不触发时不能强制扣除六趟产能。"""
    recording = dummy_capacity_recording()
    update = deepcopy(recording["updates"][0])
    for material in update["Materials"]:
        if material.get("PJobName") == "T.P1":
            material["PJobName"], material["ID"] = "T.P2", material["ID"] + 100
    update["ProcessJobs"][0]["JobName"] = "T.P2"
    update["ProcessJobs"][0]["MatList"] = list(range(100, 110))
    recording["updates"].append(update)
    bound = calculate_resource_capacity_bound(recording)
    assert bound["productCount"] == 20
    assert bound["dummyTraffic"]["requiredTrips"] == 12
    assert Fraction(bound["exactUpperBoundWph"]) == Fraction(450000, 6849)
    for event in recording["updates"]:
        for conditions in event["ProcessJobs"][0]["OriginRoute"]["PrePJob"].values():
            conditions[0]["ExecuteOrder"][0]["ThresholdValueList"][0] = 10
    optional = calculate_resource_capacity_bound(recording)
    assert optional["dummyTraffic"]["requiredTrips"] == 0
    assert Fraction(optional["exactUpperBoundWph"]) == Fraction(720000, 6849)


def test_dummy_analysis_excludes_inventory_from_output_and_explains_product_mix_scope():
    """达成率只使用产品样本；带固定 PJob 清洁开销的证书不能外推到任意配比。"""
    recording = dummy_capacity_recording()
    metric = analyze_resource_capacity(recording, {"throughputPerHour": 60, "throughputSampleWafers": list(range(10))})
    assert metric["status"] == "observed"
    assert metric["attainmentRatio"] == pytest.approx(60 / float(Fraction(450000, 6849)))
    metric = analyze_resource_capacity(recording, {"throughputPerHour": 60, "throughputSampleWafers": [1000]})
    assert metric["reason"] == "UNMATCHED_THROUGHPUT_SAMPLE"


@pytest.mark.parametrize("change,reason", [
    ("inventory", "MISSING_DUMMY_INVENTORY"), ("condition", "UNSUPPORTED_DUMMY_CONDITION"),
    ("dynamic", "DYNAMIC_DUMMY_OBLIGATION"),
])
def test_dummy_requirements_need_reliable_frozen_inputs(change, reason):
    """缺少可达库存、复杂条件或同 PJob 定义变更时不给出伪精确的通行上界。"""
    recording = dummy_capacity_recording()
    if change == "inventory":
        recording["updates"][0]["Materials"] = recording["updates"][0]["Materials"][:10]
    elif change == "condition":
        recording["updates"][0]["ProcessJobs"][0]["OriginRoute"]["PrePJob"]["PM1"][0]["ExecuteOrder"][0]["Rule"] = "1 OR 2"
    else:
        recording["updates"].append(deepcopy(recording["updates"][0]))
        recording["updates"][1]["ProcessJobs"][0]["OriginRoute"]["PrePJob"] = {}
    assert analyze_resource_capacity(recording, {})["reason"] == reason


def test_shared_chamber_reentry_loads_are_accumulated():
    """重入同腔必须再次承担加工负荷，不能按独立工序重复提供腔室容量。"""
    recording = resource_capacity_recording((40,))
    for material in recording["updates"][0]["Materials"]:
        steps = material["Route"]["RouteSteps"]
        process, robot = deepcopy(steps[4]), deepcopy(steps[5])
        steps[5:5] = [robot, process]
        for index, step in enumerate(steps):
            step.update(StepID=index, PostStepID=[index + 1] if index + 1 < len(steps) else [])
    assert Fraction(calculate_resource_capacity_bound(recording)["exactUpperBoundWph"]) == Fraction(3600, 88)


@pytest.mark.parametrize("kind,count,interval,expected_seconds", [
    ("none", 10, 0, 48), ("pre", 10, 0, 57), ("post", 10, 0, 57),
    ("both", 10, 0, 66), ("wac", 10, 3, 75), ("wac", 2, 3, 48),
    ("wac", 10, 1, 138),
])
def test_chamber_load_includes_shared_doors_and_finite_job_cleaning(kind, count, interval, expected_seconds):
    """加工 40、取放各 2、共门 4；Pre/Post 按十片摊销，WAC 尾数保留安全放松。"""
    recording = resource_capacity_recording(material_count=count)
    station = recording["plan"]["device"]["Stations"]["PM1"]
    for field, seconds in (("PickPrepareTime", 3), ("PlacePrepareTime", 3),
                           ("PickCompleteTime", 1), ("PlaceCompleteTime", 1)):
        station[field] = {"VTR": seconds}
    condition = {"CheckConditions": {"clean": [{"TaskName": kind, "CleanRecipe": "清洁", "MaterialCount": 0}]},
                 "ExecuteOrder": [{"Alias": "clean", "StateVariableName": "ProcessCount" if kind == "wac" else "IdleTime",
                                   "ThresholdValueList": [interval, 99999]}]}
    for material in recording["updates"][0]["Materials"]:
        route = material["Route"]
        for field, enabled in (("PrePJob", kind in ("pre", "both")), ("PostPJob", kind in ("post", "both"))):
            if enabled:
                route[field] = {"PM1": [deepcopy(condition)]}
        if kind == "wac":
            route["RouteSteps"][4]["Visits"][0]["AfterOutPM"] = [deepcopy(condition)]
    recording["updates"][0]["ProcessRecipes"].append({"ModuleName": "PM1", "Name": "清洁", "Time": 90})
    bound = calculate_resource_capacity_bound(recording)
    assert Fraction(bound["exactUpperBoundWph"]) == Fraction(3600, expected_seconds)
    recording["updates"].append(deepcopy(recording["updates"][0]))
    assert calculate_resource_capacity_bound(recording)["exactUpperBoundWph"] == bound["exactUpperBoundWph"]


@pytest.mark.parametrize("empty_wac,seconds", [(False, Fraction(5034, 5)), (True, Fraction(5064, 5))])
def test_dummy_chamber_time_includes_loaded_clean_and_each_empty_wac(empty_wac, seconds):
    """十产品每片 1004 秒，加两趟 Dummy 的取放、10 秒带片清洁及逐趟 30 秒空腔 WAC。"""
    recording = dummy_capacity_recording(dummy_counts=(2,), empty_wac=empty_wac)
    update = recording["updates"][0]
    for material in update["Materials"][:10]:
        material["Route"]["RouteSteps"][4]["Visits"] = [material["Route"]["RouteSteps"][4]["Visits"][0]]
    update["ProcessJobs"][0]["OriginRoute"]["RouteSteps"][4]["Visits"] = deepcopy(update["Materials"][0]["Route"]["RouteSteps"][4]["Visits"])
    for recipe in update["ProcessRecipes"]:
        recipe["Time"] = 1000 if recipe["Name"] == "加工" else 10 if recipe["Name"] == "/Dummy" else 30
    bound = calculate_resource_capacity_bound(recording)
    assert Fraction(bound["exactUpperBoundWph"]) == 3600 / seconds
    assert bound["dummyTraffic"]["cleaningTimeIncluded"] is True


def test_robot_loaded_travel_is_a_resource_load_independent_of_sequence():
    """单槽大气手每产品取放 8 秒加两段带片各 1 秒，机器人上界为 360 片/h。"""
    recording = resource_capacity_recording((0, 0, 0))
    robot = recording["plan"]["device"]["Robots"]["ATR"]
    robot["PrepTransTime"] = [{"SrcStation": source, "DestStation": target, "TransType": 1,
                                "Time": int(source != target)}
                               for source in ("LP1", "LA", "LB") for target in ("LP1", "LA", "LB")]
    assert Fraction(calculate_resource_capacity_bound(recording)["exactUpperBoundWph"]) == 360


def test_single_slot_robot_also_pays_necessary_empty_reposition():
    """单进单出 ATR：取放 15.72、两段带片 2、入口到出口必要空载 1，共 18.72 秒。"""
    recording = dedicated_lock_recording()
    device = recording["plan"]["device"]
    for name in ("LA", "LB"):
        for field in ("PickPrepareTime", "PickCompleteTime", "PlacePrepareTime", "PlaceCompleteTime"):
            device["Stations"][name][field] = {}
        for timing in device["Stations"][name]["PrePrepareTime"]:
            timing["Time"] = 0
    device["Robots"]["ATR"]["PrepTransTime"] = [
        {"SrcStation": source, "DestStation": target, "TransType": kind, "Time": int(source != target)}
        for source in ("LP1", "LA", "LB") for target in ("LP1", "LA", "LB") for kind in (0, 1)]
    assert Fraction(calculate_resource_capacity_bound(recording)["exactUpperBoundWph"]) == Fraction(360000, 1872)


def test_wac_tail_budget_is_not_split_by_heterogeneous_material_profiles():
    """同 PJob 十片分两腔各五片、K=10 时都不清洁；不能把 PJob 尾数预算也折半。"""
    recording = resource_capacity_recording((40, 40), material_count=10)
    condition = {"CheckConditions": {"wac": [{"CleanRecipe": "清洁", "MaterialCount": 0}]},
                 "ExecuteOrder": [{"Alias": "wac", "StateVariableName": "ProcessCount", "ThresholdValueList": [10, 99999]}]}
    for index, material in enumerate(recording["updates"][0]["Materials"]):
        visits = material["Route"]["RouteSteps"][4]["Visits"]
        chosen = deepcopy(visits[0 if index < 5 else 1])
        chosen["AfterOutPM"] = [deepcopy(condition)]
        material["Route"]["RouteSteps"][4]["Visits"] = [chosen]
    recording["updates"][0]["ProcessRecipes"].extend(
        {"ModuleName": name, "Name": "清洁", "Time": 1000} for name in ("PM1", "PM2"))
    assert Fraction(calculate_resource_capacity_bound(recording)["exactUpperBoundWph"]) == Fraction(7200, 44)


def test_dual_arm_does_not_halve_single_slot_chamber_service():
    """双臂的组合能力声明不减少单槽 PM 的逐片取旧放新工作量。"""
    recording = resource_capacity_recording(can_multi_transfer=True)
    assert Fraction(calculate_resource_capacity_bound(recording)["exactUpperBoundWph"]) == Fraction(3600, 44)


def test_explicit_cross_station_group_allows_optimistic_parallel_service():
    """精确站组映射能同时服务两个单槽站，不能把双站 MultiPick 误计为两次串行工作。"""
    recording = resource_capacity_recording((0, 0), can_multi_transfer=True)
    robots = recording["plan"]["device"]["Robots"]
    for field in ("PickTime", "PlaceTime"):
        robots["ATR"][field] = {name: 0 for name in robots["ATR"][field]}
    robots["VTR"]["ArmInfo"] = {"DualSlotArm": {
        "IsEnable": True, "SlotIDs": [1, 2], "AccessibleStations": ['PM1', 'PM2', 'LA', 'LB']}}
    for arm in robots["VTR"]["ArmInfo"].values():
        arm["SlotsStationMap"] = {"PM-pair": {"1": [{"Key": "PM1", "Value": 1}],
                                                   "2": [{"Key": "PM2", "Value": 1}]}}
    assert Fraction(calculate_resource_capacity_bound(recording)["exactUpperBoundWph"]) == Fraction(900)


def test_single_robot_slot_candidates_do_not_create_extra_carrying_capacity():
    """单槽臂对准多个锁槽仍只取一片；双臂也不能按候选槽数摊销取放。"""
    recording = resource_capacity_recording((0,), pressure_seconds=100, can_multi_transfer=True)
    for robot in recording["plan"]["device"]["Robots"].values():
        for arm in robot["ArmInfo"].values():
            arm["SlotsStationMap"] = {
                name: {str(arm["SlotIDs"][0]): [{"Key": name, "Value": slot} for slot in (1, 2)]}
                for name in ("LA", "LB")
            }
    # 每锁每片承担两个 ATR 单片动作和两个 VTR 单片动作：4 + 4 = 8 秒。
    assert Fraction(calculate_resource_capacity_bound(recording)["exactUpperBoundWph"]) == Fraction(7200, 108)


@pytest.mark.parametrize('alignment', [0, 1.5])
def test_dual_arm_lock_batch_keeps_two_picks_and_alignment(alignment):
    """CanMultiTrans 为真但两臂各一槽时，入口仍计两次 Pick 和一次带片对准。"""
    recording = dedicated_lock_recording(grouped_vacuum=False, alignment_seconds=alignment)
    recording['plan']['device']['Robots']['VTR']['CanMultiTrans'] = True
    bound = calculate_resource_capacity_bound(recording)
    pair = next(row for lock in bound['dedicatedLoadLocks'] if lock['station'] == 'LA'
                for row in lock['batches'] if row['batchSize'] == 2)
    assert pair['vacuumAccess'] == 'individual'
    assert Fraction(pair['vacuumServiceSeconds']) == Fraction('12.72') + Fraction(str(alignment))
    assert Fraction(bound['exactUpperBoundWph']) == Fraction(7200) / (Fraction('74.85') + Fraction(str(alignment)))


@pytest.mark.parametrize("interval,status,ratio", [(50, "observed", .88), (40, "window-exceeds-bound", 1.1)])
def test_analysis_attainment_is_observation_and_never_clipped(interval, status, ratio):
    """按官方居中 120 片口径计算比率，超过上界时保留数值而不宣称最优。"""
    recording = resource_capacity_recording()
    performance = analyze_schedule_performance(resource_capacity_moves(interval=interval),
        recording["plan"]["device"], metric_groups=["resource_capacity"], resource_capacity_context=recording)
    metric = performance["resourceCapacity"]
    assert metric["status"] == status
    assert metric["attainmentRatio"] == pytest.approx(ratio)
    assert metric["optimalityCertified"] is False
    assert metric["maximumImprovementRatio"] == (pytest.approx(1 / ratio - 1) if ratio < 1 else None)
    assert performance["throughputSampleCount"] == 120
    case = analyze_test_group_performance([{"id": "one", "performance": performance}])["cases"][0]
    assert case["resourceCapacity"] == metric


@pytest.mark.parametrize("change,reason", [
    ("missing", "MISSING_FROZEN_INPUT"), ("variation", "EXECUTION_TIMING_VARIATION"),
    ("recipe", "MISSING_PROCESS_RECIPE"), ("negative-offset", "NEGATIVE_HANDLING_OFFSET"),
])
def test_unavailable_inputs_have_stable_reasons(change, reason):
    """缺少可靠输入不能用零、默认加工时间或实际动作反推补齐。"""
    recording = resource_capacity_recording()
    if change == "missing":
        recording = None
    elif change == "variation":
        recording["plan"]["executionTimingEnabled"] = True
    elif change == "recipe":
        recording["updates"][0]["ProcessRecipes"] = []
    else:
        recording["updates"][0]["Materials"][0]["Route"]["RouteSteps"][4]["Visits"][0]["MoveTimeOffset"] = {"4": -2}
    metric = analyze_resource_capacity(recording, {})
    assert metric["reason"] == reason
    assert metric["attainmentRatio"] is None


def test_missing_sample_preserves_upper_bound_and_mixed_sample_is_not_compared():
    """样本不足仍能查看上界，混合工艺的局部出片不能冒充完整产品组合。"""
    recording = resource_capacity_recording()
    empty = analyze_resource_capacity(recording, {})
    assert empty["upperBoundWph"] is not None
    assert empty["reason"] == "INSUFFICIENT_THROUGHPUT_SAMPLE"
    for material in recording["updates"][0]["Materials"][80:]:
        material["Route"]["RouteSteps"][4]["Visits"][0]["ProcessRecipe"] = "另一工艺"
    recording["updates"][0]["ProcessRecipes"].append({"Name": "另一工艺", "ModuleName": "PM1", "Time": 80})
    metric = analyze_resource_capacity(recording, {"throughputPerHour": 60, "throughputSampleWafers": list(range(60))})
    assert metric["reason"] == "PRODUCT_MIX_MISMATCH"
    assert metric["certificate"]["productMixIndependent"] is False
    assert metric["upperBoundWph"] is not None
    assert metric["attainmentRatio"] is None


@pytest.mark.parametrize("load_port_seconds", [2, 3.5], ids=["equal-timing", "different-nonlimiting-timing"])
@pytest.mark.parametrize('cleaning', ['none', 'post', 'wac', 'dummy', 'dummy-wac'])
def test_nonlimiting_load_ports_do_not_cause_false_product_mix_mismatch(load_port_seconds, cleaning):
    """同工艺跨 LP 的样本比例变化可比较，保留各完整 PJob 的清洁与 Dummy 负荷。"""
    recording = (dummy_capacity_recording(product_count=160, empty_wac=cleaning == 'dummy-wac')
                 if cleaning.startswith('dummy') else resource_capacity_recording())
    device = recording["plan"]["device"]
    device["Stations"]["LP2"] = deepcopy(device["Stations"]["LP1"])
    for robot in device["Robots"].values():
        for field in ("PickTime", "PlaceTime"):
            robot[field]["LP2"] = load_port_seconds
    update = recording['updates'][0]
    condition = {'CheckConditions': {'clean': [{'TaskName': cleaning, 'CleanRecipe': '清洁', 'MaterialCount': 0}]},
                 'ExecuteOrder': [{'Alias': 'clean', 'StateVariableName': 'ProcessCount' if cleaning == 'wac' else 'IdleTime',
                                   'ThresholdValueList': [3 if cleaning == 'wac' else 0, 99999]}]}
    if cleaning in ('post', 'wac'):
        update['ProcessRecipes'].append({'ModuleName': 'PM1', 'Name': '清洁', 'Time': 90})
        for material in update['Materials']:
            if cleaning == 'post': material['Route']['PostPJob'] = {'PM1': [deepcopy(condition)]}
            else: material['Route']['RouteSteps'][4]['Visits'][0]['AfterOutPM'] = [deepcopy(condition)]
    products = [material for material in update['Materials'] if material.get('SrcPortName') == 'LP1']
    for material in products[80:]:
        material['PJobName'] = 'T.P2'
        material['SrcPortName'] = 'LP2'
        for step in (material["Route"]["RouteSteps"][0], material["Route"]["RouteSteps"][-1]):
            step["Visits"][0]["StationName"] = "LP2"
    if cleaning.startswith('dummy'):
        first = update['ProcessJobs'][0]
        first['MatList'] = [material['ID'] for material in products[:80]]
        second = deepcopy(first)
        second['JobName'] = 'T.P2'
        second['MatList'] = [material['ID'] for material in products[80:]]
        for step in (second['OriginRoute']['RouteSteps'][0], second['OriginRoute']['RouteSteps'][-1]):
            step['Visits'][0]['StationName'] = 'LP2'
        update['ProcessJobs'].append(second)
    observed_throughput = 72 if cleaning == 'none' else 30
    metric = analyze_resource_capacity(recording, {"throughputPerHour": observed_throughput, "throughputSampleWafers": list(range(60))})
    assert metric["status"] == "observed"
    assert metric["certificate"]["productMixIndependent"] is True
    assert metric["attainmentRatio"] == pytest.approx(observed_throughput / metric['upperBoundWph'])
    if cleaning.startswith('dummy') and load_port_seconds == 3.5:
        # 两个任务的辅助通行量不同后，端口比例变化确实会改变产品/清洁组合。
        condition = next(iter(update['ProcessJobs'][1]['OriginRoute']['PrePJob'].values()))[0]
        next(iter(condition['CheckConditions'].values()))[0]['MaterialCount'] += 1
        incompatible = analyze_resource_capacity(recording, {
            'throughputPerHour': observed_throughput, 'throughputSampleWafers': list(range(60))})
        assert incompatible['reason'] == 'PRODUCT_MIX_MISMATCH'
        assert incompatible['attainmentRatio'] is None


def test_repeated_update_is_not_additional_production_or_duplicate_cleaning():
    """重复重算不增加产品与清洁义务；无标准任务字段的历史引用不冒充可计时清洁。"""
    recording = resource_capacity_recording()
    original = calculate_resource_capacity_bound(recording)
    recording["updates"].append(deepcopy(recording["updates"][0]))
    for update in recording["updates"]:
        for material in update["Materials"]:
            material["Route"]["PostPJob"] = {"PM1": [{"CleanTask": "长清洁"}]}
    bound = calculate_resource_capacity_bound(recording)
    assert bound["exactUpperBoundWph"] == original["exactUpperBoundWph"]
    assert bound["productCount"] == original["productCount"]


def test_exact_solver_rejects_unbounded_and_honors_cancellation():
    """无证书时不能返回上界；协作取消应传播到后台任务预算。"""
    with pytest.raises(ValueError, match="有限产能上界"):
        maximize_resource_flow([], 1)
    with pytest.raises(TimeoutError):
        maximize_resource_flow([({0: Fraction(2)}, Fraction(1))], 1, lambda: True)


def test_schedule_request_uses_saved_input_instead_of_current_device(monkeypatch):
    """从结果分析入口恢复冻结工艺，调用者提供的新配置不能改变资源分母。"""
    from app.backend import schedule_analysis_service
    recording = resource_capacity_recording()
    saved = {"MoveList": resource_capacity_moves(), "ReplayContext": recording}
    monkeypatch.setattr(schedule_analysis_service, "read_result", lambda *args, **kwargs: saved)
    response = schedule_analysis_service.analyze_schedule_request({
        "resultId": "synthetic-resource-input", "device": {"Stations": {}, "Robots": {}},
        "metricGroups": ["resource_capacity"], "replayContext": {"plan": {"device": {}}},
    })
    metric = response["analysis"]["resourceCapacity"]
    assert Fraction(metric["exactUpperBoundWph"]) == Fraction(3600, 44)
    assert metric["attainmentRatio"] == pytest.approx(.88)
    saved["Validation"] = {"Status": "failed", "Issues": [{"Code": "CLEAN.WAC_MISSING"}]}
    failed = schedule_analysis_service.analyze_schedule_request({
        "resultId": "synthetic-resource-input", "metricGroups": ["resource_capacity"],
    })["analysis"]["resourceCapacity"]
    assert failed["upperBoundWph"] == metric["upperBoundWph"]
    assert failed["attainmentRatio"] is None
    assert failed["reason"] == "OUTPUT_NOT_VALIDATED"
