"""动作协议、MoveType 常量与字段读写工具。"""
from __future__ import annotations
import math
from collections import defaultdict
from heapq import heappush, heappop
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping, Optional, Sequence, Tuple, List


TIME_TOLERANCE = 1e-6
MAX_ALGORITHM_PRESSURE_TRANSITION_WAFERS = 2
FIRST_SLOT_ID = 1
RELATED_ACTION_PLACE = 0
RELATED_ACTION_PICK = 1
RELATED_ACTION_SWAP = 2
RELATED_ROBOT_ATMOSPHERE = 0
RELATED_ROBOT_VACUUM = 1
MAXIMUM_DECISIONS = 1_000_000


def _freeze_move(move: Mapping[str, Any]) -> Mapping[str, Any]:
    """冻结协议 Move 的浅层标量/列表结构。

    Machine 生成的 Move 字段只包含不可变标量和单层标量列表。针对这一稳定
    协议形状直接转换，比为每个标量递归执行通用冻结分派更省时。
    """
    return MappingProxyType({
        key: tuple(value) if isinstance(value, list) else value
        for key, value in move.items()
    })


def _copy_move(move: Mapping[str, Any]) -> dict:
    """复制协议 Move 的浅层标量/列表结构。"""
    return {
        key: list(value) if isinstance(value, (list, tuple)) else value
        for key, value in move.items()
    }


def _delay_moves(moves: Sequence[dict], delay: float) -> None:
    """把一组尚未提交的 Move 整体右移，保持内部间隔和结束顺序不变。"""
    if delay <= TIME_TOLERANCE:
        return
    for move in moves:
        move["StartTime"] = float(move["StartTime"]) + delay
        move["EndTime"] = float(move["EndTime"]) + delay


@dataclass(frozen=True)
class RobotAction:
    """用于生成原子候选和提交放片或换片的内部搬运预案。

    ``earliest_start`` 是不考虑目标端等待的逻辑使能时间，供策略判断候选；
    ``move_preview`` 可在不改变完成时刻的前提下采用更晚的 JIT 物理起点。
    """

    action_id: str
    kind: str
    robot: str
    material_ids: Tuple[Any, ...]
    source_station: Optional[str]
    source_slot: Optional[int]
    destination_station: str
    destination_slot: int
    robot_slots: Tuple[int, ...]
    earliest_start: float
    finish_time: float
    move_preview: Tuple[Mapping[str, Any], ...]
    wafer_id: int
    stage_index: int
    actor: str = ""
    # Place/Swap 共用策略动作名；提交时仍须区分停片、跨槽交换和清洁换片。
    transfer_kind: str = ""
    pick_preview_range: Optional[Tuple[int, int]] = None


class MachineDeadlockError(RuntimeError):
    """携带死锁前部分计划和结构化现场的 Machine 终止异常。"""

    def __init__(
        self,
        message: str,
        *,
        code: str = "DEADLOCK.NO_EXECUTABLE_ACTION",
        category: str = "no-executable-action",
        partial_moves: Sequence[Mapping[str, Any]] = (),
        diagnostic: Optional[Mapping[str, Any]] = None,
    ) -> None:
        """保存稳定分类、可回放 Move 前缀和紧凑现场诊断。"""
        super().__init__(message)
        self.code = str(code)
        self.category = str(category)
        self.partial_moves = tuple(_copy_move(move) for move in partial_moves)
        self.diagnostic = dict(diagnostic or {})

    def feedback(self) -> str:
        """按公司标准生成与 MLP 一致的失败 ``Feedback`` 字符串。"""
        return f"调度失败: {self}"


PICK_MOVE = 0
MULTI_PICK_MOVE = 2
PLACE_MOVE = 1
SWAP_MOVE = 4
PRE_TRANS_MOVE = 5
PREPARE_MOVE = 6
COMPLETE_MOVE = 7
PROCESS_MOVE = 9
PRE_PREPARE_MOVE = 10
MIN_SLOT_ID = 1


def as_list(move: dict, key: str) -> list:
    """把 MoveList 字段读取为列表；字段缺失或类型不对时返回空列表。"""
    value = move.get(key)
    return value if isinstance(value, list) else []


def first(move: dict, key: str) -> Optional[object]:
    """返回列表型 MoveList 字段的第一个值。"""
    values = as_list(move, key)
    return values[0] if values else None


def num(value: object) -> Optional[float]:
    """把有限数字转换成 ``float``，供时间线排序使用。"""
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return float(value)
    return None


def station_name(move: dict) -> str:
    """返回站点侧动作携带的站点或模块名称。"""
    return str(move.get("Station") or move.get("ModuleName") or "")


def sort_key(move: dict) -> Tuple[float, int, float]:
    """按开始时刻、MoveID、结束时刻稳定排序。"""
    mid = move.get("MoveID")
    return num(move.get("StartTime")) or 0.0, mid if isinstance(mid, int) else 0, num(move.get("EndTime")) or 0.0




def cleaning_fields(station, slot, recipe, task, owner):
    """独立清洁和换片内嵌清洁使用同一空腔 ProcessMove 协议。"""
    return dict(ModuleName=station, Station=station, SlotList=[slot], MatIDList=[],
                PJobName=[owner] if owner else [], RecipeName=recipe, ProcessRecipe=recipe,
                CleanRecipe=recipe, CleanTaskName=task, IsLastCleanTaskMove=True)


def assign_move_dependencies(moves: List[dict]) -> List[dict]:
    """为每个资源选择已结束动作中最近的前驱，同时结束时取最大的 MoveID。"""
    def order(move):
        return (float(move.get("StartTime") or 0), float(move.get("EndTime") or 0),
                int(move.get("MoveID") or 0))

    pending = defaultdict(list)
    completed = {}
    for sequence, move in enumerate(sorted(moves, key=order)):
        start, end, move_id = order(move)
        keys = {("module", str(move["ModuleName"]))} if move.get("ModuleName") else set()
        for field in ("StationList", "SrcStationList", "DestStationList"):
            keys.update(("station", str(name)) for name in move.get(field) or ())
        for field in ("MatIDList", "RecvMatList", "SendMatList"):
            keys.update(("material", str(mid)) for mid in move.get(field) or ())

        predecessors = set()
        for key in keys:
            queue = pending[key]
            while queue and queue[0][0] <= start + TIME_TOLERANCE:
                event = heappop(queue)
                if key not in completed or event[:3] >= completed[key][:3]:
                    completed[key] = event
            if key in completed:
                predecessors.add(int(completed[key][3]["MoveID"]))
            heappush(queue, (end, move_id, sequence, move))
        move["PreMoveID"] = sorted(predecessors)
    return moves
