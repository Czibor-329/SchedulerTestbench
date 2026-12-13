"""物料、模块、整机状态及标准快照读写。"""
from __future__ import annotations
import math
from copy import deepcopy
from dataclasses import dataclass, field
from src.contracts import explicit_robot_slots, pressure_aliases, pressure_transitions
from typing import Any, Dict, Mapping, Optional, Sequence, Set, Tuple
from enum import Enum
from src.model import Problem


PROCESSING_UNPROCESSED = 0
PROCESSING_IN_PROCESS = 1
PROCESSING_PROCESSED = 2


class MaterialState:
    """按 IMaterial 保存身份、物理位置和工艺状态，StageIndex 为算法扩展。

    step_id 表示内部路线进度；from_update 保留标准 StepID。
    物料位置由所属 Materials 集合维护。
    """

    material_id: Any
    pjob_name: str
    StepID: Any
    StageIndex: int | None
    CurrentModuleName: str
    SlotID: int
    ProcessingState: int
    NeedSchedule: bool

    def __init__(self, material_id=None, pjob_name="", step_id=None, **fields):
        """接受物料身份、内部工序和标准字段，复制输入以隔离外部修改。"""
        self.material_id = fields.pop("ID", material_id)
        self.pjob_name = fields.pop("PJobName", pjob_name)
        self.StepID = fields.pop("StepID", None)
        self.StageIndex = fields.pop("StageIndex", step_id)
        self.CurrentModuleName = fields.pop("CurrentModuleName", "")
        self.SlotID = int(fields.pop("SlotID", 1))
        self.ProcessingState = fields.pop("ProcessingState", PROCESSING_UNPROCESSED)
        self.NeedSchedule = fields.pop("NeedSchedule", True)
        self.Fields = deepcopy(fields)


    @property
    def step_id(self):
        """向现有算法返回内部 stage；回放对象返回公司 StepID。"""
        return self.StageIndex if self.StageIndex is not None else self.StepID

    @step_id.setter
    def step_id(self, value):
        """显式记录算法 stage，不覆盖公司 Route StepID。"""
        self.StageIndex = value

    @classmethod
    def from_update(cls, value):
        """从正式 Material 字段构造物料并恢复可选内部 stage 扩展。"""
        fields = dict(value)
        extension = fields.pop("StateExtensions", {})
        return cls(**fields, StageIndex=extension.get("StageIndex"))

    def to_update(self):
        """导出公司字段；内部 stage 单独放入扩展，避免污染 StepID。"""
        value = deepcopy(self.Fields)
        value.update(ID=self.material_id, PJobName=self.pjob_name, StepID=self.StepID,
                     CurrentModuleName=self.CurrentModuleName, SlotID=self.SlotID,
                     ProcessingState=self.ProcessingState, NeedSchedule=self.NeedSchedule)
        value["StateExtensions"] = {"StageIndex": self.StageIndex}
        return value

    def __eq__(self, other):
        return isinstance(other, MaterialState) and vars(self) == vars(other)


DEFAULT_SLOT_ID = 1
ZERO_BASED_SLOT_OFFSET = 1
ATMOSPHERE = "ATM"
VACUUM = "VAC"
LOAD_LOCK_TYPE = "loadlock"
LOAD_PORT_TYPE = "loadport"
DUMMY_PORT_TYPE = "dummyport"
BUFFER_TYPE = "buffer"
INVENTORY_STATION_TYPES = frozenset({
    LOAD_PORT_TYPE,
    DUMMY_PORT_TYPE,
    BUFFER_TYPE,
})
DOORLESS_STATION_NAMES = frozenset({"Cooler"})
TIME_TOLERANCE = 1e-6


def is_doorless_station(name: str) -> bool:
    """返回硬件模型中不产生开关门动作的站点。"""
    return name in DOORLESS_STATION_NAMES


def is_inventory_station(station: "StationState") -> bool:
    """判断站点是否为仅存取晶圆、不能执行 ProcessMove 的库存型站点。"""
    return station.station_type.lower() in INVENTORY_STATION_TYPES


class DoorState(str, Enum):
    """设备门的稳定开闭状态。"""

    CLOSED = "closed"
    OPEN = "open"


class SlotPhase(str, Enum):
    """槽位在已完成 Move 后可观察到的稳定物料状态。"""

    EMPTY = "empty"
    CLEANED = "cleaned"
    UNPROCESSED = "unprocessed"
    COMPLETED = "completed"


