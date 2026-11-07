"""真空锁单项上界：按手算校对策略分流、取放与切压，并验证查询无需工艺。"""
from copy import deepcopy

import pytest

from app.backend.theory_capacity.loadlock_bounds import analyze_device_loadlocks, analyze_loadlock_bounds
from tests.support.compact_period_cases import period_problem, period_arguments
from tests.support.theory_capacity_fixtures import device_overview


def study(problem, members=1):
    """从合成设备读取锁计时；不把加工阶段交给上界计算。"""
    args = period_arguments(problem, "shared-bidirectional")
    return analyze_loadlock_bounds(args["timing"], args["loadlocks"],
                                   args["vacuum_robot"], args["atmosphere_robot"], members)


def test_hand_calculation_for_asymmetric_locks():
    """复核页面手算；分向仍恢复压力，但每锁只做两个取放。"""
    problem = period_problem("shared-bidirectional", "single", 0)
    for robot in problem.robots.values():
        robot.pick_time = dict.fromkeys(robot.scope, 1)
        robot.place_time = dict.fromkeys(robot.scope, 1)
    problem.chambers["LA"].pump_time = problem.chambers["LA"].vent_time = 18
    problem.chambers["LB"].pump_time = problem.chambers["LB"].vent_time = 48
    rows = {(row["code"], row["batch"]): row for row in study(problem)["rows"]}
    for key, occupied in {
        ("F1", 1): 40, ("F1", 2): 22, ("F2", 1): 100, ("F2", 2): 52,
        ("X1/2", 1): 50, ("X1/2", 2): 26, ("D1→2", 1): 98, ("D2→1", 2): 50,
    }.items():
        assert rows[key]["upper_wph"] == pytest.approx(3600 / occupied)
    assert rows["X1/2", 1]["limiting_channels"] == [2]


def test_batch_capacity_and_physical_members_are_distinct():
    """单槽拒绝双批，成员数只换算物理产出，不扩大压力批容量。"""
    problem = period_problem("shared-bidirectional", "single")
    problem.chambers["LA"].capacity = 1
    one, two = study(problem), study(problem, 2)
    for left, right in zip(one["rows"], two["rows"]):
        if left["code"] != "F2" and left["batch"] == 2:
            assert left["status"] == "unsupported"
            assert "upper_wph" not in left
        elif left["status"] == "bounded":
            assert right["upper_wph"] == pytest.approx(2 * left["upper_wph"])


def test_query_accepts_only_device_data_without_process_chambers():
    """移除所有 PM 后仍可求出相同上界，且不修改任何输入。"""
    init = device_overview()["device"]
    before = deepcopy(init)
    expected = analyze_device_loadlocks(init)
    assert init == before
    assert len(expected["rows"]) == 10
    assert [channel["name"] for channel in expected["channels"]] == ["LA", "LB"]
    init["Stations"] = {name: station for name, station in init["Stations"].items() if not name.startswith("PM")}
    assert analyze_device_loadlocks(init) == expected


def test_internal_robot_is_ignored_but_shared_front_lock_is_ambiguous():
    """不接触前端锁的内部机械手不会影响结果；有两个服务组合时不能任选一个。"""
    init = device_overview()["device"]
    expected = analyze_device_loadlocks(init)
    vacuum = next(robot for robot in init["Robots"].values() if robot["Type"] == "VTMRobot")
    internal = deepcopy(vacuum)
    for arm in internal["ArmInfo"].values():
        arm["AccessibleStations"] = ["PM1"]
    init["Robots"]["SecondVAC"] = internal
    assert analyze_device_loadlocks(init) == expected
    init["Robots"]["SecondVAC"] = deepcopy(vacuum)
    with pytest.raises(ValueError, match="多组机械手"):
        analyze_device_loadlocks(init)
