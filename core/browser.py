"""浏览器连接：优先接管用户已经登录的 Chrome/Edge（CDP 9222），
没有调试端口时用独立的持久化配置目录自己启动一个浏览器窗口。
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

from . import cancel


class BrowserUnavailable(RuntimeError):
    """浏览器连不上 / 没有窗口，消息可直接展示给用户。"""


def _host_port(cdp_url: str) -> tuple[str, int]:
    host_port = cdp_url.split("//", 1)[-1].split("/", 1)[0]
    host, _, port = host_port.partition(":")
    return (host or "127.0.0.1", int(port or 9222))


def cdp_alive(cdp_url: str, timeout: float = 1.5) -> bool:
    try:
        host, port = _host_port(cdp_url)
        with socket.socket() as sock:
            sock.settimeout(timeout)
            return sock.connect_ex((host, port)) == 0
    except Exception:
        return False


def find_browser(cfg: dict | None = None) -> Optional[Path]:
    """找本机可自动化的浏览器（Chromium 内核）。

    默认浏览器也是 Chrome/Edge 且版本不太旧 → 优先用它（操作界面同一个窗口）；
    否则选版本最新的那个，避免默认浏览器太旧导致 CDP 指令缺失。
    """
    prefer_default = True
    if cfg is not None:
        prefer_default = bool(cfg["browser"].get("prefer_default_browser", True))

    candidates: list[tuple[str, Path, tuple[int, ...]]] = []
    for kind in ("chrome", "edge", "brave"):
        exe = _exe_for(kind)
        if exe is not None:
            candidates.append((kind, exe, browser_version(exe)))
    if not candidates:
        return None

    default_kind = default_browser_kind() if prefer_default else ""
    for kind, exe, version in candidates:
        if kind == default_kind and version >= MIN_MODERN_VERSION:
            return exe
    return max(candidates, key=lambda item: item[2])[1]


MIN_MODERN_VERSION = (110, 0, 0, 0)
MIN_CDP_MAJOR = 100

# 后台模式用：别把最小化/被遮挡的窗口当成“后台页”去节流定时器。
# 单一窗口的 layui 弹层、上传回调大量依赖 setTimeout，被节流会明显变慢甚至超时。
BACKGROUND_FLAGS = [
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-features=CalculateNativeWinOcclusion",
]


def cdp_browser_major(label: str) -> int:
    match = re.search(r"(\d+)\.\d+\.\d+", label or "")
    return int(match.group(1)) if match else 0


def browser_version(exe: Path) -> tuple[int, int, int, int]:
    """读浏览器版本号（chrome.exe --version），失败返回 0。"""
    try:
        out = subprocess.run(
            [str(exe), "--version"],
            capture_output=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        text = (out.stdout or out.stderr or b"").decode("utf-8", "replace")
        match = re.search(r"(\d+)\.(\d+)\.(\d+)\.(\d+)", text or "")
        if match:
            return tuple(int(x) for x in match.groups())
    except Exception:
        pass
    return (0, 0, 0, 0)


def version_text(version: tuple[int, ...]) -> str:
    return ".".join(str(x) for x in version[:4]) if any(version) else "未知版本"


def cdp_browser_info(cdp_url: str, timeout: float = 3.0) -> dict:
    """读调试端口上的浏览器标识（Browser / User-Agent / Protocol-Version）。"""
    try:
        return _http_json(cdp_url, "/json/version", timeout) or {}
    except Exception:
        return {}


_EXE_CANDIDATES = {
    "chrome": ["Google/Chrome/Application/chrome.exe"],
    "edge": ["Microsoft/Edge/Application/msedge.exe"],
    "brave": ["BraveSoftware/Brave-Browser/Application/brave.exe"],
}


def _exe_for(kind: str) -> Optional[Path]:
    roots = [
        os.environ.get("ProgramFiles", ""),
        os.environ.get("ProgramFiles(x86)", ""),
        os.environ.get("LOCALAPPDATA", ""),
    ]
    for rel in _EXE_CANDIDATES.get(kind, []):
        for root in roots:
            if not root:
                continue
            path = Path(root) / rel
            try:
                if path.is_file():
                    return path
            except Exception:
                continue
    return None


def default_browser_kind() -> str:
    """读注册表判断系统默认浏览器：chrome / edge / brave / firefox / other。"""
    if not sys.platform.startswith("win"):
        return ""
    try:
        import winreg
    except Exception:
        return ""
    for scheme in ("http", "https"):
        try:
            path = rf"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\{scheme}\UserChoice"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                progid, _ = winreg.QueryValueEx(key, "ProgId")
        except OSError:
            continue
        value = str(progid or "").lower()
        if not value:
            continue
        if "edge" in value:
            return "edge"
        if "chrome" in value:
            return "chrome"
        if "brave" in value:
            return "brave"
        if "opera" in value:
            return "opera"
        if "firefox" in value:
            return "firefox"
        return "other"
    return ""


def open_url_in_debug_browser(url: str, cfg: dict) -> bool:
    """在已运行的调试浏览器里打开标签页；已存在同一地址则直接激活，不重复开。"""
    cdp = (cfg["browser"].get("cdp_url") or "").strip()
    if not cdp or not cdp_alive(cdp):
        return False
    base = cdp.rstrip("/")
    target = url.rstrip("/")
    try:
        targets = _http_json(cdp, "/json/list") or []
    except Exception:
        targets = []
    for item in targets:
        if item.get("type") != "page":
            continue
        current = str(item.get("url") or "").rstrip("/")
        if current == target:
            try:
                urllib.request.urlopen(f"{base}/json/activate/{item['id']}", timeout=3).read()
                return True
            except Exception:
                break

    endpoint = f"{base}/json/new?{urllib.parse.quote(url, safe=':/?=&')}"
    for method in ("PUT", "GET"):
        try:
            request = urllib.request.Request(endpoint, method=method)
            with urllib.request.urlopen(request, timeout=5) as resp:
                if getattr(resp, "status", 200) in (200, 201):
                    return True
        except Exception:
            continue
    return False


def open_ui_in_browser(url: str, cfg: dict) -> bool:
    """把操作界面放进调试浏览器：已有就用现有标签，旧端口的残留标签顺手关掉。"""
    cdp = (cfg["browser"].get("cdp_url") or "").strip()
    if not cdp or not cdp_alive(cdp):
        return False
    base = cdp.rstrip("/")
    target = url.rstrip("/")
    try:
        targets = _http_json(cdp, "/json/list") or []
    except Exception:
        targets = []

    activated = False
    for item in targets:
        if item.get("type") != "page":
            continue
        current = str(item.get("url") or "")
        if not current.startswith("http://127.0.0.1:"):
            continue
        if current.rstrip("/") == target:
            try:
                urllib.request.urlopen(f"{base}/json/activate/{item['id']}", timeout=3).read()
                activated = True
                continue
            except Exception:
                pass
        try:
            urllib.request.urlopen(f"{base}/json/close/{item['id']}", timeout=3).read()
        except Exception:
            pass

    if activated:
        return True
    return open_url_in_debug_browser(url, cfg)


def _kind_of(exe: Path) -> str:
    name = exe.name.lower()
    if "msedge" in name:
        return "edge"
    if "brave" in name:
        return "brave"
    return "chrome"


def profile_dir(cfg: dict, kind: str | None = None) -> Path:
    """浏览器配置目录：按浏览器分开，避免 Chrome/Edge 互相踩坏配置。"""
    from .config import resolve

    base = resolve(cfg, cfg["browser"]["user_data_dir"])
    return base / (kind or "playwright")


def _http_json(cdp_url: str, path: str, timeout: float = 4.0):
    with urllib.request.urlopen(f"{cdp_url.rstrip('/')}{path}", timeout=timeout) as resp:
        raw = resp.read()
    return json.loads(raw.decode("utf-8", "replace")) if raw else None


def _close_onboarding_tabs(cdp_url: str) -> int:
    """关掉 Edge/Chrome 首次启动的引导页（edge://sync-confirmation-dialog 等）。"""
    try:
        targets = _http_json(cdp_url, "/json/list") or []
    except Exception:
        return 0
    closed = 0
    noise = (
        "edge://",
        "chrome://",
        "chrome-search://",
        "edge-search://",
        "devtools://",
        "about:",
        "view-source:",
    )
    for target in targets:
        if target.get("type") != "page":
            continue
        url = str(target.get("url") or "")
        if not url or url.startswith(noise) or "local-ntp" in url:
            try:
                urllib.request.urlopen(
                    f"{cdp_url.rstrip('/')}/json/close/{target['id']}", timeout=3
                ).read()
                closed += 1
            except Exception:
                continue
    return closed