@dataclass
class SlotState:
    phase: SlotPhase = SlotPhase.EMPTY
    material: MaterialState | None = None
    busy_until: float = 0.0
    busy_action: str = ""

    def sync_process(self, station):
        if self.material is not None and station.station_type.lower() in PROCESS_STATIONS:
            if self.phase in (SlotPhase.UNPROCESSED, SlotPhase.COMPLETED):
                self.material.ProcessingState = PROCESSING_PROCESSED if self.phase is SlotPhase.COMPLETED else PROCESSING_UNPROCESSED


PROCESS_STATIONS = {"process", "processchamber", "multiprocesschamber"}

_RESOURCE_TIMES = (("DoorBusyUntil", "door_busy_until"), ("TransferBusyUntil", "transfer_busy_until"),
                   ("EnvironmentBusyUntil", "environment_busy_until"))


@dataclass(eq=False)
class StationState:
    name: str
    station_type: str
    slots: dict[int, SlotState] = field(default_factory=dict)
    door: DoorState = DoorState.CLOSED
    door_busy_until: float = 0.0
    transfer_busy_until: float = 0.0
    environment_busy_until: float = 0.0
    State: int = field(default=0, init=False)
    LastItem: str = field(default="", init=False)
    PJobName: str = field(default="", init=False)
    StateVariables: dict = field(default_factory=dict, init=False)
    Fields: dict = field(default_factory=dict, init=False)

    @property
    def is_load_lock(self):
        """判断模块是否为 LoadLock。"""
        return self.station_type.lower() == LOAD_LOCK_TYPE

    @property
    def occupied_count(self):
        return sum(slot.material is not None for slot in self.slots.values())

    @property
    def cleaning_until(self):
        return max((float(slot.busy_until) for slot in self.slots.values()
                    if slot.phase is SlotPhase.CLEANED), default=0.0)

    @property
    def ready_at(self):
        return max(self.door_busy_until, self.transfer_busy_until, self.environment_busy_until)



@dataclass(eq=False)
class LoadLockState(StationState):
    environment: str = ATMOSPHERE
    last_environment_transition_was_empty: bool = False
    environment_aliases: dict = field(default_factory=dict)
    environment_state_space: frozenset = frozenset()
    environment_transition_seconds: dict = field(default_factory=dict)
    environment_exemption_used: bool = False


@dataclass(eq=False)
class RobotState:
    name: str
    hands: dict = field(default_factory=dict)
    scope: set = field(default_factory=set)
    _position: str | None = None
    busy_until: float = 0.0
    can_swap: bool = False
    slot_station_options: dict = field(default_factory=dict)
    orientation_groups: tuple = ()
    Type: str = field(default="", init=False)
    State: int = field(default=0, init=False)
    ArmInfo: dict = field(default_factory=dict, init=False)
    Fields: dict = field(default_factory=dict, init=False)

    def reaches(self, slot, station):
        allowed = self.slot_station_options.get(slot)
        return not station or allowed is None or station in allowed

    def empty_hand(self, *stations, exclude=None):
        return next((slot for slot, material in sorted(self.hands.items()) if material is None
                     and slot != exclude and all(self.reaches(slot, station) for station in stations)), None)

    @property
    def position(self):
        """优先读取公司 ArmInfo 的共同指向。"""
        positions = {arm.get("SlotAtStation") for arm in self.ArmInfo.values()
                     if arm.get("IsEnable", True) and arm.get("SlotAtStation")}
        return next(iter(positions)) if len(positions) == 1 else self._position if not positions else None

    @position.setter
    def position(self, value):
        """转位后更新已启用 Arm 的实际指向。"""
        self._position = value
        for arm in self.ArmInfo.values():
            if arm.get("IsEnable", True):
                arm["SlotAtStation"] = value



