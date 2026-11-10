"""构造可导入平台的 R3 合成研究设备，仅包含标准 Stations 和 Robots。

固定整数计时用于研究复现。加工与清洁配方由测试路线另行定义。
本模块从零构造数据，命令行通过临时工作区验证设备包并写入 .tmp。
"""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any


DEVICE_NAME = "R3-公开研究机"
LOAD_PORTS = ("LP1", "LP2")
LOAD_LOCKS = ("LA", "LB")
PROCESS_CHAMBERS = ("PM1", "PM2", "PM3")
ATMOSPHERE_ROBOT = "ATR"
VACUUM_ROBOT = "VTR"
LOAD_PORT_CAPACITY = 25
LOAD_PORT_SLOTS = tuple(range(1, LOAD_PORT_CAPACITY + 1))
LOAD_LOCK_SLOTS = (1, 2)
PROCESS_CHAMBER_SLOTS = (1,)
HANDLING_SECONDS = 5
TRANSFER_SECONDS = 2
DOOR_OPEN_SECONDS = 4
DOOR_CLOSE_SECONDS = 1
PUMP_SECONDS = 20
VENT_SECONDS = 20

# 标准接口的模块状态、状态变量和转位类型编码。
NORMAL_STATE = 0
COUNTER_VARIABLE = 1
TRANSFER_TYPES = (0, 1)


def _station(
    name: str,
    station_type: str,
    slots: tuple[int, ...],
    robots: tuple[str, ...],
    *,
    has_door: bool = False,
) -> dict[str, Any]:
    """以给定可访问 Robot 和槽位生成站点，按门配置填充准备、完成时间。"""
    opening = DOOR_OPEN_SECONDS if has_door else 0
    closing = DOOR_CLOSE_SECONDS if has_door else 0
    return {
        "Name": name,
        "Type": station_type,
        "Capacity": len(slots),
        "Slots": list(slots),
        "PickPrepareTime": {robot: opening for robot in robots},
        "PlacePrepareTime": {robot: opening for robot in robots},
        "PickCompleteTime": {robot: closing for robot in robots},
        "PlaceCompleteTime": {robot: closing for robot in robots},
        "PostCompleteTime": {},
        "State": NORMAL_STATE,
        "TimeToAvailableOfSlot": {str(slot): 0 for slot in (0, *slots)},
    }


def _robot(
    name: str,
    robot_type: str,
    stations: dict[str, dict[str, Any]],
    scope: tuple[str, ...],
    arm_slots: tuple[int, ...],
    initial_station: str,
) -> dict[str, Any]:
    """生成 Robot 计时、空载及有载转位，以及每只手对实际槽位的访问映射。"""
    can_swap = len(arm_slots) == 2
    return {
        "Name": name,
        "Type": robot_type,
        "Capacity": len(arm_slots),
        "PickTime": {station: HANDLING_SECONDS for station in scope},
        "PlaceTime": {station: HANDLING_SECONDS for station in scope},
        "PrepTransTime": [
            {
                "SrcStation": source,
                "DestStation": destination,
                "TransType": transfer_type,
                "Time": 0 if source == destination else TRANSFER_SECONDS,
            }
            for source in scope
            for destination in scope
            for transfer_type in TRANSFER_TYPES
        ],
        "ArmPointerPair": [[station, station] for station in scope] if can_swap else [],
        "CanMultiTrans": can_swap,
        "ArmInfo": {
            arm_name: {
                "Name": arm_name,
                "IsEnable": True,
                "SlotIDs": [slot],
                "AccessibleStations": list(scope),
                "SlotAtStation": initial_station,
                "UseCount": 0,
                "SlotsStationMap": {
                    station: {
                        str(slot): [{"Key": station, "Value": target} for target in stations[station]["Slots"]],
                    }
                    for station in scope
                },
            }
            for arm_name, slot in zip(("ArmA", "ArmB"), arm_slots)
        },
        "State": NORMAL_STATE,
        "TimeToAvailable": 0,
    }


def build_synthetic_device() -> dict[str, Any]:
    """返回新建的 R3 设备 init，无参数，不读取文件或写入工作区。"""
    stations = {
        name: _station(name, "LoadPort", LOAD_PORT_SLOTS, (ATMOSPHERE_ROBOT,))
        for name in LOAD_PORTS
    }
    for name in LOAD_LOCKS:
        station = _station(name, "LoadLock", LOAD_LOCK_SLOTS, (ATMOSPHERE_ROBOT, VACUUM_ROBOT), has_door=True)
        station["LastItem"] = ATMOSPHERE_ROBOT
        station["PrePrepareTime"] = [
            {"LastItem": source, "CurrentItem": target, "Time": duration, "PrePrepareType": action}
            for source, target, duration, action in (
                (ATMOSPHERE_ROBOT, VACUUM_ROBOT, PUMP_SECONDS, "PumpTime"),
                (VACUUM_ROBOT, ATMOSPHERE_ROBOT, VENT_SECONDS, "VentTime"),
            )
        ]
        stations[name] = station
    for name in PROCESS_CHAMBERS:
        station = _station(name, "ProcessChamber", PROCESS_CHAMBER_SLOTS, (VACUUM_ROBOT,), has_door=True)
        station.update({
            "PrePrepareTime": [],
            "LastItem": "",
            "PJobName": "",
            "ByChamberClean": [],
            "StateVariables": {
                "ProcessCount": {
                    "Name": "ProcessCount", "ComputeRule": "", "Type": COUNTER_VARIABLE, "Value": {"Value": 0},
                },
            },
        })
        stations[name] = station

    robots = {
        ATMOSPHERE_ROBOT: _robot(
            ATMOSPHERE_ROBOT, "ATMRobot", stations, (*LOAD_PORTS, *LOAD_LOCKS), (1,), LOAD_PORTS[0],
        ),
        VACUUM_ROBOT: _robot(
            VACUUM_ROBOT, "VTMRobot", stations, (*LOAD_LOCKS, *PROCESS_CHAMBERS), (1, 2), PROCESS_CHAMBERS[0],
        ),
    }
    return {"Stations": stations, "Robots": robots}


def main() -> None:
    """在隔离工作区验证 init，生成 UTF-8 JSON 和平台 v9 交换包。"""
    from app.backend.workspace.catalog_service import import_workspace_device
    from app.backend.workspace.exchange_service import export_workspace_device, import_workspace_device_archive

    output = Path(__file__).resolve().parents[2] / ".tmp" / "research-device"
    output.mkdir(parents=True, exist_ok=True)
    device = build_synthetic_device()
    with TemporaryDirectory(prefix="r3-workspace-", dir=output) as temporary:
        workspace = Path(temporary)
        record, _ = import_workspace_device(DEVICE_NAME, device, path=workspace / "datasets")
        archive, _ = export_workspace_device(record["id"], path=workspace / "datasets")
        imported, _, _ = import_workspace_device_archive(archive, path=workspace / "roundtrip")
        if any(imported["device"].get(key) != value for key, value in device.items()):
            raise ValueError("R3 设备经过交换包往返后内容发生变化")

    init_path = output / "R3-init.json"
    archive_path = output / "R3-device-v9.zip"
    init_path.write_text(json.dumps(device, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    archive_path.write_bytes(archive)
    print(init_path)
    print(archive_path)


if __name__ == "__main__":
    main()
