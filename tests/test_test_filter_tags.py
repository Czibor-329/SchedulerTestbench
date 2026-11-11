"""首页筛选分类的独立风险：真实路径、逻辑压力通道及实际清洁引用；只用合成输入。"""

from copy import deepcopy

import pytest

from app.backend.workspace.test_filter_tags import classify_test_filter_tags


def filter_input(nodes, entry=("LL1", "LL2"), exit_locks=None, references=()):
    """生成指定 PM 候选链与锁分工的最小测试，清洁只通过 PJob 实例引用。"""
    exit_locks = entry if exit_locks is None else exit_locks
    route = {"name": "路线", "stages": [
        {"visits": [{"stationName": name} for name in entry]},
        *[{"needProcess": True, "visits": [{"stationName": name} for name in node]} for node in nodes],
        {"visits": [{"stationName": name} for name in exit_locks]},
    ]}
    test = {"name": "TS-13", "cleans": [
        {"name": "pre", "cleanType": "preclean"}, {"name": "post", "cleanType": "postclean"},
        {"name": "dummy", "cleanType": "dummy"}, {"name": "wac", "cleanType": "dummywac"},
        {"name": "product-wac", "cleanType": "wacclean"},
    ], "rounds": [{"cjobs": [{"pjobs": [{"routeRef": "路线", "routeConfig": {
        "prePJobCleanRefs": list(references), "stages": {},
    }}]}]}]}
    init = {"Stations": {name: {"Type": "LoadLock"} for name in ("LL1", "LL2")}, "Robots": {}}
    return test, [route], init


@pytest.mark.parametrize("nodes,kind", [
    ((("PM1",),), "single-node"), ((("PM1", "PM2"),), "parallel"),
    ((("PM1",), ("PM2",)), "serial"), ((("PM1",), ("PM2", "PM3")), "mixed"),
    ((("PM1", "PM2"), ("PM2",)), "reentrant"),
])
@pytest.mark.parametrize("entry,exit_locks,channel", [
    (("LL1", "LL2"), ("LL2", "LL1"), "shared-bidirectional"),
    (("LL1",), ("LL2",), "dedicated-entry-exit"),
    (("LL1",), ("LL1",), "single-bidirectional"),
])
def test_route_shape_and_channel_use_actual_candidates(nodes, kind, entry, exit_locks, channel):
    """分类不依赖测试名、候选顺序、未使用的设备锁或未引用清洁。"""
    payload = filter_input(nodes, entry, exit_locks)
    original = deepcopy(payload)
    assert set(classify_test_filter_tags(*payload)) == {kind, channel, "noclean"}
    assert payload == original


@pytest.mark.parametrize("references,expected", [
    (("pre", "post"), {"preclean", "endclean"}),
    (("dummy",), {"dummy"}), (("wac",), {"dummywac"}),
    (("product-wac",), {"wacclean"}), (("unknown",), set()),
])
def test_clean_labels_only_include_referenced_definitions(references, expected):
    """Dummy 与 DummyWAC 独立，产品 WAC 和未知引用都不能误标无清洁。"""
    tags = set(classify_test_filter_tags(*filter_input((("PM1",),), references=references)))
    assert tags - {"single-node", "shared-bidirectional"} == expected


def test_per_job_clean_config_overrides_test_defaults_and_collects_visit_references():
    """PJob 独立配置优先，工序/Visit 清洁及多轮多路径分类合并且不被默认值覆盖。"""
    test, routes, init = filter_input((("PM1",),))
    test["routeConfigs"] = {"路线": {"prePJobCleanRefs": ["pre"]}}
    config = test["rounds"][0]["cjobs"][0]["pjobs"][0]["routeConfig"]
    config["stages"] = {"2": {"afterCleanRefs": ["post"], "visits": [{"beforeCleanRefs": ["dummy"]}]}}
    assert set(classify_test_filter_tags(test, routes, init)) == {"single-node", "shared-bidirectional", "endclean", "dummy"}
    del test["rounds"][0]["cjobs"][0]["pjobs"][0]["routeConfig"]
    assert "preclean" in classify_test_filter_tags(test, routes, init)
    assert classify_test_filter_tags({"rounds": []}, routes, init) == []


def test_dual_chamber_paired_locks_are_one_logical_channel():
    """同一压力通道中的两个物理锁不能误标双通道。"""
    test, routes, init = filter_input((("PM1",),))
    init["Stations"]["PM1"] = {"Type": "MultiProcessChamber"}
    init["Robots"] = {"ATR": {"ArmInfo": {"A": {"SlotsStationMap": {
        "LA": {"1": [{"Key": "LL1"}], "2": [{"Key": "LL2"}]},
    }}}}}
    assert set(classify_test_filter_tags(test, routes, init)) == {"single-node", "single-bidirectional", "noclean"}