class MachineState:
    """模块槽位持有实际物料；按 ID 的索引与物理位置在 place 中一起更新。"""

    def __init__(self):
        self.Materials = {}
        self.revision = 0
        self.CurrentTime = 0.0
        for name in TASK_FIELDS:
            setattr(self, name, [])
        self.RunningMoves, self.Fields = {}, {}
        self.stations, self.robots, self.robot_aliases = {}, {}, {}
        self.zero_duration_process_steps = set()
        self.process_steps_by_material_station = {}

    def located(self, material_id):
        material = self.Materials.get(material_id)
        if material is not None and (material.CurrentModuleName in self.robots
                                     or material.CurrentModuleName in self.stations):
            return material
        return None

    def at(self, module, slot):
        if robot := self.robots.get(module):
            return robot.hands.get(slot)
        station = self.stations.get(module)
        item = station.slots.get(slot) if station else None
        return item.material if item else None

    def _occupy(self, module, slot, material):
        if robot := self.robots.get(module):
            robot.hands[slot] = material
        else:
            self.stations[module].slots[slot].material = material

    def place(self, module, slot, material):
        """原子移动单片，换片调用方在写入前保存目的片。"""
        if module not in self.robots and slot not in self.stations[module].slots:
            raise KeyError((module, slot))
        prior = self.Materials.get(material.material_id) if material else None
        occupant = self.at(module, slot)
        if occupant is not None:
            del self.Materials[occupant.material_id]
        if material is not None:
            if prior is not None:
                self._occupy(prior.CurrentModuleName, prior.SlotID, None)
                if prior is not material:
                    missing = prior.Fields.keys() - material.Fields.keys()
                    material.Fields.update({key: deepcopy(prior.Fields[key]) for key in missing})
                    if material.StepID is None:
                        material.StepID = prior.StepID
                    material.NeedSchedule = prior.NeedSchedule
            material.CurrentModuleName, material.SlotID = module, slot
            self.Materials[material.material_id] = material
        self._occupy(module, slot, material)
        self.revision += 1

    def set_slot(self, station, slot_id, value):
        """替换整个槽位快照，保留其中明确给出的加工状态。"""
        if slot_id not in station.slots:
            station.slots[slot_id] = SlotState()
        self.place(station.name, slot_id, value.material)
        station.slots[slot_id] = value

    def index_positions(self):
        """拓扑投影完成后，按新物理位置重建索引。"""
        self.Materials.clear()
        def remember(name, slot, material):
            if material is not None:
                material.CurrentModuleName, material.SlotID = name, slot
                self.Materials[material.material_id] = material
        for station in self.stations.values():
            for index, slot in station.slots.items():
                remember(station.name, index, slot.material)
        for robot in self.robots.values():
            for hand, material in robot.hands.items():
                remember(robot.name, hand, material)


    @classmethod
    def from_sources(
        cls,
        task: Problem,
        init_data: "Optional[Mapping[str, Any] | MachineState]",
    ) -> "MachineState":
        """从公司初始化/update 快照与静态 ``Problem`` 构建整机状态。

        参数:
            task: 解析后的静态拓扑和任务首工序信息。
            init_data: 公司 init/update 字段、既有 MachineState 或 None，兼容一层 Info 外壳。

        返回:
            已填充站点、机器人、初始物料和机器人初始指向的整机状态。
        """
        if isinstance(init_data, cls):
            state = init_data.clone()
            # 重算 Problem 可能只含本轮新增/待排物料；已在机物料的路线证据
            # 仍需沿用上一代快照，不能在克隆后清空。
            state.include_process_steps(task)
            return state

        payload = _initial_payload(init_data)
        state = cls()
        station_configs = _mapping(payload.get("Stations"))
        robot_configs = _mapping(payload.get("Robots"))
        # 双腔任务只保留逻辑站；现场通知往往只有 LastItem，须从编译快照
        # 补回物理槽位容量，不能把 LA/LB 各自误建成默认单槽。
        dual_view = getattr(task, "dual_view", None) or {}
        for name, config in _mapping(dual_view.get("physical_stations")).items():
            station_configs[name] = {**config, **station_configs.get(name, {})}

        for station_name in getattr(task, "chambers", {}):
            station_configs.setdefault(str(station_name), {})
        for name, config in station_configs.items():
            task_station = getattr(task, "chambers", {}).get(str(name))
            station_type = str(config.get("Type") or getattr(task_station, "type", ""))
            slots = {slot: SlotState() for slot in _station_slots(config, task_station)}
            last_item = str(config.get("LastItem") or "")
            if station_type.lower() == LOAD_LOCK_TYPE:
                defaults = getattr(task_station, "environment_by_robot", {}) or {}
                aliases = {str(key).strip().upper(): str(side) for key, side in defaults.items() if key}
                transitions = list(pressure_transitions(config))
                configured = pressure_aliases(transitions)
                aliases.update(configured)
                state.stations[name] = LoadLockState(name, station_type, slots,
                    environment=_environment_from_last_item(last_item, aliases), environment_aliases=aliases,
                    environment_state_space=frozenset(configured), environment_transition_seconds=_environment_transition_seconds(config, transitions))
            else:
                state.stations[str(name)] = StationState(str(name), station_type, slots)

        task_robots = getattr(task, "robots", {})
        for name in dict.fromkeys((*robot_configs, *map(str, task_robots))):
            config, task_robot = robot_configs.get(name), task_robots.get(name)
            state.robots[name] = _robot_from_config(name, config, task_robot)
            if config is not None:
                state.robot_aliases[name] = name
                if alias := config.get("Name"):
                    state.robot_aliases[str(alias)] = name
        for name, robot in task_robots.items():
            state.robot_aliases.setdefault(str(name), str(name))
            if alias := getattr(robot, "name", ""):
                state.robot_aliases.setdefault(str(alias), str(name))

        # 路线可能把 LoadLock 的进/出方向映射到不同逻辑槽；即使接口 Capacity 仍为 1，
        # 状态机也必须补出 MoveList 实际会引用的槽位。
        for wafer in getattr(task, "wafers", []):
            for stage in getattr(wafer, "stages", []):
                station_name = str(getattr(stage, "chamber", "") or "")
                if station_name:
                    state.ensure_station(
                        station_name,
                        int(getattr(stage, "slot", 0) or 0) + ZERO_BASED_SLOT_OFFSET,
                    )

        state.include_process_steps(task)

        for material in _initial_materials(task, payload):
            station_name, slot_id = material.CurrentModuleName, material.SlotID
            if payload.get("Materials") and (material.material_id in state.Materials or state.at(station_name, slot_id)):
                raise ValueError("Materials 包含重复 ID 或重复模块槽位")
            if station_name in state.robots:
                robot = state.robots[station_name]
                if slot_id not in robot.hands:
                    raise ValueError(f"{station_name} 未启用手槽 {slot_id}")
                state.place(robot.name, slot_id, material)
            else:
                station = state.ensure_station(station_name, slot_id)
                state.set_slot(station, slot_id, SlotState(SlotPhase.COMPLETED, material))
        restore_update_fields(state, payload)
        return state

    def include_process_steps(self, task):
        """合并本代可能省略的零时长工艺证据，保留此前各代已经登记的路线。"""
        dual_view = getattr(task, "dual_view", None) or {}
        pair_members = dual_view.get("pair_members") or {}
        for wafer in getattr(task, "wafers", []):
            material_ids = pair_members.get(str(wafer.mat_id)) or [wafer.mat_id]
            for stage in getattr(wafer, "stages", []):
                if stage.stage_type != "process" or stage.dummy_owner:
                    continue
                step_id = str(stage.step_id)
                process_times = stage.process_time_by_chamber or {}
                for station_name in stage.stations:
                    station_name = str(station_name)
                    duration = float(process_times.get(station_name, stage.proc))
                    for material_id in material_ids:
                        material_key = str(material_id)
                        self.process_steps_by_material_station.setdefault((material_key, station_name), set()).add(step_id)
                        if math.isfinite(duration) and abs(duration) <= TIME_TOLERANCE:
                            self.zero_duration_process_steps.add((material_key, step_id, station_name))

    def ensure_station(self, name: str, slot_id: int) -> StationState:
        """返回站点并在初始数据遗漏时补建引用槽位。"""
        station = self.stations.get(name)
        if station is None:
            station = StationState(name, "", {slot_id: SlotState()})
            self.stations[name] = station
        station.slots.setdefault(slot_id, SlotState())
        return station

    def resolve_robot(self, raw_name: str) -> Optional[RobotState]:
        """通过 init data 名称别名查找机器人状态。"""
        return self.robots.get(self.robot_aliases.get(raw_name, raw_name))

    def clone(self, *, share_input_metadata: bool = False) -> "MachineState":
        """复制现场并隔离占用索引；只读前瞻可共享 Route、任务和通知等嵌套输入元数据。

        默认深拷贝全部字段。显式共享只用于不修改输入元数据的短时规划分支，
        物料位置、阶段、Fields 字典和所有可变资源日历仍为独立副本。
        """
        memo = {}
        if share_input_metadata:
            for item in self.Materials.values():
                memo[id(item.Fields)] = dict(item.Fields)
            for key in (*TASK_FIELDS, "Fields"):
                value = getattr(self, key)
                memo[id(value)] = value.copy()
        return deepcopy(self, memo)

    def to_update(self):
        """导出独立公司字段字典，扩展足以恢复物理状态但不替代 Machine 决策历史。"""
        value = deepcopy(self.Fields)
        value.update({name: deepcopy(getattr(self, name)) for name in TASK_FIELDS})
        value.update(CurrentTime=self.CurrentTime,
                     Materials=[self.Materials[key].to_update() for key in
                                sorted(self.Materials, key=lambda value: (type(value).__name__, str(value)))],
                     Stations={}, Robots={})
        for name, station in self.stations.items():
            row = deepcopy(station.Fields)
            row.update(Type=station.station_type, State=station.State, LastItem=station.LastItem,
                       TimeToAvailableOfSlot={0: station.ready_at, **{i: slot.busy_until for i, slot in station.slots.items()}})
            if station.PJobName or station.StateVariables or station.station_type.lower() in PROCESS_STATIONS:
                row.update(PJobName=station.PJobName, StateVariables=deepcopy(station.StateVariables))
            extension = {
                "DoorState": station.door.value,
                **{external: getattr(station, field) for external, field in _RESOURCE_TIMES},
                "SlotStates": {key: {"Phase": slot.phase.value, "BusyUntil": slot.busy_until,
                                     "BusyAction": slot.busy_action} for key, slot in station.slots.items()},
            }
            if isinstance(station, LoadLockState):
                extension.update(
                    Environment=station.environment,
                    LastEnvironmentTransitionWasEmpty=station.last_environment_transition_was_empty,
                    EnvironmentExemptionUsed=station.environment_exemption_used,
                    EnvironmentAliases=dict(station.environment_aliases),
                    EnvironmentStateSpace=sorted(station.environment_state_space),
                    EnvironmentTransitionSeconds=[{"From": source, "To": target, "Seconds": seconds}
                                                  for (source, target), seconds in station.environment_transition_seconds.items()],
                )
            row["StateExtensions"] = extension
            value["Stations"][name] = row
        for name, robot in self.robots.items():
            row = deepcopy(robot.Fields)
            row.update(Type=robot.Type, State=robot.State, TimeToAvailable=robot.busy_until,
                       ArmInfo=deepcopy(robot.ArmInfo))
            row["StateExtensions"] = {
                "Position": robot.position, "HandSlots": list(robot.hands),
                "Scope": sorted(robot.scope), "CanSwap": robot.can_swap,
                "SlotStationOptions": {key: sorted(options) for key, options in robot.slot_station_options.items()},
                "OrientationGroups": [sorted(group) for group in robot.orientation_groups],
            }
            value["Robots"][name] = row
        value["StateExtensions"] = {
            "Version": 1, "RunningMoves": deepcopy(self.RunningMoves),
            "RobotAliases": dict(self.robot_aliases),
            "ZeroDurationProcessSteps": sorted(self.zero_duration_process_steps),
            "ProcessStepsByMaterialStation": [
                {"MaterialID": material, "Station": station, "StepIDs": sorted(steps)}
                for (material, station), steps in self.process_steps_by_material_station.items()
            ],
        }
        return value

    def __eq__(self, other):
        """按状态内容比较，用于验证失败动作没有部分修改现场。"""
        if not isinstance(other, MachineState):
            return NotImplemented
        return self.to_update() == other.to_update()


