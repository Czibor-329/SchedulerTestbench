"""单进单出真空锁的批服务必要时间，与实际调度序列和切压批量无关。

从冻结路线识别方向互斥的双槽锁，枚举单片/双片压力批，计入每批两侧各一次开关门、
单槽大气手的 LP/DummyPort 往返，以及真空手独立取放之间的带片 PreTrans。异类片允许
最有利混批，Dummy 不产生有效产出。组合取放由设备能力
决定；其它容量、桥接锁或非直接回盒路线保留原资源放松，不强套本模块的补片公式。
"""

from fractions import Fraction
from itertools import combinations_with_replacement
from typing import Any, Mapping

from app.backend.theory_capacity.resource_capacity_input import (
    ResourceCapacityInput, _seconds, pressure_seconds, station_capacity, maximum_simultaneous_transfer_count,
)

EMPTY_TRANSFER = 0
LOADED_TRANSFER = 1
DEDICATED_LOCK_CAPACITY = 2


def _capacity(robot: Mapping[str, Any]) -> int:
    """读取乐观持片容量；站槽映射的候选数不能扩充持片位。"""
    return max(int(robot.get("Capacity") or 0), len(robot.get("Slot") or []),
               sum(len(arm.get("SlotIDs") or []) for arm in (robot.get("ArmInfo") or {}).values()
                   if arm.get("IsEnable") is not False))


def _transfer(robot: Mapping[str, Any], source: str, target: str, kind: int) -> Fraction:
    """计算跨站最短必要移动；同锁对准用显式自转位，缺项按零放松而非猜测。

允许经其它朝向的更短路径，避免把某条直接边误当成任何调度必付的下界。
自转位表示连续独立取放间的手臂对准，不被空路径消掉。
    """
    distances = {}
    for row in robot.get("PrepTransTime") or []:
        if row.get("TransType") == kind:
            key = (str(row.get("SrcStation")), str(row.get("DestStation")))
            duration = _seconds(row.get("Time"), "PrepTransTime")
            distances[key] = min(distances.get(key, duration), duration)
    if source == target:
        return distances.get((source, target), Fraction(0))
    sites = {source, target, *(name for edge in distances for name in edge)}
    # 缺失矩阵项没有可靠下界，取零仍覆盖所有合法路径。
    for left in sites:
        for right in sites:
            distances.setdefault((left, right), Fraction(0))
    for middle in sites:
        for left in sites:
            for right in sites:
                distances[left, right] = min(distances[left, right],
                                              distances[left, middle] + distances[middle, right])
    return distances[source, target]


def _door_seconds(station: Mapping, robot: str, operation: str) -> Fraction:
    """读取一次开门或关门时间；标准接口未声明的门时间按零放松。"""
    return _seconds((station.get(operation) or {}).get(robot, 0), f"{operation}[{robot}]")


def _access_seconds(robot: Mapping, name: str, field: str) -> Fraction:
    """取覆盖该站点的最短单次动作时间，保留设备成组姿态可能更快的放松。"""
    times = robot[field]
    duration = _seconds(times[name], field)
    for arm in (robot.get("ArmInfo") or {}).values():
        if arm.get("IsEnable") is False:
            continue
        for group, mapping in (arm.get("SlotsStationMap") or {}).items():
            if group in times and any(str(member.get("Key")) == name
                                      for members in mapping.values() for member in members):
                duration = min(duration, _seconds(times[group], f"{field}[{group}]"))
    return duration


def _lock_bound(problem: ResourceCapacityInput, name: str, direction: str,
                option: Any, ports: set[str]) -> dict:
    """返回一把锁单片/双片批的最乐观必要周期、分解与每片占用下界。"""
    station = problem.stations[name]
    inlet = direction == "pump"
    atmosphere_name = option.place_robot if inlet else option.pick_robot
    vacuum_name = option.pick_robot if inlet else option.place_robot
    atmosphere, vacuum = problem.robots[atmosphere_name], problem.robots[vacuum_name]
    atmosphere_field = "PlaceTime" if inlet else "PickTime"
    vacuum_field = "PickTime" if inlet else "PlaceTime"
    atmosphere_seconds = _access_seconds(atmosphere, name, atmosphere_field)
    vacuum_seconds = _access_seconds(vacuum, name, vacuum_field)
    # 从锁放完/取完第一片开始，单槽 ATR 必须先补片/卸片才能服务第二片。
    trips = {}
    for port in sorted(ports):
        trips[port] = (
            _transfer(atmosphere, name, port, EMPTY_TRANSFER if inlet else LOADED_TRANSFER)
            + _access_seconds(atmosphere, port, "PickTime" if inlet else "PlaceTime")
            + _transfer(atmosphere, port, name, LOADED_TRANSFER if inlet else EMPTY_TRANSFER)
        )
    atmosphere_gap = min(trips.values())
    vacuum_gap = _transfer(vacuum, name, name, LOADED_TRANSFER)
    doors = sum((_door_seconds(station, robot, field)
                 for robot, fields in (
                     (option.place_robot, ("PlacePrepareTime", "PlaceCompleteTime")),
                     (option.pick_robot, ("PickPrepareTime", "PickCompleteTime")))
                 for field in fields), Fraction(0))
    pressure = pressure_seconds(station, "pump") + pressure_seconds(station, "vent")
    rows = []
    for batch in (1, DEDICATED_LOCK_CAPACITY):
        # 双臂逐片取放并保留对准；仅同一 Arm 多槽才允许同时取放。
        individual_vacuum = batch * vacuum_seconds + (batch - 1) * vacuum_gap
        grouped = maximum_simultaneous_transfer_count(vacuum) >= batch
        vacuum_work = min(individual_vacuum, vacuum_seconds) if grouped else individual_vacuum
        atmosphere_work = batch * atmosphere_seconds + (batch - 1) * atmosphere_gap
        total = pressure + doors + atmosphere_work + vacuum_work
        rows.append({"batchSize": batch, "minimumCycleSeconds": str(total),
                     "secondsPerWafer": str(total / batch),
                     "vacuumAccess": "grouped" if grouped and batch > 1 else "individual",
                     "pressureSeconds": str(pressure), "doorSeconds": str(doors),
                     "doorActionCount": 4, "atmosphereHandlingSeconds": str(batch * atmosphere_seconds),
                     "atmosphereRoundTripSeconds": str((batch - 1) * atmosphere_gap),
                     "vacuumServiceSeconds": str(vacuum_work),
                     "individualVacuumAlignmentSeconds": str((batch - 1) * vacuum_gap)})
    best = min(rows, key=lambda row: Fraction(row["secondsPerWafer"]))
    return {"station": name, "direction": direction, "batches": rows,
            "candidateLoadPorts": sorted(ports), "minimumAtmosphereRoundTripSeconds": str(atmosphere_gap),
            "portRoundTripSeconds": {port: str(seconds) for port, seconds in trips.items()},
            "minimumSecondsPerWafer": best["secondsPerWafer"], "bestBatchSize": best["batchSize"]}


