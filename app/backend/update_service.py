"""检查 Git 上游并以快进方式更新本地平台，不覆盖工作区改动。"""
from __future__ import annotations

import os
import subprocess
import threading
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_lock = threading.Lock()
_INSTANCE = uuid.uuid4().hex
_state = {"available": False, "checking": True, "error": ""}


def _git(*args: str) -> str:
    """在平台仓库执行非交互 Git 命令并返回标准输出。"""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    result = subprocess.run(["git", *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Git 命令失败")
    return result.stdout.strip()


def check_for_updates() -> None:
    """后台获取当前分支的上游并记录是否存在未包含的提交。"""
    global _state
    try:
        upstream = _git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
        remote = _git("config", "--get", "branch." + _git("branch", "--show-current") + ".remote")
        if remote == ".":
            raise RuntimeError("上游不是远程仓库")
        _git("fetch", "--quiet", remote)
        count = int(_git("rev-list", "--count", "HEAD.." + upstream))
        state = {"available": count > 0, "checking": False, "error": ""}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        state = {"available": False, "checking": False, "error": str(error)}
    with _lock:
        _state = state


def update_status() -> dict:
    """返回最近一次更新检查的快照。"""
    with _lock:
        return {**_state, "instance": _INSTANCE}


def apply_update() -> None:
    """确认仓库干净且上游可快进后更新；失败时保留当前服务。"""
    with _lock:
        if not _state["available"]:
            raise RuntimeError("当前没有可用更新")
        if _git("status", "--porcelain", "--untracked-files=normal"):
            raise RuntimeError("工作区存在未提交的改动，请先处理后再更新")
        upstream = _git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
        target = _git("rev-parse", upstream)
        _git("merge-base", "--is-ancestor", "HEAD", target)
        _git("merge", "--ff-only", target)
        _state["available"] = False