def _initial_payload(init_data: Optional[Mapping[str, Any]]) -> Mapping[str, Any]:
    """拆开可选 ``Info`` 外壳，并兼容单元素的接口数组。"""
    if not isinstance(init_data, Mapping):
        return {}
    info = init_data.get("Info")
    if isinstance(info, Mapping):
        return info
    if isinstance(info, Sequence) and not isinstance(info, (str, bytes)):
        return info[0] if info and isinstance(info[0], Mapping) else {}
    return init_data


def _mapping(value: Any) -> Mapping[str, Mapping[str, Any]]:
    """把接口对象收敛为字符串键的配置映射。"""
    if not isinstance(value, Mapping):
        return {}
    return {
        str(name): config
        for name, config in value.items()
        if isinstance(config, Mapping)
    }


def _station_slots(config: Mapping[str, Any], task_station: Any) -> Set[int]:
    """从显式槽位、接口容量或任务容量解析一基槽位编号。"""
    raw_slots = config.get("Slots")
    if isinstance(raw_slots, Sequence) and not isinstance(raw_slots, (str, bytes)):
        slots = {int(value) for value in raw_slots if isinstance(value, int) and value >= DEFAULT_SLOT_ID}
        if slots:
            return slots
    capacity = config.get("Capacity")
    if not isinstance(capacity, int):
        capacity = int(getattr(task_station, "capacity", DEFAULT_SLOT_ID) or DEFAULT_SLOT_ID)
    return set(range(DEFAULT_SLOT_ID, max(capacity, DEFAULT_SLOT_ID) + ZERO_BASED_SLOT_OFFSET))


