"""调度 API 和设备实时会话。"""

from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from typing import Any, Dict, Iterator, Optional

from src.runtime.session import RealtimeRescheduler


JsonObject = Dict[str, Any]
_SESSION_LOCK = threading.RLock()
_TOPOLOGY: Optional[JsonObject] = None
_RUNTIME: Optional[RealtimeRescheduler] = None
_PENDING_MOVE_STATES: list[dict] = []


@contextmanager
def session() -> Iterator[None]:
    """独占全局标准算法会话，供并发服务完整执行一次多轮计划。"""
    with _SESSION_LOCK:
        yield


def init(topo_data: str) -> None:
    """解析并保存设备拓扑，同时清空上一次实时调度会话"""
    global _TOPOLOGY, _RUNTIME
    topology = dict(json.JSONDecoder().raw_decode(topo_data.lstrip("\ufeff \t\r\n"))[0])
    with _SESSION_LOCK:
        _TOPOLOGY = topology
        _RUNTIME = None
        _PENDING_MOVE_STATES.clear()


def update(tool_json: str) -> str:
    """首次创建计划；后续应用执行通知并合入新增任务续排。"""
    global _RUNTIME
    payload = dict(json.JSONDecoder().raw_decode(tool_json.lstrip("\ufeff \t\r\n"))[0])

    with _SESSION_LOCK:
        if _PENDING_MOVE_STATES:
            payload["MoveStates"] = [*_PENDING_MOVE_STATES, *(payload.get("MoveStates") or [])]
            _PENDING_MOVE_STATES.clear()

        if _RUNTIME is None:
            _RUNTIME = RealtimeRescheduler(_TOPOLOGY)
        _RUNTIME.start_schedule(payload)
        output = _RUNTIME.standard_output()
        return json.dumps(output, ensure_ascii=False, separators=(",", ":"))


def updateMovestate(tool_json: str) -> None:
    """暂存执行通知，供下一次 update 使用"""
    payload = dict(json.JSONDecoder().raw_decode(tool_json.lstrip("\ufeff \t\r\n"))[0])
    with _SESSION_LOCK:
        _PENDING_MOVE_STATES.extend(payload["Items"])
