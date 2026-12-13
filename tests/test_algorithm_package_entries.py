"""标准算法包的目录发现、入口优先级和会话隔离。"""

import sys

from app.backend.algorithms import interface


def test_package_entry_priority_and_session_isolation(tmp_path, monkeypatch):
    """并存的入口按旧布局优先，切换同名 src 包时不能沿用上一设备。"""
    monkeypatch.setattr(interface, "ALGORITHM_ROOT", tmp_path)
    layouts = [
        "CT/infer/scheduler.py",
        "infer/scheduler.py",
        "src/infer/scheduler.py",
        "src/api.py",
    ]
    for index in range(len(layouts)):
        root = tmp_path / f"package{index}"
        for layout in layouts[index:]:
            path = root / layout
            path.parent.mkdir(parents=True, exist_ok=True)
            (root / layout.split("/")[0] / "__init__.py").touch()
            path.write_text(
                "import json\n"
                "def init(data):\n"
                "    global device\n"
                "    device = json.loads(data)['id']\n"
                "def update(data):\n"
                f"    return json.dumps(dict(device=device, entry={layout!r}))\n",
                encoding="utf-8",
            )

    # 内置 Cycle 单独展示，旧布局的二级包也不能成为额外的候选。
    for directory in ("cycle", "other_alg/nested"):
        entry = tmp_path / directory / "src/api.py"
        entry.parent.mkdir(parents=True)
        entry.touch()
    packages = interface.discover_other_algorithms()
    assert [item["entry"] for item in packages] == layouts
    monkeypatch.syspath_prepend(str(tmp_path / "package3"))
    original_path = sys.path.copy()
    original_src = sys.modules.get("src")
    for index in (3, 2, 1, 0, 3):
        with interface.session(packages[index]["id"]):
            interface.init({"id": index})
            assert interface.update({}) == {"device": index, "entry": layouts[index]}
        assert sys.modules.get("src") is original_src
        assert sys.path == original_path