def _robot_from_config(
    name: str,
    config: Optional[Mapping[str, Any]],
    task_robot: Any = None,
) -> RobotState:
    """合并运行态手臂快照与解析后的静态能力，构造机器人初始状态。

    设备配置显式提供 ``Slot`` 时，以该字段作为最终可用手槽；只剩一个
    槽位的双臂硬件必须按单臂运行。未提供 ``Slot`` 时，占用上限取设备
    ``Capacity``：ArmInfo 已声明的槽位保留到该上限，不足则按编号补齐，
    超出则丢掉。公司 update 不含 Capacity 时使用 init 编译后的容量；
    明确的单槽配置仍优先，CanMultiTrans 不能增加容量。
    """
    task_only = config is None
    config = config or {}
    restored_slots = (config.get("StateExtensions") or {}).get("HandSlots")
    explicit_slots = (explicit_robot_slots(config) if restored_slots is None
                      else {int(slot) for slot in restored_slots})
    hands: Dict[int, Optional[MaterialState]] = {}
    scope: Set[str] = set()
    positions: Set[str] = set()
    slot_station_options: Dict[int, Set[str]] = {}
    orientation_groups: set[frozenset[str]] = set()
    for arm in _mapping(config.get("ArmInfo")).values():
        if arm.get("IsEnable") is False:
            continue
        hands.update(dict.fromkeys(int(slot) for slot in arm.get("SlotIDs") or ()
                                   if isinstance(slot, int) and slot >= 1 and (explicit_slots is None or slot in explicit_slots)))
        scope.update(str(station) for station in arm.get("AccessibleStations") or [] if station)
        if arm.get("SlotAtStation"):
            positions.add(str(arm["SlotAtStation"]))
        for group_slots in _mapping(arm.get("SlotsStationMap")).values():
            orientation = frozenset(
                str(entry["Key"]) for entries in group_slots.values()
                if isinstance(entries, list) for entry in entries
                if isinstance(entry, Mapping) and entry.get("Key")
            )
            if len(orientation) > 1:
                orientation_groups.add(orientation)
            for raw_slot in _mapping(group_slots):
                try:
                    slot_station_options.setdefault(int(raw_slot), set())
                except (TypeError, ValueError):
                    continue
    fallback = len(hands) or getattr(task_robot, "capacity", 1) or 1
    capacity = max(int(config.get("Capacity", fallback) or len(hands) or 1), 1)
    if explicit_slots is not None:
        hands = dict.fromkeys(sorted(explicit_slots))
    elif len(hands) > capacity:
        hands = dict.fromkeys(sorted(hands)[:capacity])
    else:
        for slot in range(1, capacity + 1):
            hands.setdefault(slot, None)
    scope.update(str(station) for station in getattr(task_robot, "scope", ()) if station)
    for slot, names in (getattr(task_robot, "slot_station_options", {}) or {}).items():
        slot_station_options.setdefault(int(slot), set()).update(map(str, names))
    if task_only:
        can_swap = bool(task_robot.can_swap and capacity >= 2)
    else:
        can_swap = (not getattr(task_robot, "disable_swap", False) and len(hands) >= 2
                    and (capacity >= 2 or bool(config.get("CanMultiTrans")) or bool(getattr(task_robot, "can_swap", False))))
    return RobotState(name, hands, scope, next(iter(positions)) if len(positions) == 1 else None,
                      can_swap=can_swap, slot_station_options=slot_station_options,
                      orientation_groups=tuple(sorted(orientation_groups, key=lambda group: tuple(sorted(group)))))