def focus_ui_tab(cfg: dict) -> bool:
    """把操作界面所在标签页切到前台，方便用户看到提示。"""
    cdp = (cfg["browser"].get("cdp_url") or "").strip()
    if not cdp or not cdp_alive(cdp):
        return False
    base = cdp.rstrip("/")
    try:
        targets = _http_json(cdp, "/json/list") or []
    except Exception:
        return False
    for item in targets:
        if item.get("type") != "page":
            continue
        if str(item.get("url") or "").startswith("http://127.0.0.1:"):
            try:
                urllib.request.urlopen(f"{base}/json/activate/{item['id']}", timeout=3).read()
                return True
            except Exception:
                continue
    return False


def close_noise_tabs(cfg: dict) -> int:
    """关掉调试浏览器里 Edge/Chrome 的内置页面（新标签页、同步引导等）。"""
    cdp = (cfg["browser"].get("cdp_url") or "").strip()
    if not cdp or not cdp_alive(cdp):
        return 0
    return _close_onboarding_tabs(cdp)


def set_window_state(page: Page, state: str) -> bool:
    """把自动化浏览器窗口最小化 / 还原（state: minimized | normal）。

    先走 CDP（精确、跨浏览器通用），失败再用 win32 按窗口标题兜底。
    """
    target = "minimized" if str(state).startswith("min") else "normal"
    if _cdp_window_state(page, target):
        return True
    return _win32_window_state(page, target)


