"""管理员权限的文件框小助手。

有的电脑上，「电子口岸」客户端是以管理员权限启动的（如
`CNEPortPub.WebSocketServer.exe`）。Windows 的 UIPI 机制会拦截普通权限程序
向它发送的窗口消息和模拟点击，所以主程序（普通权限）无法填写文件框。

做法：主程序保持普通权限（浏览器接管、登录都正常），只在遇到这种文件框时，
用 `runas` 启动一个**同版本 exe 的隐藏小助手**（会弹一次 UAC），
通过 127.0.0.1 回环端口让它代为填写路径、点「打开」。
"""

from __future__ import annotations

import ctypes
import json
import secrets
import socket
import sys
import time
from pathlib import Path
from typing import Callable, Optional

_LOG: Optional[object] = None
_CLIENT: Optional["HelperClient"] = None


def set_logger(log) -> None:
    global _LOG
    _LOG = log


def _log(level: str, text: str) -> None:
    if _LOG is None:
        return
    try:
        getattr(_LOG, level)("权限", text)
    except Exception:
        pass


def _readline(sock: socket.socket, timeout: float) -> bytes:
    sock.settimeout(timeout)
    data = b""
    while not data.endswith(b"\n"):
        chunk = sock.recv(4096)
        if not chunk:
            break
        data += chunk
        if len(data) > 65536:
            break
    return data


def _send(sock: socket.socket, payload: dict) -> None:
    sock.sendall(json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n")


class HelperClient:
    def __init__(self) -> None:
        self.sock: Optional[socket.socket] = None
        self.failed = False
        self.pid = 0

    # ------------------------------------------------------------------ #
    def start(self) -> bool:
        """启动管理员助手；UAC 只弹这一次。"""
        if self.sock is not None:
            return True
        if self.failed:
            return False
        server = socket.socket()
        try:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind(("127.0.0.1", 0))
            server.listen(1)
        except Exception as exc:
            _log("error", f"无法创建本地端口：{exc}")
            self.failed = True
            try:
                server.close()
            except Exception:
                pass
            return False

        port = server.getsockname()[1]
        token = secrets.token_hex(16)
        params = f"--dialog-helper --port {port} --token {token}"
        exe, args = _self_launch(params)
        _log(
            "warn",
            "检测到文件框属于管理员权限的进程（电子口岸客户端），"
            "正在请求管理员权限启动小助手；如弹出 UAC 提示请点「是」。",
        )
        try:
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, None, 0)
        except Exception as exc:
            rc = 0
            _log("error", f"启动管理员助手失败：{exc}")
        if rc <= 32:
            _log(
                "error",
                "没有获得管理员权限（UAC 被取消或系统策略禁止）。"
                "请右键本程序「以管理员身份运行」后再试。",
            )
            self.failed = True
            try:
                server.close()
            except Exception:
                pass
            return False

        server.settimeout(1.0)
        conn = None
        deadline = time.monotonic() + 120.0
        while time.monotonic() < deadline:
            try:
                conn, _ = server.accept()
                break
            except socket.timeout:
                try:
                    from .cancel import token as _token

                    if _token().is_set():
                        _log("warn", "已停止，不再等待管理员助手。")
                        self.failed = True
                        try:
                            server.close()
                        except Exception:
                            pass
                        return False
                except Exception:
                    pass
            except Exception as exc:
                _log("error", f"管理员助手没有连回来：{exc}")
                self.failed = True
                try:
                    server.close()
                except Exception:
                    pass
                return False
        try:
            server.close()
        except Exception:
            pass
        if conn is None:
            _log("error", "管理员助手连接超时（UAC 没有响应）。")
            self.failed = True
            return False

        try:
            hello = _readline(conn, 10.0)
            info = json.loads(hello.decode("utf-8", "replace") or "{}")
        except Exception:
            info = {}
        if str(info.get("token") or "") != token:
            _log("error", "管理员助手校验失败，已断开。")
            try:
                conn.close()
            except Exception:
                pass
            self.failed = True
            return False
        self.sock = conn
        self.pid = int(info.get("pid") or 0)
        _log("ok", f"管理员助手已就绪（pid={self.pid}），文件框操作交给它。")
        return True

    # ------------------------------------------------------------------ #
    def request(self, op: str, timeout: float = 30.0, **kwargs) -> dict:
        if self.sock is None and not self.start():
            return {"ok": False, "error": "没有管理员权限"}
        assert self.sock is not None
        try:
            _send(self.sock, {"op": op, **kwargs})
            raw = _readline(self.sock, timeout)
            if not raw:
                raise OSError("助手连接已断开")
            return json.loads(raw.decode("utf-8", "replace") or "{}")
        except Exception as exc:
            self.failed = True
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None
            _log("error", f"管理员助手通信失败：{exc}")
            return {"ok": False, "error": str(exc)}

    def fill(self, hwnd: int, path: str, background: bool) -> tuple[bool, str]:
        reply = self.request("fill", hwnd=int(hwnd), path=str(path), background=bool(background))
        return bool(reply.get("ok")), str(reply.get("error") or "")

    def cancel(self, hwnd: int) -> None:
        try:
            self.request("cancel", timeout=5.0, hwnd=int(hwnd))
        except Exception:
            pass

    def close(self) -> None:
        if self.sock is None:
            return
        try:
            _send(self.sock, {"op": "quit"})
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass
        self.sock = None


