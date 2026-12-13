"""读取 Cycle 本地配置；每次排程热读取，不影响其它锁分工。

默认使用算法目录的 config/cycle.json。设置 CT_CYCLE_CONFIG 可让当前进程
使用另一份完整配置，便于对照实验与部署隔离。

压力批由锁分工固定，不接收配置。当前支持四个策略开关：

- ``cleanHandoffLoadLockOverlap``：实验开关，布尔值，默认关闭。开启后 PM
  清洁交接期间允许 VAC 提前执行后续 LoadLock 交换，与空腔清洁并行。
- ``cleaningServiceUnloadRefill``：布尔值，默认开启；比较共享双锁单槽并行
  空腔清洁卸/补服务的有限候选，关闭时可与原固定模板做公平对照。
- ``moveTemplateTable``：布尔值，默认开启；复用完整输入匹配的 Move 依赖表。
- ``dedicatedSequenceSearch``：布尔值，内置配置开启；单进单出两片批比较两类序列。
"""
from __future__ import annotations
import json
import os
from pathlib import Path


CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "cycle.json"

DEFAULTS = {"cleanHandoffLoadLockOverlap": False, "cleaningServiceUnloadRefill": True,
            "moveTemplateTable": True, "dedicatedSequenceSearch": False}


def read_options():
    """每次求解读取一次完整配置，缓存键与所有候选使用同一组值。"""
    override = os.environ.get("CT_CYCLE_CONFIG", "").strip()
    path = Path(override).expanduser() if override else CONFIG_PATH
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("cycle.json 必须是 JSON 对象")
    unknown = raw.keys() - DEFAULTS.keys()
    if unknown:
        raise ValueError(f"cycle.json 仅支持键 {', '.join(sorted(DEFAULTS))}，出现未知键：{', '.join(sorted(unknown))}")
    for key, value in raw.items():
        if not isinstance(value, bool):
            raise ValueError(f"{key} 必须是布尔值")
    return DEFAULTS | raw