def _environment_transition_seconds(config, transitions):
    durations = {}
    candidates = [(config.get("PumpTime"), ATMOSPHERE, VACUUM), (config.get("VentTime"), VACUUM, ATMOSPHERE)]
    candidates.extend((row.get("Time"), source, target) for row, source, target in transitions)
    for raw, source, target in candidates:
        if raw is None or (source, target) in durations:
            continue
        try:
            seconds = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(seconds):
            durations[source, target] = seconds
    return durations


def _environment_from_last_item(
    last_item: str,
    environment_aliases: Optional[Mapping[str, str]] = None,
) -> str:
    """由 LoadLock 最近访问对象推断初始环境，缺失时默认大气。"""
    normalized = last_item.strip().upper()
    configured = (environment_aliases or {}).get(normalized)
    if configured in {ATMOSPHERE, VACUUM}:
        return configured
    return VACUUM if "VAC" in normalized or "VTR" in normalized else ATMOSPHERE


def environment_side_labels(aliases: Optional[Mapping[str, str]]) -> Tuple[str, str]:
    """由 LoadLock 的“标签→标准压力态”映射反推输出侧名称。

    ``PrePrepareTime`` 未声明任何标签时回退标准压力态 ``ATM/VAC``；每侧存在
    多个候选标签时按名称排序取第一个，保证输出确定性，且任一候选都在该
    LoadLock 的合法状态空间内。
    """
    aliases = aliases or {}
    def label(side):
        return min((str(key) for key, value in aliases.items() if str(value) == side), default=side)
    return label(ATMOSPHERE), label(VACUUM)


