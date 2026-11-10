"""使用隔离 Git 仓库验证更新检查、快进和本地改动保护。"""
import subprocess

import pytest

from app.backend import update_service


def git(directory, *arguments):
    """在测试仓库执行 Git。"""
    return subprocess.run(["git", *arguments], cwd=directory, check=True, capture_output=True, text=True).stdout.strip()


def test_update_fast_forward_and_dirty_worktree(tmp_path, monkeypatch):
    """上游有提交时显示更新，脏工作区拒绝更新，清理后允许快进。"""
    source = tmp_path / "source"
    source.mkdir()
    git(source, "init")
    git(source, "config", "user.email", "test@example.com")
    git(source, "config", "user.name", "Test")
    (source / "file.txt").write_text("one", encoding="utf-8")
    git(source, "add", "file.txt")
    git(source, "commit", "-m", "initial")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", str(source), str(clone))
    monkeypatch.setattr(update_service, "ROOT", clone)
    update_service.check_for_updates()
    assert not update_service.update_status()["available"]
    (source / "file.txt").write_text("two", encoding="utf-8")
    git(source, "commit", "-am", "update")
    update_service.check_for_updates()
    assert update_service.update_status()["available"]
    (clone / "local.txt").write_text("local", encoding="utf-8")
    with pytest.raises(RuntimeError, match="未提交"):
        update_service.apply_update()
    (clone / "local.txt").unlink()
    update_service.apply_update()
    assert (clone / "file.txt").read_text(encoding="utf-8") == "two"
    assert not update_service.update_status()["available"]
