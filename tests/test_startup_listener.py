"""验证命令行监听失败提示、自动端口地址和启动资源释放；不读取真实工作区。"""

from __future__ import annotations

import errno
import importlib
from unittest.mock import Mock

import pytest

main_module = importlib.import_module("app.backend.main")


@pytest.fixture
def listener_startup(monkeypatch, tmp_path):
    """隔离数据维护和算法预热，保留真实命令行解析及监听生命周期。"""
    monkeypatch.setattr(main_module, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main_module, "_workspace_data_update_required", lambda: False)
    monkeypatch.setattr(main_module, "_has_separate_legacy_workspace_directory", lambda path: False)
    for name in ("configure_logging", "discover_other_algorithms", "log_startup"):
        monkeypatch.setattr(main_module, name, Mock())
    monkeypatch.setattr(main_module, "remove_expired_artifacts", lambda: {})
    browser = Mock()
    monkeypatch.setattr(main_module.webbrowser, "open", browser)
    monkeypatch.setattr("sys.argv", ["ct-scheduler", "--port", "6771", "--open"])
    return browser


@pytest.mark.parametrize("error_code", [errno.EACCES, errno.EADDRINUSE, 10013, 10048])
def test_listener_conflict_exits_with_actionable_message(listener_startup, monkeypatch, capsys, error_code):
    """占用和拒绝绑定均提供重试命令，失败时不得打开浏览器。"""
    error = OSError(error_code, "bind failed")
    if error_code in {10013, 10048}:
        error.winerror = error_code
    monkeypatch.setattr(main_module, "ThreadingHTTPServer", Mock(side_effect=error))
    with pytest.raises(SystemExit) as stopped:
        main_module.main()
    assert stopped.value.code == 1
    message = capsys.readouterr().err
    assert "127.0.0.1:6771" in message
    assert "--port 0 --open" in message
    assert "Traceback" not in message
    listener_startup.assert_not_called()


def test_automatic_port_opens_bound_address_and_closes_server(listener_startup, monkeypatch):
    """由系统分配端口后，日志和浏览器均使用真实地址，并在中断时关闭监听。"""
    monkeypatch.setattr("sys.argv", ["ct-scheduler", "--port", "0", "--open"])
    server = Mock(server_address=("127.0.0.1", 54321))
    server.serve_forever.side_effect = KeyboardInterrupt
    factory = Mock(return_value=server)
    monkeypatch.setattr(main_module, "ThreadingHTTPServer", factory)
    main_module.main()
    factory.assert_called_once_with(("127.0.0.1", 0), main_module.ConfigEditorHandler)
    listener_startup.assert_called_once_with("http://127.0.0.1:54321/")
    main_module.log_startup.assert_any_call("CT 调度控制台：http://127.0.0.1:54321/")
    server.server_close.assert_called_once_with()


@pytest.mark.parametrize("port", ["-1", "65536"])
def test_invalid_port_is_rejected_before_startup(listener_startup, monkeypatch, port):
    """超出 TCP 范围的参数应在数据维护及算法预热之前被拒绝。"""
    monkeypatch.setattr("sys.argv", ["ct-scheduler", "--port", port])
    with pytest.raises(SystemExit) as stopped:
        main_module.main()
    assert stopped.value.code == 2
    main_module.discover_other_algorithms.assert_not_called()


def test_unrelated_socket_failure_is_preserved(listener_startup, monkeypatch):
    """未知地址等其他错误不得被误报为端口占用。"""
    error = OSError(errno.EADDRNOTAVAIL, "address unavailable")
    monkeypatch.setattr(main_module, "ThreadingHTTPServer", Mock(side_effect=error))
    with pytest.raises(OSError) as failed:
        main_module.main()
    assert failed.value is error
    listener_startup.assert_not_called()
