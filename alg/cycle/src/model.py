"""调度输入模型、动作时长与 Cycle 排程结果。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class Robot:
    name: str
    scope: List[str]
    capacity: int
    can_swap: bool
    pick_time: Dict[str, float] = field(default_factory=dict)
    place_time: Dict[str, float] = field(default_factory=dict)
    prep_trans_time: List[dict] = field(default_factory=list)
    transfer_time: Dict[Tuple[str, str, int], float] = field(default_factory=dict)
    disable_swap: bool = False
    # Robot 手槽 → 可访问站点；来自 ArmInfo.SlotsStationMap，缺项时退回 scope。
    slot_station_options: Dict[int, set[str]] = field(default_factory=dict)
    # 标准接口解析启用严格时序；内部手工模型保留旧测试的宽松默认。
    strict_timing: bool = False


@dataclass
class Chamber:
    name: str
    type: str                                 # 原始 Station.Type（如 LoadLock/ProcessChamber/heater）
    capacity: int
    # None = 未显式给定（LL 走路线推断的抽/充气时长）；区分缺省与 0 是等价性关键
    pump_time: Optional[float] = None
    vent_time: Optional[float] = None
    # 门动作时长（key: robot）
    pick_prepare_time: Dict[str, float] = field(default_factory=dict)
    place_prepare_time: Dict[str, float] = field(default_factory=dict)
    pick_complete_time: Dict[str, float] = field(default_factory=dict)
    place_complete_time: Dict[str, float] = field(default_factory=dict)
    # LoadLock 的 Robot/侧标签到标准压力态映射；必须按腔保存，因为同一 Robot
    # 在相邻 LoadLock 中可能分别位于抽气目标侧和抽气来源侧。
    environment_by_robot: Dict[str, str] = field(default_factory=dict)


@dataclass
class Stage:
    j: int
    chamber: str
    stage_type: str          # source/loadlock/process/sink/...
    proc: float              # 停留时长（process 加工 / loadlock pump 或 vent / 其余 0）
    in_robot: str            # 进站搬运手（""=源）
    out_robot: str           # 出站搬运手（""=汇）
    residency: float         # 驻留上限，<0 无
    ll_type: str = ""        # loadlock: "entry"(进站抽气) / "exit"(出站充气)
    slot: int = 0            # 多容量腔(heater/cooler)按 round-robin 分配的槽位(0-based)
    clean_time: float = 0.0  # wac 无片清洗时长（0=无）
    clean_trigger: int = 0   # wac 触发片数（每 N 片）
    clean_recipe: str = ""
    cands: List[str] = field(default_factory=list)  # 候选腔（loadlock 放开 round-robin 时由 MILP 选）
    step_id: int = -1        # 标准接口原始 StepID；不能用内部 j 代替
    qtime: float = -1.0      # 当前加工完成到下一加工开始的 Q-time 上限
    process_recipe: str = ""
    process_recipe_by_chamber: Dict[str, str] = field(default_factory=dict)
    process_time_by_chamber: Dict[str, float] = field(default_factory=dict)
    residency_by_chamber: Dict[str, float] = field(default_factory=dict)
    qtime_by_chamber: Dict[str, float] = field(default_factory=dict)
    slot_options_by_chamber: Dict[str, Tuple[int, ...]] = field(default_factory=dict)
    move_time_offsets: Dict[int, float] = field(default_factory=dict)
    # WAC 条件中的原始 CleanTask.TaskName。放在默认字段末尾，避免改变旧的
    # 程序化 Stage 构造参数位置。
    clean_task: str = ""
    # 复合 Dummy Route 中，本次有载清洁具体服务的产品 PJob。普通产品阶段为空；
    # 同一物理 Dummy 可在不同 process stage 分别服务不同 PJob。
    dummy_owner: str = ""
    # 重算裁剪为 source 的已加工 PM 仍需履行出片后的清洁义务。
    completed_process: bool = False
    # 编译器的产品内 Dummy 供片序号；零表示程序化输入未指定。
    dummy_visit_order: int = 0

    def __post_init__(self) -> None:
        """旧的程序化 Stage 未传原始 StepID 时继续使用内部阶段号。"""
        if self.step_id < 0:
            self.step_id = int(self.j)

    @property
    def stations(self):
        """本工序可访问的站点，未配置候选时使用固定腔。"""
        return self.cands or [self.chamber]

    def accepts(self, station):
        return self.chamber == station or station in (self.cands or ())

    def select_chamber(self, chamber: str) -> None:
        """选定候选模块，并同步该 Visit 专属的时长、约束与配方。"""
        selected = str(chamber)
        self.chamber = selected
        for name in ("process_time", "residency", "qtime", "process_recipe"):
            values = getattr(self, f"{name}_by_chamber")
            if selected in values:
                field = "proc" if name == "process_time" else name
                convert = str if name == "process_recipe" else float
                setattr(self, field, convert(values[selected]))


@dataclass
class Wafer:
    wid: int                 # 全局唯一序号（= 加工/发片优先序）
    mat_id: int
    route_name: str
    route_rank: int          # 同 route 内第几片（0-based），供 round-robin / FIFO
    stages: List[Stage]
    transports: List[str]    # hop -> robot，长度 = len(stages)-1
    pjob_name: str = ""
    pjob_priority: int = 1
    cjob_id: str = ""
    cjob_job_type: int = 0
    cjob_priority: int = 1
    task_mode: int = 0
    already_released: bool = False
    resume_stage_index: int = 0
    dispatch_after: tuple[str, ...] = ()
    # 每个 station hop 对应的标准 Route 机械手 StepID。内部 ``stages`` 会
    # 折叠掉 ATR/VTR 等 transport step，因此必须单独保留，导出 Pick/Swap
    # 时不能用压缩后的 stage 下标冒充标准接口 StepID。
    transport_step_ids: List[int] = field(default_factory=list)
    # 忽略首尾 LP 和生成名称后的原始任务内容，供整盒发片比较，跨重算保留。
    dispatch_task_signature: str = ""
    # Cycle 已规划的首个并行节点选腔；未发片的旧任务也须跨补片保留轮转锚点。
    cycle_parallel_chamber: str = ""

    def transport_step(self, index):
        return int(self.transport_step_ids[index]) if 0 <= index < len(self.transport_step_ids) else None

    @property
    def process_stages(self):
        return [stage for stage in self.stages if stage.stage_type == "process"]

    @property
    def is_dummy(self):
        return any(stage.dummy_owner for stage in self.stages)


@dataclass
class CleanSpec:
    visits: List[str]                        # PM 列表
    time: float
    recipe: str = ""
    task: str = ""
    pjob_name: str = ""                     # 所属产品 PJob；空值兼容旧的全局规格


@dataclass
class RuntimeAvailability:
    """实时重算相对排程起点的资源与物料最早可用时间。

    时间均为相对秒数。站点字段描述共享门、取放和环境资源；槽位字段保留
    多槽设备的独立占用；Robot 字段用于限制首个搬运；物料字段用于限制
    投影状态在未来才生效的在机晶圆。
    """

    station_ready: Dict[str, float] = field(default_factory=dict)
    slot_ready: Dict[Tuple[str, int], float] = field(default_factory=dict)
    robot_ready: Dict[str, float] = field(default_factory=dict)
    robot_positions: Dict[str, str] = field(default_factory=dict)
    material_ready: Dict[int, float] = field(default_factory=dict)


@dataclass
class Problem:
    chambers: Dict[str, Chamber]
    robots: Dict[str, Robot]
    wafers: List[Wafer]              # 已展开（取代 _expand）
    pre_clean: List[CleanSpec] = field(default_factory=list)   # 每 PM 前清洗
    post_clean: List[CleanSpec] = field(default_factory=list)  # 每 PM 后清洗
    # dummy-wac：dummy 清洁片跑完后、所属 job 首片真实晶圆前，在该 PM 追加一次无片 wac（time=empty_duration）。
    # dummy 清洁本身已作为合成 dummy 晶圆编码在 wafers 里；periodic wac 编码在 wafer.stages 的 clean_* 字段。
    dummy_wac: List[CleanSpec] = field(default_factory=list)
    # PreDummyClean/DummyClean 覆盖的 PM 集（带片清洁，不产生空腔 CleanSpec）。
    # 产品晶圆必须先进入这些 PM 才能“用上”对应清洁，因此有该配置的工艺 stage
    # 必须沿编译期分配的腔室执行，不能动态改派到未清洁的并行腔室。
    dummy_clean: List[CleanSpec] = field(default_factory=list)
    # dummy 清洁 pjob 名 → 首段所属产品 pjob 名，保留作任务识别和旧状态兼容；
    # 精确的跨 PJob 复用归属记录在各 Stage.dummy_owner。
    dummy_owner: Dict[str, str] = field(default_factory=dict)
    # 标准输出按 Dummy MatID 返回其关联产品任务和合成 Route；解析期生成，
    # 调度期只透传，不能在 infer 输出层丢弃。
    dummy_return_info: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    # 实时重算专用的相对资源释放下界；首排保持 None，不影响离线调度口径。
    runtime_availability: Optional[RuntimeAvailability] = None
    # 双腔设备的逻辑对片视图。求解器只读取上面的逻辑拓扑；MoveList 导出器用
    # 这里保留的物理拓扑、晶圆配对和槽位映射还原真实动作。
    dual_view: Optional[Dict[str, Any]] = None
    # 标准接口 ModuleState；Alarm/Maintain 会在解析期从 Route 候选中剔除。
    module_states: Dict[str, int] = field(default_factory=dict)
    # 标准快照的 ProcessCount 是最近 PJob 的投影；单腔必须结合归属恢复。
    initial_process_visits: Dict[str, int] = field(default_factory=dict)
    initial_process_visit_owners: Dict[str, List[str]] = field(default_factory=dict)
    # 首代会话的单腔计数基线；后续历史从该基线重放，避免丢失非零初值。
    initial_process_counter_baseline: Optional[Dict[Tuple[str, str], int]] = None
    # 实时重算累计已提交的加工及清洁动作；不包含旧计划中被取消的未来动作。
    # 新建或复用 Machine 都从同一历史恢复 PJob 清洁与 WAC 独立计数。
    initial_committed_process_moves: List[Dict[str, Any]] = field(default_factory=list)


class Durations:
    """从 Problem 取动作时长（含开关门）。原 milp._Timing。"""
    def __init__(self, problem: Problem):
        self.robots = problem.robots
        self.chambers = problem.chambers
        # 大气手 = scope 里含 loadport 类站点的手
        self.atm_robots = {name for name, robot in self.robots.items()
                           if any(str(self.chambers[s].type).lower() == "loadport"
                                  for s in robot.scope if s in self.chambers)}

    def _robot(self, name):
        robot = self.robots.get(name)
        if robot is None:
            raise ValueError(f"未知 Robot: {name}")
        return robot

    def handling(self, robot, station, *, pick):
        rb = self._robot(robot)
        times = rb.pick_time if pick else rb.place_time
        if rb.strict_timing and station not in times:
            field = "PickTime" if pick else "PlaceTime"
            raise ValueError(f"Robot {robot} 缺少 {field}[{station}]")
        return float(times.get(station, 0.0))

    # 门动作（仅占站点，validator: MoveType 6/7；与机器手行程/加工可并行）




    def door(self, robot, station, field):
        chamber = self.chambers.get(station)
        return float(getattr(chamber, field).get(robot, 0)) if chamber else 0.0

    # 占用窗口口径（含门）：pick=开门+pick+关门，place=开门+place+关门
    def pick(self, robot: str, c: str) -> float:
        return self.door(robot, c, "pick_prepare_time") + self.handling(robot, c, pick=True) + self.door(robot, c, "pick_complete_time")

    def place(self, robot: str, c: str) -> float:
        return self.door(robot, c, "place_prepare_time") + self.handling(robot, c, pick=False) + self.door(robot, c, "place_complete_time")

    def move(
        self,
        robot: str,
        source: Optional[str] = None,
        destination: Optional[str] = None,
        trans_type: Optional[int] = None,
    ) -> float:
        """按四元组精确读取搬运时长；省略路径仅兼容旧分析调用。"""
        rb = self._robot(robot)
        if source is not None and destination is not None and trans_type is not None:
            normalized_type = int(trans_type)
            if normalized_type not in {0, 1}:
                raise ValueError(f"TransType 只能是 0/1: {trans_type}")
            key = (str(source), str(destination), normalized_type)
            if key in rb.transfer_time:
                return float(rb.transfer_time[key])
            if rb.strict_timing:
                raise ValueError(f"Robot {robot} 缺少 PrepTransTime 四元组 ({source}, {destination}, {normalized_type})")
        return float(rb.prep_trans_time[0].get("Time", 0.0)) if rb.prep_trans_time else 0.0



@dataclass
class SolveResult:
    """保存工期、工序时间和最终 MoveList；缓存结果可以不持有 Machine。"""

    status: int
    makespan: float
    schedule: Dict[int, List[Tuple[str, str, float, float]]] = field(default_factory=dict)
    runtime: float = 0.0
    machine_moves: Optional[List[Dict[str, Any]]] = None
    feasible: bool = True
    machine: Optional[Any] = None
