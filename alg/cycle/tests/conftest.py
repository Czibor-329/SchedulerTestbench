"""隔离源码回归：禁止平台导入，并把模板缓存写入测试临时目录。"""
import importlib.abc
import sys

import pytest


class RejectPlatformImports(importlib.abc.MetaPathFinder):
    """阻止原平台命名空间成为独立仓库的隐式运行依赖。"""

    def find_spec(self, fullname, path=None, target=None):
        """拒绝平台模块，其余导入由标准查找器处理。"""
        if fullname.split(".")[0] in {"app", "realtime_scheduler"}:
            raise AssertionError(f"独立算法不能导入平台模块：{fullname}")
        return None


sys.meta_path.insert(0, RejectPlatformImports())


@pytest.fixture(autouse=True)
def isolated_cycle_environment(tmp_path, monkeypatch):
    """每个测试使用独立缓存，并清除宿主覆盖配置，避免相互污染。"""
    monkeypatch.setenv("CT_CYCLE_TEMPLATE_DIR", str(tmp_path / "templates"))
    monkeypatch.delenv("CT_CYCLE_CONFIG", raising=False)
    monkeypatch.delenv("CT_SCHEDULER_ALGORITHM", raising=False)