def _self_launch(params: str) -> tuple[str, str]:
    if getattr(sys, "frozen", False):
        return sys.executable, params
    script = Path(sys.argv[0]).resolve()
    return sys.executable, f'"{script}" {params}'


def client() -> HelperClient:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = HelperClient()
    return _CLIENT


def fill(hwnd: int, path: str, background: bool) -> tuple[bool, str]:
    return client().fill(hwnd, path, background)


def shutdown() -> None:
    global _CLIENT
    if _CLIENT is not None:
        _CLIENT.close()


# ---------------------------------------------------------------------- #
# 助手进程（管理员权限）
# ---------------------------------------------------------------------- #
def _do_fill(hwnd: int, path: str, background: bool) -> dict:
    from pywinauto import Desktop

    from . import filedialog

    try:
        win = Desktop(backend="win32").window(handle=int(hwnd))
    except Exception as exc:
        return {"ok": False, "error": f"拿不到文件框：{exc}"}
    if not filedialog._is_open(win):
        return {"ok": False, "error": "文件框已关闭"}
    if not filedialog._set_path(win, str(path), background=bool(background), allow_hidden=True):
        return {"ok": False, "error": filedialog.last_error() or "路径没写进去"}
    for attempt in range(2):
        if attempt == 1:
            try:
                if win.is_visible():
                    filedialog._type_path(win, str(path))
            except Exception:
                pass
        try:
            filedialog._confirm(win, background=bool(background), escalate=attempt > 0)
        except Exception:
            pass
        for _ in range(15):
            if not filedialog._is_open(win):
                return {"ok": True, "error": ""}
            time.sleep(0.1)
    return {"ok": False, "error": filedialog.last_error() or "点「打开」后没关闭"}


def _do_cancel(hwnd: int) -> dict:
    try:
        import win32con
        import win32gui

        win32gui.PostMessage(int(hwnd), win32con.WM_CLOSE, 0, 0)
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def run_helper(port: int, token: str) -> int:
    """小助手主循环：连回主程序，按请求操作文件框。"""
    deadline = time.monotonic() + 60.0
    sock = None
    while time.monotonic() < deadline:
        try:
            sock = socket.create_connection(("127.0.0.1", int(port)), timeout=3)
            break
        except Exception:
            time.sleep(0.3)
    if sock is None:
        return 1
    try:
        _send(sock, {"token": token, "pid": _pid()})
        while True:
            raw = _readline(sock, 3600.0)
            if not raw:
                break
            try:
                req = json.loads(raw.decode("utf-8", "replace") or "{}")
            except Exception:
                _send(sock, {"ok": False, "error": "bad json"})
                continue
            op = str(req.get("op") or "")
            if op == "quit":
                break
            if op == "fill":
                reply = _do_fill(int(req.get("hwnd") or 0), str(req.get("path") or ""), bool(req.get("background")))
            elif op == "cancel":
                reply = _do_cancel(int(req.get("hwnd") or 0))
            else:
                reply = {"ok": False, "error": f"unknown op {op}"}
            try:
                _send(sock, reply)
            except Exception:
                break
    finally:
        try:
            sock.close()
        except Exception:
            pass
    return 0


def _pid() -> int:
    try:
        import os

        return os.getpid()
    except Exception:
        return 0
