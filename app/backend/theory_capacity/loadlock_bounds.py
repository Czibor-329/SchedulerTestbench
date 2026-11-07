"""真空锁策略的吞吐上界，仅计每把锁的抽充气及必要取放。

独立于工艺、加工时间与 Cycle。按平台逻辑通道计量，再换算为物理片数。
"""
from itertools import combinations
from math import isfinite

from app.backend.theory_capacity.device_input import detect_dual_chamber, read_device_timing
from app.backend.theory_capacity.input_model import CapacityInput, DeviceDurations

SECONDS_PER_HOUR = 3600.0


def _nonnegative(value):
    """缺失、非有限或负时长不能用于推导。"""
    if value is None or isinstance(value, bool) or not isfinite(float(value)) or float(value) < 0:
        raise ValueError("真空锁缺少有效的抽充气或取放时间")
    return float(value)


def analyze_loadlock_bounds(timing, locks, vacuum, atmosphere, members):
    """用设备计时枚举固定、交替、分向和两种批量，返回逐锁参数及每项策略的上界。"""
    if type(members) is not int or members not in (1, 2):
        raise ValueError("每单元物理片数必须为 1 或 2")
    if not locks:
        raise ValueError("未找到大气机械手和真空机械手均可访问的真空锁")

    channels = []
    for number, name in enumerate(locks, 1):
        chamber = timing.chambers[name]
        channels.append(dict(
            number=number, name=name, capacity=chamber.capacity,
            pump=_nonnegative(chamber.pump_time), vent=_nonnegative(chamber.vent_time),
            inbound=_nonnegative(timing.place_t(atmosphere, name)) + _nonnegative(timing.pick_t(vacuum, name)),
            outbound=_nonnegative(timing.place_t(vacuum, name)) + _nonnegative(timing.pick_t(atmosphere, name)),
        ))

    # 策略代号中的数字始终对应本次查询的通道编号；D 的箭头指明入口与出口。
    configurations = [("fixed", (lock,), f"F{lock['number']}") for lock in channels]
    for left, right in combinations(channels, 2):
        configurations.append(("alternate", (left, right), f"X{left['number']}/{right['number']}"))
        configurations.extend(("dedicated", (entry, exit), f"D{entry['number']}→{exit['number']}")
                              for entry, exit in ((left, right), (right, left)))

    rows = []
    for mode, selected, code in configurations:
        for batch in (1, 2):
            row = dict(code=code, batch=batch, status="bounded")
            rows.append(row)
            if any(lock["capacity"] < batch for lock in selected):
                row.update(status="unsupported", reason="锁容量不足")
                continue
            # 交替时每把锁服务一半的产品；固定和分向中每把参与的锁均服务全部产品。
            occupied = []
            for index, lock in enumerate(selected):
                handling = lock["inbound"] if mode == "dedicated" and index == 0 else (
                    lock["outbound"] if mode == "dedicated" else lock["inbound"] + lock["outbound"])
                seconds = handling + (lock["pump"] + lock["vent"]) / batch
                occupied.append(seconds / 2 if mode == "alternate" else seconds)
            required = max(occupied)
            if required == 0:
                row.update(status="unbounded", reason="计时不足以给出有限上界")
            else:
                row.update(upper_wph=SECONDS_PER_HOUR * members / required,
                           limiting_channels=[lock["number"] for lock, work in zip(selected, occupied)
                                              if work == required])
    return dict(rows=rows, members_per_unit=members, channels=channels)


def analyze_device_loadlocks(init):
    """选出直接连接大气侧的锁；没有共达锁的内部机械手不参与。"""
    raw_robots = init.get("Robots", {})
    chambers, robots, _ = read_device_timing(init)
    lock_names = {name for name, chamber in chambers.items() if chamber.type == "LoadLock"}
    vacuums = [name for name, robot in raw_robots.items() if robot.get("Type") in ("VTMRobot", "HighVTMRobot")]
    atmospheres = [name for name, robot in raw_robots.items() if robot.get("Type") == "ATMRobot"]
    pairs = []
    for vacuum in vacuums:
        for atmosphere in atmospheres:
            shared = lock_names.intersection(robots[vacuum].scope, robots[atmosphere].scope)
            if shared:
                pairs.append((vacuum, atmosphere, sorted(shared)))
    if not pairs:
        raise ValueError("未找到大气机械手和真空机械手均可访问的真空锁")
    if len(pairs) > 1:
        raise ValueError("设备有多组机械手共用或分别访问前端锁，目前需要分组计算")
    vacuum, atmosphere, locks = pairs[0]
    members = 2 if detect_dual_chamber(init["Stations"]) else 1
    timing = DeviceDurations(CapacityInput(chambers, robots, []))
    return analyze_loadlock_bounds(timing, locks, vacuum, atmosphere, members)