def _cdp_window_state(page: Page, state: str) -> bool:
    session = None
    try:
        session = page.context.new_cdp_session(page)
        info = session.send("Browser.getWindowForTarget")
        window_id = info.get("windowId")
        if not window_id:
            return False
        session.send(
            "Browser.setWindowBounds",
            {"windowId": window_id, "bounds": {"windowState": state}},
        )
        return True
    except Exception:
        return False
    finally:
        try:
            if session is not None:
                session.detach()
        except Exception:
            pass


def _win32_window_state(page: Page, state: str) -> bool:
    """按页面标题找 Chrome/Edge 主窗口，用 ShowWindow 最小化/还原。"""
    if not sys.platform.startswith("win"):
        return False
    try:
        import win32con
        import win32gui
    except Exception:
        return False
    try:
        title = (page.title() or "").strip()
    except Exception:
        title = ""
    found: list[int] = []

    def _collect(hwnd, _):
        try:
            if win32gui.GetClassName(hwnd) != "Chrome_WidgetWin_1":
                return
            if not win32gui.IsWindowVisible(hwnd):
                return
            text = win32gui.GetWindowText(hwnd) or ""
            if title and title[:20] and title[:20] in text:
                found.insert(0, hwnd)
            else:
                found.append(hwnd)
        except Exception:
            pass

    try:
        win32gui.EnumWindows(_collect, None)
    except Exception:
        return False
    if not found:
        return False
    try:
        if state == "minimized":
            win32gui.ShowWindow(found[0], win32con.SW_MINIMIZE)
        else:
            win32gui.ShowWindow(found[0], win32con.SW_RESTORE)
        return True
    except Exception:
        return False


def launch_debug_browser(cfg: dict, wait_seconds: int = 25) -> tuple[bool, str]:
    """用独立配置目录启动一个开好调试端口的浏览器，并打开单一窗口。

    浏览器优先用系统默认的 Chrome/Edge（与操作界面保持同一个浏览器）；
    首次启动后需要用户在这个窗口里登录；之后登录状态会保留。
    """
    cdp_url = (cfg["browser"].get("cdp_url") or "").strip()
    if not cdp_url:
        return False, "配置里没有 cdp_url，无法使用调试浏览器"
    if cdp_alive(cdp_url):
        return True, "调试浏览器已经在运行"

    default_kind = default_browser_kind()
    exe = find_browser(cfg)
    if exe is None:
        return False, "本机没有找到 Chrome 或 Edge，请先安装其中一个"

    kind = _kind_of(exe)
    profile = profile_dir(cfg, kind)
    profile.mkdir(parents=True, exist_ok=True)
    _, port = _host_port(cdp_url)

    args = [
        str(exe),
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-popup-blocking",
        "--disable-sync",
        "--start-maximized",
    ] + BACKGROUND_FLAGS
    flags = 0
    if sys.platform.startswith("win"):
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    try:
        subprocess.Popen(args, creationflags=flags, close_fds=True)
    except Exception as exc:
        return False, f"启动浏览器失败：{exc}"

    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        cancel.check()
        if cdp_alive(cdp_url, timeout=0.5):
            time.sleep(0.8)
            # 先开好单一窗口，再关掉首次启动的引导页，避免把整个浏览器关掉
            open_url_in_debug_browser(cfg["customs"]["url"], cfg)
            time.sleep(0.5)
            _close_onboarding_tabs(cdp_url)
            note = ""
            if default_kind == "firefox":
                note = "（系统默认是 Firefox，自动化改用 " + exe.name + "）"
            ver = version_text(browser_version(exe))
            return True, (
                f"已启动调试浏览器（{exe.name} {ver}），"
                f"请在这个窗口里登录单一窗口{note}"
            )
        time.sleep(0.5)
    return False, "浏览器已启动，但调试端口没有就绪；请稍等几秒后重试，或检查安全软件拦截"