def normalize_environment(aliases: Optional[Mapping[str, str]], value: Any) -> str:
    """把 LastState/CurState 的配置标签或标准态归一化为 ATM/VAC。"""
    raw = str(value or "").strip().upper()
    if raw in {ATMOSPHERE, "ATR", "ATMROBOT"}:
        return ATMOSPHERE
    if raw in {VACUUM, "VTR", "VACROBOT"}:
        return VACUUM
    configured = (aliases or {}).get(raw)
    if configured in {ATMOSPHERE, VACUUM}:
        return configured
    if "VAC" in raw or "VTR" in raw:
        return VACUUM
    if "ATM" in raw or "ATR" in raw:
        return ATMOSPHERE
    return raw


def _initial_materials(task, payload):
    """有现场位置时使用设备物料，否则按路线首站装片。"""
    loaded = False
    for row in payload.get("Materials") or ():
        if isinstance(row, Mapping) and row.get("CurrentModuleName") and row.get("ID") is not None:
            material = MaterialState.from_update(row)
            material.CurrentModuleName = str(material.CurrentModuleName)
            if not isinstance(row.get("SlotID"), int):
                material.SlotID = DEFAULT_SLOT_ID
            yield material
            loaded = True
    if loaded:
        return
    for wafer in task.wafers:
        if wafer.stages and wafer.mat_id is not None and wafer.stages[0].chamber:
            first = wafer.stages[0]
            yield MaterialState(wafer.mat_id, str(wafer.pjob_name or ""), first.j, StepID=first.step_id,
                                CurrentModuleName=str(first.chamber), SlotID=int(first.slot or 0) + 1)


TASK_FIELDS = ("ProcessJobs", "ControlJobs", "ProcessRecipes", "MoveStates", "RemoveList")
STATION_CAPABILITY_FIELDS = {
    "Name", "Capacity", "Slots", "PickPrepareTime", "PlacePrepareTime",
    "PickCompleteTime", "PlaceCompleteTime", "PostCompleteTime", "PrePrepareTime",
    "PumpTime", "VentTime", "AlignmentTime", "IsAlignWithRobot",
}
ROBOT_CAPABILITY_FIELDS = {
    "Name", "Capacity", "Slot", "PickTime", "PlaceTime", "PrepTransTime",
    "ArmPointerPair", "CanMultiTrans",
}


