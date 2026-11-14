"""真空搬运图的最小领域输入；明确双臂逐片、PM 单槽和有限 PJob Dummy 比例。"""

from collections import Counter
from fractions import Fraction

from app.backend.theory_capacity.resource_capacity_input import ResourceCapacityInput, ResourceOption


def vacuum_transport_input(*, process_stages=(("PM1",),), dummy_counts=None,
                           product_count=25, handling_seconds=2):
    """构造零转位领域输入，返回独立资源模型，供搬运状态和证书验证使用。

    process_stages 指定逐工序候选 PM，允许同一物理 PM 重入；dummy_counts
    为本 PJob 各 PM 必需归库趟数。所有取放均逐片耗时 handling_seconds。
    """
    dummy_counts = dict(dummy_counts or {})
    chambers = sorted({name for stage in process_stages for name in stage} | set(dummy_counts))
    stations = {name: {"Type": "ProcessChamber", "Capacity": 1, "Slots": [1]} for name in chambers}
    stations.update({name: {"Type": "LoadLock", "Capacity": 2, "Slots": [1, 2]} for name in ("LA", "LB")})
    stations.update({name: {"Type": kind, "Capacity": 25, "Slots": list(range(1, 26))}
                     for name, kind in (("LP1", "LoadPort"), ("DummyPort", "DummyPort"))})
    robots = {"VTR": {"Type": "VTMRobot", "Capacity": 2,
                       "ArmInfo": {name: {"IsEnable": True, "SlotIDs": [slot]}
                                   for name, slot in (("ArmA", 1), ("ArmB", 2))},
                       "PickTime": {name: handling_seconds for name in stations},
                       "PlaceTime": {name: handling_seconds for name in stations},
                       "PrepTransTime": []}}

    def option(name, incoming="", outgoing="", pressure=""):
        """按显式入/出机器人构造一项必要站点负荷，不隐藏同步取放假设。"""
        return ResourceOption(name, Fraction(0), outgoing,
                              Fraction(handling_seconds) if outgoing else Fraction(0), incoming,
                              Fraction(handling_seconds) if incoming else Fraction(0), pressure)

    def stream(stages, port):
        """保留端口、两个候选锁和真实 PM 工序；不同访问不会复制物理腔室。"""
        return ((option(port, outgoing="ATR"),),
                tuple(option(name, "ATR", "VTR", "pump") for name in ("LA", "LB")),
                *(tuple(option(name, "VTR", "VTR") for name in stage) for stage in stages),
                tuple(option(name, "VTR", "ATR", "vent") for name in ("LA", "LB")),
                (option(port, incoming="ATR"),))

    product = stream(process_stages, "LP1")
    problem = ResourceCapacityInput(stations, Counter({product: product_count}), {}, robots)
    problem.dummy_flows = Counter({stream(((name,),), "DummyPort"): count
                                  for name, count in dummy_counts.items()})
    return problem