def dedicated_loadlock_bounds(problem: ResourceCapacityInput) -> dict[str, dict]:
    """识别直接 LP/DummyPort 供收片、单槽 ATR、双槽且单向的入口/出口，返回加紧约束。

只依据冻结的完整路线和设备，不读取策略名称、选项或 MoveList。每把锁的候选来源
取最短补片/卸片往返；混批与不同 LP 均被覆盖，枚举两种批量也允许它们任意混用。
不满足前提的锁不追加约束，避免把研究场景的假设强加给其它拓扑。
    """
    usages = {}
    for product in (*problem.products, *problem.dummy_flows):
        for index, stage in enumerate(product):
            for option in stage:
                if option.pressure_direction:
                    usages.setdefault(option.station, []).append((product, index, option))
    bounds = {}
    for name, visits in usages.items():
        if station_capacity(problem.stations[name]) != DEDICATED_LOCK_CAPACITY:
            continue
        identities = {(option.pressure_direction, option.place_robot, option.pick_robot)
                      for _, _, option in visits}
        if len(identities) != 1:
            continue
        direction, place_robot, pick_robot = identities.pop()
        atmosphere = problem.robots[place_robot if direction == "pump" else pick_robot]
        vacuum = problem.robots[pick_robot if direction == "pump" else place_robot]
        if _capacity(atmosphere) != 1 or _capacity(vacuum) < DEDICATED_LOCK_CAPACITY:
            continue
        ports = set()
        for product, index, option in visits:
            boundary_index = index - 1 if direction == "pump" else index + 1
            if not 0 <= boundary_index < len(product):
                break
            boundary = product[boundary_index]
            if any(str(problem.stations[item.station].get("Type", "")).casefold() not in {"loadport", "dummyport"}
                   for item in boundary):
                break
            ports.update(item.station for item in boundary)
        else:
            bounds[name] = _lock_bound(problem, name, direction, visits[0][2], ports)
    return bounds


def dedicated_batch_constraints(bound: Mapping, port_flows: Mapping, first_variable: int) -> tuple[int, list]:
    """把 LP/DummyPort 不同往返代价的单片、双片混批线性化，返回变量末尾与约束。

port_flows 为最短往返秒数到通行变量集合的映射。批变量只表示理想服务量，不生成
动作序列；每个双片批允许任意次序，取两类片中更短的批内往返，覆盖最有利混批。
    """
    classes = sorted(port_flows)
    supplies = {cost: dict.fromkeys(port_flows[cost], Fraction(1)) for cost in classes}
    work, next_variable = {}, first_variable
    single, pair = bound["batches"]
    single_seconds = Fraction(single["minimumCycleSeconds"])
    pair_base = Fraction(pair["minimumCycleSeconds"]) - Fraction(pair["atmosphereRoundTripSeconds"])
    # 单片批不要求批内往返；双片批只有一次补片或卸片往返。
    for cost in classes:
        work[next_variable] = single_seconds
        supplies[cost][next_variable] = -Fraction(1)
        next_variable += 1
    for first, second in combinations_with_replacement(classes, 2):
        work[next_variable] = pair_base + min(first, second)
        for cost in (first, second):
            supplies[cost][next_variable] = supplies[cost].get(next_variable, Fraction(0)) - 1
        next_variable += 1
    name = str(bound["station"])
    constraints = [(row, Fraction(0), f"LoadLock {name} 往返类 {cost} 通行量守恒")
                   for cost, row in supplies.items()]
    seconds_per_hour = 3600
    constraints.append((work, Fraction(seconds_per_hour), f"LoadLock {name} 产品/Dummy 混批服务"))
    return next_variable, constraints
