"""调度平台命令行参数、启动检查和 HTTP 服务生命周期。"""

from __future__ import annotations

import errno

from app.backend.bootstrap import *
from app.backend.artifacts.repository import remove_expired_artifacts
from app.backend.workspace.repository import *
from app.backend.api.http import ConfigEditorHandler
from app.backend.update_service import check_for_updates

def main() -> None:
    """启动仅监听本机的多线程调度控制台服务。"""
    parser = argparse.ArgumentParser(description="CT 调度控制台本地服务")
    parser.add_argument("--host", default=DEFAULT_HOST, help="监听地址，默认仅本机")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="监听端口，0 表示自动分配可用端口")
    parser.add_argument("--open", action="store_true", help="启动后打开默认浏览器")
    parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default="INFO",
        help="终端日志级别，默认 INFO",
    )
    parser.add_argument(
        "--access-log",
        action="store_true",
        help="输出逐条 HTTP 访问日志（默认关闭）",
    )
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port 必须在 0 到 65535 之间（0 表示自动分配）")
    configure_logging(args.log_level, args.access_log)
    # 仅在版本变化或检测到外部更新文件时整理工作区；完成标记使后续启动直接跳过。
    legacy_store = DATA_DIR / "workspaces.json"
    legacy_present = legacy_store.is_file()
    legacy_directory_present = _has_separate_legacy_workspace_directory(WORKSPACE_STORE_PATH)
    if _workspace_data_update_required():
        log_startup("正在更新工作区数据…")
        _prepare_workspace_data()
        log_startup("工作区数据更新完成")
    if legacy_present:
        log_startup(f"已自动迁移旧版工作区数据：{legacy_store.name} → {WORKSPACE_STORE_PATH.name}/ 拆分目录")
        log_startup(f"原文件备份为 {legacy_store.name}.legacy.json，确认无误后可删除")
    if legacy_directory_present:
        log_startup(f"已自动迁移旧版目录：workspaces/ + devices/ → {WORKSPACE_STORE_PATH.name}/ v{WORKSPACE_STORE_VERSION}")
        log_startup("原目录已移入 data/migration-backups/，确认新版数据正常后可清理")
    # 旧结果原地兼容读取；启动只按保留期清理，不解析或转换历史大文件。
    removed_artifacts = remove_expired_artifacts()
    removed_artifact_count = sum(removed_artifacts.values())
    if removed_artifact_count:
        log_startup(f"已自动清理 {removed_artifact_count} 个过期运行制品")
    log_startup("正在预热算法缓存…")
    discover_other_algorithms()
    log_startup("算法缓存预热完成")
    # 数据迁移和缓存预热全部完成后才开始监听，避免浏览器读到半迁移状态。
    try:
        server = ThreadingHTTPServer((args.host, args.port), ConfigEditorHandler)
    except OSError as error:
        # Windows 独占端口可能报告 10013，而非通常的端口占用错误 10048。
        windows_access_denied = 10013
        windows_address_in_use = 10048
        if error.errno in {errno.EACCES, errno.EADDRINUSE} or getattr(error, "winerror", None) in {
            windows_access_denied, windows_address_in_use,
        }:
            parser.exit(1, (
                f"[启动失败] 无法监听 {args.host}:{args.port}：{error}\n"
                "端口可能已被其他程序占用、独占或被 Windows 保留。"
                "请更换 --port，或使用 --port 0 自动分配可用端口。\n"
                f"重试命令：python -m app.backend.main --host {args.host} --port 0"
                f"{' --open' if args.open else ''}\n"
            ))
        raise
    try:
        # 自动分配时必须使用实际绑定端口生成日志和浏览器地址。
        port = server.server_address[1] if args.port == 0 else args.port
        url = f"http://{args.host}:{port}/"
        log_startup(f"CT 调度控制台：{url}")
        log_startup("按 Ctrl+C 停止服务")
        if args.open:
            webbrowser.open(url)
        threading.Thread(target=check_for_updates, daemon=True).start()
        server.serve_forever()
    except KeyboardInterrupt:
        log_startup("服务已停止")
    finally:
        server.server_close()
    if getattr(server, "restart_requested", False):
        restart_args = [arg for arg in sys.argv[1:] if arg != "--open"]
        # 自动端口也要沿用实际监听端口，浏览器才能重新连接。
        if args.port == 0:
            restart_args.extend(["--port", str(port)])
        os.execv(sys.executable, [sys.executable, "-m", "app.backend.main", *restart_args])



__all__ = ('main',)


if __name__ == "__main__":
    main()
