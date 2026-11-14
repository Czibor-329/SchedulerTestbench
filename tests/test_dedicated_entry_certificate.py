"""入口锁有限批次必要时间证书，覆盖奇数尾批与逐片/组合取放的公式边界。"""

from fractions import Fraction
from copy import deepcopy

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.dedicated_vacuum_search.entry_lock_certificate import finite_entry_bound
from tests.support.resource_capacity_fixtures import dedicated_lock_recording


@pytest.mark.parametrize("count,entry_work,batches", [
    (2, "74.85", 1),
    (3, "132.96", 2),
])
def test_finite_entry_bound_counts_odd_tail_and_boundary_credit(count, entry_work, batches):
    """整数批次数不能按片数除二取小数，末批只减最后关门和回气。"""
    context = dedicated_lock_recording(grouped_vacuum=False)
    context["updates"][0]["Materials"] = context["updates"][0]["Materials"][:count]
    result = finite_entry_bound(context)
    assert result["minimumBatchCount"] == batches
    assert Fraction(result["completeEntryWork"]["exact"]) == Fraction(entry_work)
    assert Fraction(result["terminalCredit"]["exact"]) == Fraction("22.79")
    # 夹具仅有 LP1，首片 4.78 秒取片 + 1 秒转位，最多与 0.67 秒开门重叠。
    assert Fraction(result["initialSupplyDelay"]["exact"]) == Fraction("5.11")


def test_finite_entry_bound_rejects_simultaneous_pair_pick():
    """同一 Arm 双槽可同时取片时，不能误用双臂逐片取放的更强下界。"""
    with pytest.raises(ValueError, match="逐片取放"):
        finite_entry_bound(dedicated_lock_recording(grouped_vacuum=True))


def test_finite_entry_bound_allows_best_cross_port_pairing():
    """两片慢 LP 加两片快 LP 可让快 LP 都作第二片，不能锁定实际同盒配对。"""
    context = dedicated_lock_recording(grouped_vacuum=False)
    device = context["plan"]["device"]
    device["Stations"]["LP2"] = deepcopy(device["Stations"]["LP1"])
    atmosphere = device["Robots"]["ATR"]
    atmosphere["PickTime"]["LP2"] = 1
    atmosphere["PlaceTime"]["LP2"] = 1
    for arm in atmosphere["ArmInfo"].values():
        arm["AccessibleStations"].append("LP2")
    for left in device["Stations"]:
        for right in device["Stations"]:
            if "LP2" not in (left, right):
                continue
            for kind in (0, 1):
                duration = 1 if (left, right, kind) in (("LA", "LP2", 0), ("LP2", "LA", 1)) else 100
                atmosphere["PrepTransTime"].append({
                    "SrcStation": left, "DestStation": right, "TransType": kind, "Time": duration,
                })
    materials = context["updates"][0]["Materials"][:4]
    context["updates"][0]["Materials"] = materials
    for material in materials[2:]:
        material["SrcPortName"] = "LP2"
        for index in (0, -1):
            material["Route"]["RouteSteps"][index]["Visits"][0]["StationName"] = "LP2"
    result = finite_entry_bound(context)
    assert result["minimumBatchCount"] == 2
    assert result["optimisticSecondMembers"] == {"LP2": 2, "LP1": 0}
    assert Fraction(result["roundTripWork"]["exact"]) == 6
    assert Fraction(result["completeEntryWork"]["exact"]) == Fraction("141.52")