class BrowserSession:
    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        self.pw = None
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.connected_cdp = False
        self.browser_label = ""      # 例如 Edg/157.0.8103.51
        self.cdp_error = ""          # 接管失败时的原始错误（前 300 字）
        self.fallback_reason = ""    # 非空表示改用了独立浏览器窗口
        self.cache_error = ""        # 清缓存失败时的原因

    # ------------------------------------------------------------------ #
    def start(self) -> BrowserContext:
        bcfg = self.cfg["browser"]
        cancel.check()
        self.pw = sync_playwright().start()

        cdp_url = (bcfg.get("cdp_url") or "").strip()
        if cdp_url:
            info = cdp_browser_info(cdp_url)
            self.browser_label = str(info.get("Browser") or "")
            major = cdp_browser_major(self.browser_label)
            if self.browser_label and major and major < MIN_CDP_MAJOR:
                self.cdp_error = f"调试端口上的浏览器版本过旧：{self.browser_label}"
                self.fallback_reason = (
                    f"调试端口 9222 上的浏览器版本过旧（{self.browser_label}），"
                    "不支持自动化所需的 CDP 指令。"
                )
                self.context = self._start_standalone()
            else:
                try:
                    self.browser = self.pw.chromium.connect_over_cdp(cdp_url, timeout=15000)
                except Exception as exc:
                    self.cdp_error = str(exc).strip()
                    self.fallback_reason = (
                        f"接管已打开的浏览器失败（{self.browser_label or '未知浏览器'}）。"
                        "常见原因：该浏览器版本太旧，不支持自动化所需的 CDP 指令"
                        "（如 Browser.setDownloadBehavior），或调试端口被别的程序占用。"
                    )
                    self.context = self._start_standalone()
                else:
                    contexts = self.browser.contexts
                    if not contexts:
                        raise BrowserUnavailable(
                            "调试浏览器已连接，但没有可用窗口。请在浏览器里打开一个标签页后重试。"
                        )
                    self.context = contexts[0]
                    self.connected_cdp = True
        else:
            self.context = self._start_standalone()

        try:
            self.context.set_default_timeout(int(bcfg.get("default_timeout_ms") or 25000))
        except Exception:
            pass

        if not self.connected_cdp:
            # 走 CDP 接管时不再额外设置下载行为：老版本浏览器没有这条指令，
            # 贸然发送会把连接弄断（本次现场报错就是它）。图片都是程序自己用 HTTP 下的。
            self._setup_downloads()
        self._hook_dialogs()
        return self.context

    def _start_standalone(self) -> BrowserContext:
        """自己拉起一个 Chrome/Edge（独立配置目录），不依赖 9222 端口。"""
        bcfg = self.cfg["browser"]
        exe = find_browser(self.cfg)
        profile = profile_dir(self.cfg, "playwright")
        profile.mkdir(parents=True, exist_ok=True)

        kwargs = dict(
            user_data_dir=str(profile),
            headless=False,
            accept_downloads=True,
            no_viewport=True,
            args=["--start-maximized", "--disable-blink-features=AutomationControlled"]
            + BACKGROUND_FLAGS,
        )
        if exe is not None:
            kwargs["executable_path"] = str(exe)
        else:
            channel = (bcfg.get("channel") or "").strip()
            if channel:
                kwargs["channel"] = channel
        slow = int(bcfg.get("slow_mo_ms") or 0)
        if slow:
            kwargs["slow_mo"] = slow

        try:
            self.context = self.pw.chromium.launch_persistent_context(**kwargs)
        except Exception as exc:
            # 配置目录被上一次没关干净的窗口占用时，换一个目录再试
            alt = profile_dir(self.cfg, f"playwright-{int(time.time())}")
            alt.mkdir(parents=True, exist_ok=True)
            kwargs["user_data_dir"] = str(alt)
            try:
                self.context = self.pw.chromium.launch_persistent_context(**kwargs)
            except Exception:
                raise BrowserUnavailable(
                    "无法接管已打开的浏览器，也无法启动独立浏览器窗口。\n"
                    f"接管错误：{self.cdp_error[:300] or '（无）'}\n"
                    f"启动错误：{exc}\n"
                    "请把 Chrome 或 Edge 升级到较新版本（建议 110 以上），"
                    "或关闭占用 9222 端口的程序后重试。"
                ) from exc

        self.browser = None
        self.connected_cdp = False
        return self.context

    # ------------------------------------------------------------------ #
    def _setup_downloads(self) -> None:
        """让浏览器把“下载”直接落到程序目录，避免弹出另存为对话框。"""
        from .config import resolve

        target = resolve(self.cfg, self.cfg["browser"]["download_dir"])
        target.mkdir(parents=True, exist_ok=True)
        params = {"behavior": "allow", "downloadPath": str(target), "eventsEnabled": True}
        try:
            if self.browser is not None:
                session = self.browser.new_browser_cdp_session()
            else:
                page = self.context.pages[0] if self.context.pages else self.context.new_page()
                session = self.context.new_cdp_session(page)
            session.send("Browser.setDownloadBehavior", params)
        except Exception:
            try:
                page = self.context.pages[0] if self.context.pages else self.context.new_page()
                page.context.new_cdp_session(page).send("Browser.setDownloadBehavior", params)
            except Exception:
                pass

    def _hook_dialogs(self) -> None:
        """新窗口里的 alert/confirm 自动确认，避免流程卡住。"""
        def _hook(page: Page) -> None:
            try:
                page.on("dialog", lambda dialog: _safe_accept(dialog))
            except Exception:
                pass

        if self.context is None:
            return
        try:
            self.context.on("page", _hook)
        except Exception:
            pass
        for page in self.context.pages:
            _hook(page)

    # ------------------------------------------------------------------ #
    def page_for(self, url_part: str) -> Optional[Page]:
        if self.context is None:
            return None
        for page in reversed(self.context.pages):
            try:
                if url_part in (page.url or ""):
                    return page
            except Exception:
                continue
        return None

    def new_page(self) -> Page:
        assert self.context is not None
        page = self.context.new_page()
        try:
            page.on("dialog", lambda dialog: _safe_accept(dialog))
        except Exception:
            pass
        return page

    def clear_cache(self) -> bool:
        """清除浏览器缓存（不动 Cookie，登录状态保留）。

        整轮任务结束后调用，避免长时间批量上传积累的缓存占磁盘。
        注意：`Network.clearBrowserCache` 只在页面级 CDP 会话里可用，
        浏览器级会话（Browser.new_browser_cdp_session）没有 Network 域。
        """
        self.cache_error = ""
        # 1) 页面级会话：最稳（每个已打开的标签页都能清整个浏览器的缓存）
        pages = []
        try:
            if self.context is not None:
                pages = list(self.context.pages)
        except Exception:
            pages = []
        for page in pages:
            session = None
            try:
                session = page.context.new_cdp_session(page)
                session.send("Network.clearBrowserCache")
                return True
            except Exception as exc:
                self.cache_error = str(exc).strip()[:200]
            finally:
                try:
                    if session is not None:
                        session.detach()
                except Exception:
                    pass

        # 2) 浏览器级会话兜底（个别版本支持）
        session = None
        try:
            if self.browser is not None:
                session = self.browser.new_browser_cdp_session()
                session.send("Network.clearBrowserCache")
                return True
        except Exception as exc:
            self.cache_error = str(exc).strip()[:200] or self.cache_error
        finally:
            try:
                if session is not None:
                    session.detach()
            except Exception:
                pass
        return False

    def close(self) -> None:
        """只断开自动化，不关闭用户正在用的浏览器。"""
        try:
            if self.pw is not None:
                self.pw.stop()
        except Exception:
            pass
        self.pw = None
        self.browser = None
        self.context = None


def _safe_accept(dialog) -> None:
    try:
        dialog.accept()
    except Exception:
        try:
            dialog.dismiss()
        except Exception:
            pass


def wait_file_ready(path: Path, timeout: float = 30.0) -> bool:
    """等待下载完成（大小稳定且没有 .crdownload 后缀）。"""
    deadline = time.monotonic() + timeout
    last = -1
    while time.monotonic() < deadline:
        try:
            size = path.stat().st_size
        except OSError:
            time.sleep(0.3)
            continue
        if size > 0 and size == last:
            return True
        last = size
        time.sleep(0.4)
    return False