def restore_update_fields(state, payload):
    """恢复公司动态字段和扩展；可用时间为绝对秒，槽号 0 表示模块整体。"""
    state.CurrentTime = float(payload.get("CurrentTime") or 0.0)
    for name in TASK_FIELDS:
        setattr(state, name, deepcopy(payload.get(name) or []))
    known = {*TASK_FIELDS, "Materials", "Stations", "Robots", "CurrentTime", "StateExtensions"}
    state.Fields = {key: deepcopy(value) for key, value in payload.items() if key not in known}
    for name, config in (payload.get("Stations") or {}).items():
        station = state.stations.get(name)
        if station is None:
            continue
        station.Fields = {key: deepcopy(value) for key, value in config.items()
                          if key not in STATION_CAPABILITY_FIELDS | {
                              "Type", "State", "ModuleState", "TimeToAvailableOfSlot",
                              "LastItem", "PJobName", "StateVariables", "StateExtensions"}}
        station.State = config.get("State", config.get("ModuleState", 0))
        station.LastItem = str(config.get("LastItem") or "")
        station.PJobName = str(config.get("PJobName") or "")
        station.StateVariables = deepcopy(config.get("StateVariables") or {})
        for raw_slot, raw_time in (config.get("TimeToAvailableOfSlot") or {}).items():
            slot_id, ready = int(raw_slot), float(raw_time)
            if slot_id == 0:
                station.door_busy_until = station.transfer_busy_until = station.environment_busy_until = ready
            else:
                station.slots.setdefault(slot_id, SlotState()).busy_until = ready
        extension = config.get("StateExtensions") or {}
        raw_door = extension.get("DoorState", config.get("DoorStatus"))
        if raw_door in (DoorState.OPEN, DoorState.CLOSED):
            station.door = DoorState(raw_door)
        for external, attr in _RESOURCE_TIMES:
            if external in extension:
                setattr(station, attr, float(extension[external]))
        for raw_slot, values in (extension.get("SlotStates") or {}).items():
            slot = station.slots.setdefault(int(raw_slot), SlotState())
            slot.phase = SlotPhase(values["Phase"])
            slot.sync_process(station)
            slot.busy_until = float(values.get("BusyUntil", slot.busy_until))
            slot.busy_action = values.get("BusyAction", "")
        if isinstance(station, LoadLockState):
            station.environment = extension.get("Environment", station.environment)
            station.last_environment_transition_was_empty = bool(extension.get("LastEnvironmentTransitionWasEmpty", False))
            station.environment_exemption_used = bool(extension.get("EnvironmentExemptionUsed", False))
            station.environment_aliases.update(extension.get("EnvironmentAliases") or {})
            station.environment_state_space = frozenset(extension.get("EnvironmentStateSpace", station.environment_state_space))
            for row in extension.get("EnvironmentTransitionSeconds") or []:
                station.environment_transition_seconds[(row["From"], row["To"])] = float(row["Seconds"])

    for name, config in (payload.get("Robots") or {}).items():
        robot = state.robots.get(name)
        if robot is None:
            continue
        robot.Type = config.get("Type", "")
        robot.State = config.get("State", config.get("ModuleState", 0))
        robot.ArmInfo = deepcopy(config.get("ArmInfo") or {})
        robot.busy_until = float(config.get("TimeToAvailable") or 0.0)
        robot.Fields = {key: deepcopy(value) for key, value in config.items()
                        if key not in ROBOT_CAPABILITY_FIELDS | {
                            "Type", "State", "ModuleState", "ArmInfo", "TimeToAvailable", "StateExtensions"}}
        extension = config.get("StateExtensions") or {}
        robot._position = extension.get("Position", robot.position)
        if "HandSlots" in extension:
            enabled = set(map(int, extension["HandSlots"]))
            for hand in set(robot.hands) - enabled:
                state.place(name, hand, None)
            robot.hands = {int(key): robot.hands.get(int(key)) for key in extension["HandSlots"]}
        if "Scope" in extension:
            robot.scope = set(extension["Scope"])
        robot.can_swap = bool(extension.get("CanSwap", robot.can_swap))
        if "SlotStationOptions" in extension:
            robot.slot_station_options = {int(key): set(value) for key, value in extension["SlotStationOptions"].items()}
        if "OrientationGroups" in extension:
            robot.orientation_groups = tuple(frozenset(group) for group in extension["OrientationGroups"])

    # 工艺阶段由明确的公司 ProcessingState 恢复；库存和 LoadLock 服务独立处理。
    for row in payload.get("Materials") or []:
        material = state.Materials.get(row.get("ID"))
        if material is None or "ProcessingState" not in row:
            continue
        station = state.stations.get(material.CurrentModuleName)
        if station is None or is_inventory_station(station) or isinstance(station, LoadLockState):
            continue
        ext = payload.get("Stations", {}).get(station.name, {}).get("StateExtensions") or {}
        restored = ext.get("SlotStates", {})
        processing = row["ProcessingState"]
        if material.SlotID not in restored and str(material.SlotID) not in restored:
            slot = station.slots[material.SlotID]
            slot.phase = SlotPhase.COMPLETED if processing in (PROCESSING_PROCESSED, "Processed") else SlotPhase.UNPROCESSED
        material.ProcessingState = processing

    extension = payload.get("StateExtensions") or {}
    state.RunningMoves = {int(key): deepcopy(value) for key, value in (extension.get("RunningMoves") or {}).items()}
    state.robot_aliases.update(extension.get("RobotAliases") or {})
    state.zero_duration_process_steps.update(tuple(row) for row in extension.get("ZeroDurationProcessSteps") or [])
    for row in extension.get("ProcessStepsByMaterialStation") or []:
        state.process_steps_by_material_station[(row["MaterialID"], row["Station"]) ] = set(row["StepIDs"])
