"""在隔离进程中运行平台、算法和前端测试套件。

父仓库与 ``alg/`` 下各算法包都包含顶层 ``tests`` 包，不能交给同一个 pytest
进程收集。本入口保持各自工作目录和导入路径，并在临时目录编译前端测试入口，
避免测试依赖仓库中可能过期的构建产物。
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Sequence


ROOT = Path(__file__).resolve().parents[1]
ALGORITHM_ROOT = ROOT / "alg"
DEFAULT_ALGORITHM = "search-tree"
FRONTEND_ROOT = ROOT / "app" / "frontend"
DEFAULT_SUITES = ("platform", "algorithm", "frontend")
AVAILABLE_SUITES = (*DEFAULT_SUITES, "solo25")


def _run(command: Sequence[str], *, cwd: Path, environment: dict[str, str] | None = None) -> int:
    """运行一个测试子进程并原样返回退出码。"""
    print(f"\n=== {cwd.name}: {' '.join(command)} ===", flush=True)
    completed = subprocess.run(
        list(command),
        cwd=cwd,
        env=environment,
        check=False,
    )
    return int(completed.returncode)


def _python_environment(*paths: Path) -> dict[str, str]:
    """构造显式 Python 导入路径，不污染调用进程的模块缓存。"""
    environment = os.environ.copy()
    existing = environment.get("PYTHONPATH", "")
    entries = [str(path) for path in paths]
    if existing:
        entries.append(existing)
    environment["PYTHONPATH"] = os.pathsep.join(entries)
    environment["PYTHONUTF8"] = "1"
    return environment


def _run_pytest(
    suite_root: Path,
    *,
    collect_only: bool,
    fail_fast: bool,
    extra_arguments: Sequence[str],
) -> int:
    """在指定仓库根目录运行该仓库自己的 pytest 套件。"""
    command = [sys.executable, "-m", "pytest", "tests", "-q"]
    if collect_only:
        command.append("--collect-only")
    if fail_fast:
        command.append("-x")
    command.extend(extra_arguments)
    import_paths = [suite_root]
    if suite_root == ALGORITHM_ROOT / "Solo25":
        # Solo25 复用独立的 Cycle 引擎，保持与搜索子进程相同的导入顺序。
        import_paths.append(Path(os.environ.get("CT_SOLO25_ENGINE_ROOT", ALGORITHM_ROOT / "cycle")).resolve())
    if suite_root != ROOT:
        import_paths.append(ROOT)
    return _run(command, cwd=suite_root, environment=_python_environment(*import_paths))


def _run_frontend(*, fail_fast: bool) -> int:
    """检查 TypeScript，并从当前源码临时生成 Node 测试模块后运行测试。"""
    check_result = _run(["npm.cmd", "run", "check"], cwd=FRONTEND_ROOT)
    if check_result:
        return check_result

    esbuild = FRONTEND_ROOT / "node_modules" / ".bin" / "esbuild.cmd"
    if not esbuild.is_file():
        print("前端依赖缺失，请先在 app/frontend 运行 npm install。")
        return 2
    with tempfile.TemporaryDirectory(prefix="ct-frontend-tests-") as directory:
        build_root = Path(directory)
        workspace_output = build_root / "workspace_visualizer_logic.js"
        route_output = build_root / "route_editor_logic.js"
        gantt_output = build_root / "gantt_execution_compare.js"
        gantt_semantics_output = build_root / "gantt_move_semantics.js"
        run_workspace_output = build_root / "run_workspace.js"
        result_card_run_queue_output = build_root / "result_card_run_queue.js"
        result_table_output = build_root / "result_table.js"
        gantt_toolbar_output = build_root / "gantt_toolbar.js"
        theory_capacity_output = build_root / "theory_capacity.js"
        clean_idle_time_output = build_root / "clean_idle_time.js"
        entries = (
            (FRONTEND_ROOT / "src" / "clean_idle_time.ts", clean_idle_time_output),
            (FRONTEND_ROOT / "src" / "workspace_visualizer_test_entry.ts", workspace_output),
            (FRONTEND_ROOT / "src" / "route_editor_logic.ts", route_output),
            (FRONTEND_ROOT / "src" / "gantt_execution_compare.ts", gantt_output),
            (FRONTEND_ROOT / "src" / "gantt_move_semantics.ts", gantt_semantics_output),
            (FRONTEND_ROOT / "src" / "run_workspace_test_entry.ts", run_workspace_output),
            (
                FRONTEND_ROOT / "src" / "result_card_run_queue_test_entry.ts",
                result_card_run_queue_output,
            ),
            (FRONTEND_ROOT / "src" / "result_table.ts", result_table_output),
            (
                FRONTEND_ROOT / "src" / "gantt_toolbar_test_entry.ts",
                gantt_toolbar_output,
            ),
            (
                FRONTEND_ROOT / "src" / "theory_capacity_test_entry.ts",
                theory_capacity_output,
            ),
        )
        for source, destination in entries:
            result = _run(
                [
                    str(esbuild),
                    str(source),
                    "--bundle",
                    "--format=cjs",
                    "--platform=node",
                    "--target=node18",
                    f"--outfile={destination}",
                ],
                cwd=FRONTEND_ROOT,
            )
            if result:
                return result

        environment = os.environ.copy()
        environment["CT_WORKSPACE_VISUALIZER_TEST_BUILD"] = str(workspace_output)
        environment["CT_CLEAN_IDLE_TIME_TEST_BUILD"] = str(clean_idle_time_output)
        environment["CT_ROUTE_EDITOR_TEST_BUILD"] = str(route_output)
        environment["CT_GANTT_COMPARE_TEST_BUILD"] = str(gantt_output)
        environment["CT_GANTT_SEMANTICS_TEST_BUILD"] = str(gantt_semantics_output)
        environment["CT_RUN_WORKSPACE_TEST_BUILD"] = str(run_workspace_output)
        environment["CT_RESULT_CARD_RUN_QUEUE_TEST_BUILD"] = str(
            result_card_run_queue_output
        )
        environment["CT_RESULT_TABLE_TEST_BUILD"] = str(result_table_output)
        environment["CT_GANTT_TOOLBAR_TEST_BUILD"] = str(gantt_toolbar_output)
        environment["CT_THEORY_CAPACITY_TEST_BUILD"] = str(theory_capacity_output)
        command = [
            "node",
            "--test",
            *[str(path) for path in sorted((ROOT / "tests").glob("frontend_*.test.js"))],
        ]
        if fail_fast:
            print("Node 测试运行器不提供可靠的 fail-fast；前端套件仍完整执行。")
        return _run(command, cwd=ROOT, environment=environment)


def main(argv: Sequence[str] | None = None) -> int:
    """解析套件选择，依次运行并汇总所有非零退出码。"""
    parser = argparse.ArgumentParser(description="运行隔离的 CT 调度测试套件")
    parser.add_argument(
        "--suite",
        action="append",
        choices=AVAILABLE_SUITES,
        help="只运行指定套件；可重复传入，默认运行全部",
    )
    parser.add_argument("--algorithm", help="指定 alg 下带 tests 的一级目录，默认 search-tree")
    parser.add_argument("--collect-only", action="store_true", help="仅收集 Python 测试")
    parser.add_argument("--fail-fast", action="store_true", help="每个套件首个失败后停止")
    parser.add_argument(
        "pytest_arguments",
        nargs=argparse.REMAINDER,
        help="传给 pytest 的附加参数，放在 -- 之后",
    )
    arguments = parser.parse_args(argv)
    suites = tuple(arguments.suite or (("algorithm",) if arguments.algorithm else DEFAULT_SUITES))
    if arguments.algorithm and "algorithm" not in suites:
        parser.error("--algorithm 只能用于 algorithm 套件")
    extra_arguments = list(arguments.pytest_arguments)
    if extra_arguments[:1] == ["--"]:
        extra_arguments = extra_arguments[1:]

    results: list[tuple[str, int]] = []
    for suite in suites:
        if suite != "frontend":
            suite_root = ROOT
            if suite in ("algorithm", "solo25"):
                name = "Solo25" if suite == "solo25" else arguments.algorithm or DEFAULT_ALGORITHM
                # 仅接收真实一级目录名，避免把其它路径传给 pytest。
                if not ALGORITHM_ROOT.is_dir() or not any(
                    path.name == name and (path / "tests").is_dir()
                    for path in ALGORITHM_ROOT.iterdir()
                ):
                    parser.error(f"alg 下找不到带 tests 的算法目录：{name}")
                suite_root = ALGORITHM_ROOT / name
            code = _run_pytest(
                suite_root,
                collect_only=arguments.collect_only,
                fail_fast=arguments.fail_fast,
                extra_arguments=extra_arguments,
            )
        elif arguments.collect_only:
            print("前端 Node 测试不支持 --collect-only，已跳过。")
            code = 0
        else:
            code = _run_frontend(fail_fast=arguments.fail_fast)
        results.append((suite, code))

    print("\n=== 测试套件汇总 ===")
    for suite, code in results:
        print(f"{suite}: {'通过' if code == 0 else f'失败（退出码 {code}）'}")
    return 0 if all(code == 0 for _, code in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
