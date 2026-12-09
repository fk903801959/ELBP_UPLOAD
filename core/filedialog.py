"""驱动 Windows 原生“选择文件/打开”对话框。

电子口岸客户端控件 `EportClient.choosefile(...)` 弹出的是**系统文件对话框**，
不是浏览器的 file input，所以 Playwright 的 filechooser 事件收不到。
这里用 pywinauto 直接找到该对话框，把绝对路径填进“文件名”并回车。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from .cancel import StopRequested, check as check_stop, sleep as cancel_sleep, token as cancel_token

_TITLE_WORDS = ("选择文件", "打开文件", "保存文件", "select file", "open file")
_win32 = None
_uia = None
_last_error = ""


def last_error() -> str:
    """最近一次 choose_file 失败的原因（给日志/界面用）。"""
    return _last_error


def describe_windows(limit: int = 12) -> str:
    """列出当前像“文件框”的顶层窗口，供现场排障写日志用。"""
    out: list[str] = []
    try:
        desktop = _win32_desktop()
        for window in desktop.windows():
            try:
                title = (window.window_text() or "").strip()
                cls = (window.class_name() or "").strip()
                visible = bool(window.is_visible())
            except Exception:
                continue
            if cls.lower() != "#32770" and not any(w in title.lower() for w in _TITLE_WORDS):
                continue
            owner_cls = ""
            try:
                import win32gui

                owner = win32gui.GetWindow(int(window.handle), 4)
                owner_cls = win32gui.GetClassName(owner) if owner else ""
            except Exception:
                pass
            out.append(f"{title or '(无标题)'}|{cls}|visible={int(visible)}|owner={owner_cls}")
            if len(out) >= limit:
                break
    except Exception:
        pass
    return "；".join(out) if out else "（没有发现文件选择框窗口）"


def _desktops():
    """兼容老调用：返回 (win32, uia)；uia 初始化较慢，按需创建。"""
    return _win32_desktop(), _uia_desktop()


def _win32_desktop():
    global _win32
    if _win32 is None:
        from pywinauto import Desktop

        _win32 = Desktop(backend="win32")
    return _win32


def _uia_desktop():
    global _uia
    if _uia is None:
        from pywinauto import Desktop

        _uia = Desktop(backend="uia")
    return _uia


def _owner_is_browser(window) -> bool:
    """对话框的 owner 是不是 Chrome/Edge 主窗口（避免误抓别的隐藏对话框）。"""
    try:
        import win32gui

        owner = win32gui.GetWindow(hwnd := int(window.handle), 4)  # GW_OWNER
        if not owner:
            return False
        cls = win32gui.GetClassName(owner) or ""
        return "Chrome_WidgetWin" in cls
    except Exception:
        return False


def warmup() -> None:
    """提前把窗口枚举准备（首次约 1~2 秒），别等真正加图时才卡这一下。"""
    try:
        _win32_desktop().windows()
    except Exception:
        pass


def _looks_like_dialog(window, allow_hidden: bool = False) -> bool:
    try:
        visible = window.is_visible()
        if not visible and not allow_hidden:
            return False
        title = (window.window_text() or "").strip()
        cls = (window.class_name() or "").strip().lower()
    except Exception:
        return False
    # 标准 Windows 通用对话框（打开/另存为）都是 #32770
    if "#32770" in cls:
        if not visible:
            # 浏览器最小化时，这个框可能整个是隐藏的：只认 owner 是浏览器的
            return _owner_is_browser(window)
        return True
    if not visible:
        return False
    # 个别控件自绘：类名含 dialog，且标题是明确的中文“选择文件”
    if "dialog" in cls and any(word in title for word in ("选择文件", "打开文件", "保存文件")):
        return True
    return False


def wait_dialog(timeout: float = 20.0, quiet: bool = False, allow_hidden: bool = False):
    """等待文件对话框出现，返回 pywinauto 窗口对象。

    用户点“停止”时立刻关掉已出现的对话框并抛出 StopRequested。
    quiet=True（后台模式）时轮询更密，好让“选择文件”框尽快被挪走。
    allow_hidden=True 时连隐藏的（浏览器最小化时）框也认，避免为了拿框而还原窗口。
    """
    check_stop()
    desktop = _win32_desktop()
    interval = 0.06 if quiet else 0.15
    deadline = time.monotonic() + timeout
    hidden_since = 0.0
    while time.monotonic() < deadline:
        if cancel_token().is_set():
            cancel_now()
            raise StopRequested()
        hidden_hit = None
        try:
            for window in desktop.windows():
                if not _looks_like_dialog(window, allow_hidden=allow_hidden):
                    continue
                try:
                    if window.is_visible():
                        return window   # 优先用“看得见”的那个，避免抓到上一次残留的隐藏框
                except Exception:
                    pass
                if hidden_hit is None:
                    hidden_hit = window
        except Exception:
            pass
        now = time.monotonic()
        if hidden_hit is not None:
            if not hidden_since:
                hidden_since = now
            # 给“稍后才显示出来”的框一点时间，避免先抓到旧的隐藏框
            if now - hidden_since >= 0.12:
                return hidden_hit
        else:
            hidden_since = 0.0
        time.sleep(interval)
    return None


def cancel_now(background: bool = False) -> bool:
    """关掉当前可能存在的系统文件对话框（不等待）。"""
    closed = False
    try:
        desktop = _win32_desktop()
        for window in desktop.windows():
            # 停止时要连“跟着最小化窗口一起隐藏”的框也关掉，否则会残留
            if _looks_like_dialog(window, allow_hidden=True):
                # 先试 WM_CLOSE（不需要焦点），不行再按 ESC
                if _close_dialog(window, True) or _close_dialog(window, background):
                    closed = True
    except Exception:
        pass
    return closed


def _close_dialog(dialog, background: bool = False) -> bool:
    """关闭对话框：后台模式用 WM_CLOSE（不需要焦点），否则按 ESC。"""
    if background:
        try:
            dialog.close()
            return True
        except Exception:
            pass
    try:
        dialog.type_keys("{ESC}")
        return True
    except Exception:
        return False


def _child_hwnds(parent: int, class_name: str | None = None) -> list[int]:
    """列出对话框的子窗口句柄（纯窗口消息，不需要窗口在前台）。"""
    try:
        import win32gui
    except Exception:
        return []
    found: list[int] = []

    def _collect(hwnd, _):
        try:
            if class_name and win32gui.GetClassName(hwnd) != class_name:
                return
            found.append(hwnd)
        except Exception:
            pass

    try:
        win32gui.EnumChildWindows(parent, _collect, None)
    except Exception:
        return []
    return found


def _filename_edit(dialog, allow_hidden: bool = False) -> int:
    """找“文件名”输入框：优先标准文件框的 1148 号控件，其次按可见/宽度猜。

    新版 Windows 文件框（ComboBoxEx32 → ComboBox → Edit）里，搜索框也是 Edit，
    按宽度猜可能猜错；标准文件框的文件名控件 ID 固定是 1148，直接按 ID 找最稳。
    """
    try:
        import win32gui
    except Exception:
        return 0
    # 1) 标准文件框：ID 1148（偶尔会直接给 ComboBoxEx32）
    try:
        outer = win32gui.GetDlgItem(int(dialog.handle), 1148)
        if outer:
            if win32gui.GetClassName(outer) == "Edit":
                return outer
            for child in _child_hwnds(outer, "Edit"):
                try:
                    if win32gui.IsWindowEnabled(child):
                        return child
                except Exception:
                    continue
    except Exception:
        pass

    # 2) 兜底：按可见性 / ComboBoxEx32 / 宽度评分
    best = 0
    best_score = None
    for hwnd in _child_hwnds(int(dialog.handle), "Edit"):
        try:
            if not win32gui.IsWindowEnabled(hwnd):
                continue
            visible = bool(win32gui.IsWindowVisible(hwnd))
            if not visible and not allow_hidden:
                continue
            parent = win32gui.GetParent(hwnd)
            in_combo = bool(parent and win32gui.GetClassName(parent) == "ComboBoxEx32")
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            width = right - left
            score = (1 if visible else 0, 1 if in_combo else 0, width)
            if best_score is None or score > best_score:
                best, best_score = hwnd, score
        except Exception:
            continue
    return best


def _edit_text(hwnd: int) -> str:
    try:
        import win32gui

        return win32gui.GetWindowText(hwnd) or ""
    except Exception:
        return ""


def _set_clipboard(text: str) -> bool:
    try:
        import win32clipboard

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception:
        return False


def _process_info(hwnd: int) -> str:
    """文件框所属进程 / 权限（排查“消息发不进去”时用）。"""
    try:
        import win32api
        import win32con
        import win32process
        import win32security

        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        text = f"pid={pid}"
        handle = None
        try:
            handle = win32api.OpenProcess(
                win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ, False, pid
            )
        except Exception as exc:
            code = getattr(exc, "winerror", "") or ""
            text += f" open_failed={code}"
        if handle is not None:
            try:
                exe = win32process.GetModuleFileNameEx(handle, 0)
                text += f" exe={Path(exe).name}"
            except Exception:
                pass
            try:
                token = win32security.OpenProcessToken(handle, win32security.TOKEN_QUERY)
                elevated = bool(win32security.GetTokenInformation(token, win32security.TokenElevation))
                text += f" elevated={int(elevated)}"
            except Exception:
                pass
        try:
            import ctypes

            text += f" self_elevated={int(bool(ctypes.windll.shell32.IsUserAnAdmin()))}"
        except Exception:
            pass
        return text
    except Exception:
        return ""


def _needs_admin(hwnd: int) -> bool:
    """文件框是不是属于管理员权限的进程（UIPI 会拦截我们的消息和点击）。"""
    try:
        import ctypes

        if ctypes.windll.shell32.IsUserAnAdmin():
            return False
    except Exception:
        pass
    info = _process_info(hwnd)
    return "elevated=1" in info or "open_failed=5" in info


def _type_path(dialog, path: str) -> bool:
    """用键盘把路径敲进“文件名”框：点框 → Ctrl+A → Ctrl+V。

    新版 Windows 文件框（ComboBoxEx32）用窗口消息写进去后**回读不到**，
    个别机器上消息也可能不生效；键盘粘贴是最后一道可靠手段。
    """
    try:
        import win32gui
        from pywinauto.controls.hwndwrapper import HwndWrapper
    except Exception:
        return False
    hwnd = int(getattr(dialog, "handle", 0) or 0)
    if not hwnd:
        return False
    combo = 0
    try:
        combo = win32gui.GetDlgItem(hwnd, 1148)
    except Exception:
        combo = 0
    if not combo:
        combo = _filename_edit(dialog, allow_hidden=True)
    if not combo:
        return False
    _focus_window(hwnd)
    try:
        dialog.set_focus()
    except Exception:
        pass
    try:
        HwndWrapper(combo).click_input()
    except Exception:
        try:
            win32gui.SetFocus(combo)
        except Exception:
            pass
    time.sleep(0.08)
    # 确认焦点真的在文件框上，再敲键盘：否则可能把路径打进浏览器/别的窗口
    try:
        if int(win32gui.GetForegroundWindow() or 0) != hwnd:
            return False
    except Exception:
        return False
    if not _set_clipboard(str(path)):
        return False
    try:
        dialog.type_keys("^a")
        time.sleep(0.03)
        dialog.type_keys("^v")
        return True
    except Exception:
        return False


def _set_path(dialog, path: str, background: bool = False, allow_hidden: bool = False) -> bool:
    """把路径写入“文件名”输入框（多种控件结构兜底）。

    不管前台还是后台，**先**用窗口消息写入并回读校验（约 1ms，不依赖焦点、
    不怕窗口被浏览器挡住）；校验不过再走 UIA，最后才是键盘粘贴。
    只要回读到的文件名不对，就认为没写进去，避免“以为写了、点打开却没反应”。
    """
    name = Path(path).name

    # 1) 窗口消息 + 回读校验（前台/后台都先走这条）
    edit_hwnd = _filename_edit(dialog, allow_hidden=True)
    if edit_hwnd:
        try:
            import win32con
            import win32gui

            win32gui.SendMessage(edit_hwnd, win32con.WM_SETTEXT, 0, path)
            time.sleep(0.05)
            got = _edit_text(edit_hwnd).strip().strip('"')
            if got and Path(got).name == name:
                return True
            # 新版 Windows 文件框（1148 号 ComboBoxEx32）写入后回读是空的，
            # 但消息已经生效；不用再等 UIA 白跑一趟。
            if win32gui.GetDlgItem(int(dialog.handle), 1148):
                return True
        except Exception:
            pass

    # 2) UIA：按“文件名”组合框，写完回读校验
    try:
        uia = _uia_desktop()
        uia_dialog = uia.window(handle=dialog.handle)
        combo = uia_dialog.child_window(title_re="文件名|File name", control_type="ComboBox")
        edit = combo.child_window(control_type="Edit")
        edit.set_edit_text(path)
        time.sleep(0.05)
        got = ""
        try:
            got = edit.get_value() or edit.window_text() or ""
        except Exception:
            got = ""
        if got and Path(str(got).strip().strip('"')).name == name:
            return True
    except Exception:
        pass

    # 3) 窗口消息（不再回读；个别自绘控件读不到）
    edit_hwnd = _filename_edit(dialog, allow_hidden=True)
    if edit_hwnd:
        try:
            import win32con
            import win32gui

            win32gui.SendMessage(edit_hwnd, win32con.WM_SETTEXT, 0, path)
            return True
        except Exception:
            pass

    # 3) 键盘输入（先用剪贴板粘贴，兼容中文路径）；需要焦点，后台模式不用
    if background:
        return False
    try:
        dialog.type_keys("^a")
        import subprocess

        subprocess.run(
            ["powershell", "-NoProfile", "-Command", f'Set-Clipboard -Value {path!r}'],
            capture_output=True,
            timeout=10,
        )
        dialog.type_keys("^v")
        return True
    except Exception:
        return False


def _restore_foreground(hwnd: int) -> bool:
    """尽力把前台还给用户原来的窗口（Windows 可能拒绝，失败就放弃）。"""
    try:
        import win32api
        import win32gui
        import win32process

        if not hwnd or not win32gui.IsWindow(hwnd):
            return False
        if win32gui.GetForegroundWindow() == hwnd:
            return True
        current = win32api.GetCurrentThreadId()
        front = win32gui.GetForegroundWindow()
        tids = set()
        for target in (front, hwnd):
            try:
                tids.add(win32process.GetWindowThreadProcessId(target)[0])
            except Exception:
                pass
        attached = []
        try:
            for tid in tids:
                if tid and tid != current:
                    try:
                        win32process.AttachThreadInput(current, tid, True)
                        attached.append(tid)
                    except Exception:
                        pass
            win32gui.SetForegroundWindow(hwnd)
        finally:
            for tid in attached:
                try:
                    win32process.AttachThreadInput(current, tid, False)
                except Exception:
                    pass
        return win32gui.GetForegroundWindow() == hwnd
    except Exception:
        return False


def mute_dialog(dialog, restore_to: int = 0) -> bool:
    """把系统文件框挪到屏幕外：程序照常填路径/点打开，用户看不到也不去点它。

    不用 SW_HIDE：窗口隐藏后电子口岸控件的内部控件会取不到值（实测填不进去），
    挪到屏幕外则一切正常。
    """
    try:
        import win32con
        import win32gui

        hwnd = int(dialog.handle)
        win32gui.SetWindowPos(
            hwnd,
            0,
            -32000,
            -32000,
            0,
            0,
            win32con.SWP_NOSIZE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE,
        )
        if restore_to:
            # 框一出现会抢一下前台，紧接着把前台还给用户原来的窗口
            _restore_foreground(int(restore_to))
        return True
    except Exception:
        return False


def _is_open(dialog) -> bool:
    try:
        import win32gui

        return bool(win32gui.IsWindow(dialog.handle))
    except Exception:
        try:
            return bool(dialog.exists())
        except Exception:
            return False


def _button_hwnd(dialog, control_id: int = 0, title_re: str = "") -> int:
    """找对话框按钮句柄（后台模式下不能依赖 pywinauto 的 child_window）。"""
    try:
        import win32gui
    except Exception:
        return 0
    handle = int(dialog.handle)
    if control_id:
        try:
            hwnd = win32gui.GetDlgItem(handle, control_id)
            if hwnd and win32gui.IsWindowEnabled(hwnd):
                return hwnd
        except Exception:
            pass
    if title_re:
        import re

        pattern = re.compile(title_re, re.IGNORECASE)
        for hwnd in _child_hwnds(handle, "Button"):
            try:
                if not win32gui.IsWindowEnabled(hwnd):
                    continue
                if pattern.search(win32gui.GetWindowText(hwnd) or ""):
                    return hwnd
            except Exception:
                continue
    return 0


def _focus_window(hwnd: int) -> bool:
    """把窗口拉到前台（绕过 Windows 的前台锁）。"""
    try:
        import win32api
        import win32con
        import win32gui
        import win32process

        if not hwnd or not win32gui.IsWindow(hwnd):
            return False
        if win32gui.GetForegroundWindow() == hwnd:
            return True
        current = win32api.GetCurrentThreadId()
        front = win32gui.GetForegroundWindow()
        tids = set()
        for target in (front, hwnd):
            try:
                tids.add(win32process.GetWindowThreadProcessId(target)[0])
            except Exception:
                pass
        attached = []
        try:
            for tid in tids:
                if tid and tid != current:
                    try:
                        win32process.AttachThreadInput(current, tid, True)
                        attached.append(tid)
                    except Exception:
                        pass
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
        finally:
            for tid in attached:
                try:
                    win32process.AttachThreadInput(current, tid, False)
                except Exception:
                    pass
        return win32gui.GetForegroundWindow() == hwnd
    except Exception:
        return False


def _confirm(dialog, background: bool = False, escalate: bool = False) -> bool:
    """点对话框的“打开”。

    先用 BM_CLICK 窗口消息（不动鼠标、不需要窗口在前台，也不怕被浏览器挡住）；
    `escalate=True`（第一次没关掉）才把框拉到前台，用真实鼠标 / 回车再试。
    这台电脑上就是“还原窗口后框被浏览器盖住，真实鼠标点到了浏览器”，
    所以窗口消息必须是第一选择。
    """
    quiet = background and not escalate
    hwnd = _button_hwnd(dialog, control_id=1)
    if not hwnd:
        for pattern in ("打开", "Open", "确定", "OK"):
            hwnd = _button_hwnd(dialog, title_re=f".*{pattern}.*")
            if hwnd:
                break
    if hwnd:
        if not escalate:
            try:
                import win32con
                import win32gui

                win32gui.SendMessage(hwnd, win32con.BM_CLICK, 0, 0)
                return True
            except Exception:
                pass
        else:
            # 升级：先把文件框拉到前台，再点真实鼠标（否则可能点到盖住它的窗口）
            try:
                dialog.set_focus()
            except Exception:
                pass
            _focus_window(int(getattr(dialog, "handle", 0) or 0))
            time.sleep(0.1)
            try:
                from pywinauto.controls.hwndwrapper import HwndWrapper

                HwndWrapper(hwnd).click_input()
                return True
            except Exception:
                try:
                    import win32con
                    import win32gui

                    win32gui.SendMessage(hwnd, win32con.BM_CLICK, 0, 0)
                    return True
                except Exception:
                    pass
            # 再兜底：直接给对话框发 IDOK，等同于按“打开”
            try:
                import win32con
                import win32gui

                win32gui.PostMessage(int(dialog.handle), win32con.WM_COMMAND, 1, 0)
                return True
            except Exception:
                pass

    # 兜底：聚焦后回车（需要焦点，后台模式只有在重试时才用）
    if quiet:
        return False
    try:
        dialog.set_focus()
        dialog.type_keys("{ENTER}")
        return True
    except Exception:
        return False


def has_dialog(timeout: float = 0.3, allow_hidden: bool = False) -> bool:
    return wait_dialog(timeout, allow_hidden=allow_hidden) is not None


def choose_file(
    path: Path | str,
    timeout: float = 20.0,
    background: bool = False,
    restore_to: int = 0,
    allow_hidden: bool | None = None,
    mute: bool = False,
) -> bool:
    """等待并填写文件对话框；只有确认对话框已关闭才返回 True。

    默认（mute=False）：对话框**正常显示**，程序填路径并点“打开”——
    这是最稳的方式，电子口岸控件能正常加载目录缩略图，不会卡住。
    mute=True：把框挪到屏幕外（默认关闭，仅个别机器需要时再开）。
    background=True：不移动鼠标、用窗口消息填框。
    """
    target = str(Path(path).resolve())
    global _last_error
    _last_error = ""
    check_stop()
    if allow_hidden is None:
        # 浏览器最小化时文件框会跟着隐藏；只找可见框会一直等不到。
        # 隐藏框还会校验 owner 是 Chrome/Edge，不会误抓别的程序的框。
        allow_hidden = True
    dialog = wait_dialog(timeout, quiet=background, allow_hidden=allow_hidden)
    if dialog is None:
        _last_error = "没等到文件选择框"
        return False

    # 文件框属于管理员权限的进程时，普通权限发过去的消息会被 Windows 丢掉，
    # 直接转给管理员小助手处理（UAC 只弹一次）。
    if _needs_admin(int(dialog.handle)):
        from . import dialog_helper

        ok, err = dialog_helper.fill(int(dialog.handle), target, background)
        if ok:
            return True
        _last_error = err or "文件框属于管理员权限的进程，管理员小助手没能操作它"
        return False

    visible = True
    try:
        visible = bool(dialog.is_visible())
    except Exception:
        pass
    if not visible and not background:
        # 前台模式下框是隐藏的，多半是浏览器窗口被最小化了：还原后正常操作
        try:
            import win32con
            import win32gui

            owner = win32gui.GetWindow(int(dialog.handle), 4)
            if owner:
                win32gui.ShowWindow(owner, win32con.SW_RESTORE)
                time.sleep(0.1)
                visible = bool(dialog.is_visible())
        except Exception:
            pass
    if mute and visible:
        mute_dialog(dialog, restore_to=restore_to)
    elif visible:
        # 正常显示：让框处于激活状态，控件会照常加载目录内容
        try:
            dialog.set_focus()
        except Exception:
            pass
    if not _set_path(dialog, target, background=background, allow_hidden=allow_hidden):
        _last_error = f"找到了文件框（{'显示' if visible else '隐藏'}），但路径没填进去"
        return False
    if not background:
        cancel_sleep(0.2)

    for attempt in range(3):
        if attempt == 1:
            # 上一次没关掉：很可能文件名没真正写进去，改用键盘粘贴再点
            visible_now = False
            try:
                visible_now = bool(dialog.is_visible())
            except Exception:
                visible_now = False
            if visible_now:
                _type_path(dialog, target)
        _confirm(dialog, background=background, escalate=attempt > 0)
        # 关闭后立刻返回（通常 100ms 内），不再固定等待
        for _ in range(15):
            if not _is_open(dialog):
                return True
            check_stop()
            time.sleep(0.1)
    edit = _filename_edit(dialog, allow_hidden=True)
    btn = _button_hwnd(dialog, control_id=1)
    _last_error = (
        f"找到了文件框（{'显示' if visible else '隐藏'}），但点「打开」后没关闭"
        f"（文件名框={'有' if edit else '没找到'}，打开按钮={'可用' if btn else '找不到/不可用'}；"
        f"{_process_info(int(getattr(dialog, 'handle', 0) or 0))}）"
    )
    if ("elevated=1" in _last_error or "open_failed=5" in _last_error) and "self_elevated=0" in _last_error:
        _last_error += "；文件框属于管理员权限的进程，请右键本程序「以管理员身份运行」后再试"
    return False


def cancel(timeout: float = 3.0, background: bool = False, allow_hidden: bool = False) -> bool:
    """关掉（可能的）文件对话框，用于重试/演练模式。"""
    dialog = wait_dialog(timeout, allow_hidden=allow_hidden)
    if dialog is None:
        return False
    return _close_dialog(dialog, background)
