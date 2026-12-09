"""Playwright 通用工具：跨 frame 查找、按文本点击、表格解析、页面快照。

单一窗口是典型的老式 SPA：内容常在 iframe 里，按钮文字带空格（如“查 询”），
表格没有稳定的 id。所以这里所有查找都做“去空格 + 多 frame + 多候选”处理。
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence, TypeVar

from playwright.sync_api import Frame, Locator, Page

from . import cancel
from .cancel import StopRequested

T = TypeVar("T")


# --------------------------------------------------------------------------- #
# 基础
# --------------------------------------------------------------------------- #
def sleep(ms: int) -> None:
    """可中断的 sleep：用户点“停止”后会立刻抛出 StopRequested。"""
    remaining = max(0, ms) / 1000.0
    while remaining > 0:
        cancel.check()
        step = min(0.1, remaining)
        time.sleep(step)
        remaining -= step


def check_stop() -> None:
    """给长循环显式插检查点用。"""
    cancel.check()


def user_idle_ms() -> int:
    """本机鼠标/键盘已经多久没动（毫秒）。取不到时返回一个大数（当作空闲）。"""
    try:
        import ctypes
        from ctypes import wintypes

        class _LastInput(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        info = _LastInput()
        info.cbSize = ctypes.sizeof(_LastInput)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return 10**9
        now = ctypes.windll.kernel32.GetTickCount()
        return max(0, int(now - info.dwTime))
    except Exception:
        return 10**9


def wait_user_idle(idle_ms: int = 1200, timeout_ms: int = 180000) -> bool:
    """等用户没在动电脑时再继续（后台模式，避免弹框打断人）。

    返回 True=等到了空闲；False=等了很久用户一直在操作（调用方决定要不要照做）。
    """
    waited = 0
    while True:
        check_stop()
        if user_idle_ms() >= idle_ms:
            return True
        if waited >= timeout_ms:
            return False
        step = 100
        sleep(step)
        waited += step


def norm(text: str | None) -> str:
    """去掉所有空白，便于比较被换行拆开的编号。"""
    return re.sub(r"\s+", "", text or "")


def roots(page: Page) -> list:
    """返回 page 本身 + 所有子 frame，依次尝试。"""
    out: list = []
    try:
        out.append(page)
    except Exception:
        pass
    try:
        for frame in page.frames:
            if frame is not page.main_frame:
                out.append(frame)
    except Exception:
        pass
    return out


def poll(fn: Callable[[], T | None], timeout_ms: int = 8000, interval_ms: int = 250) -> T | None:
    """反复调用 fn，直到返回真值或超时。异常视为“还没到”。停止时立刻中断。"""
    deadline = time.monotonic() + max(0, timeout_ms) / 1000.0
    while True:
        cancel.check()
        try:
            value = fn()
            if value:
                return value
        except StopRequested:
            raise
        except Exception:
            pass
        if time.monotonic() >= deadline:
            return None
        sleep_ms = max(50, interval_ms) / 1000.0
        cancel.sleep(sleep_ms)


def is_visible(loc: Locator) -> bool:
    try:
        return bool(loc.count()) and loc.first.is_visible()
    except Exception:
        return False


def rect_area(loc: Locator) -> float:
    try:
        box = loc.bounding_box()
        if not box:
            return 0.0
        return float(box.get("width", 0)) * float(box.get("height", 0))
    except Exception:
        return 0.0


# --------------------------------------------------------------------------- #
# 文本查找 / 点击
# --------------------------------------------------------------------------- #
def find_text(
    root,
    text: str,
    *,
    exact: bool = True,
    timeout_ms: int = 5000,
    last: bool = False,
    limit: int = 40,
) -> Optional[Locator]:
    """在 root（Page/Frame/Locator）里找可见的文本元素。"""
    def _find():
        loc = root.get_by_text(text, exact=exact)
        count = min(loc.count(), limit)
        hits = []
        for i in range(count):
            el = loc.nth(i)
            try:
                if el.is_visible():
                    hits.append(el)
            except Exception:
                continue
        if not hits:
            return None
        return hits[-1] if last else hits[0]

    return poll(_find, timeout_ms=timeout_ms, interval_ms=200)


def click_text(
    root,
    text: str,
    *,
    exact: bool = True,
    timeout_ms: int = 8000,
    last: bool = False,
    force: bool = False,
) -> bool:
    el = find_text(root, text, exact=exact, timeout_ms=timeout_ms, last=last)
    if el is None:
        return False
    try:
        el.scroll_into_view_if_needed(timeout=3000)
    except Exception:
        pass
    try:
        el.click(timeout=5000, force=force)
        return True
    except Exception:
        try:
            el.click(timeout=3000, force=True)
            return True
        except Exception:
            return False


def click_text_in_page(page: Page, text: str, **kwargs) -> bool:
    """在整页（含所有 iframe）里按文本点击。"""
    for root in roots(page):
        if click_text(root, text, **kwargs):
            return True
    return False


def _find_button_in_root(root, name: str, hint: str = ""):
    """在单个 root 里快速找按钮（CSS:has-text，避免 role 计算的高开销）。"""
    if hint:
        try:
            loc = root.locator(hint)
            for i in range(min(loc.count(), 3)):
                el = loc.nth(i)
                try:
                    if el.is_visible():
                        return el
                except Exception:
                    continue
        except Exception:
            pass
    try:
        safe = name.replace("'", "\\'")
        loc = root.locator(
            f"button:has-text('{safe}'), a:has-text('{safe}'), [role='button']:has-text('{safe}')"
        )
        total = min(loc.count(), 12)
    except Exception:
        return None
    for i in range(total):
        el = loc.nth(i)
        try:
            if el.is_visible():
                return el
        except Exception:
            continue
    return None


def _click_locator(el) -> bool:
    try:
        el.scroll_into_view_if_needed(timeout=1500)
    except Exception:
        pass
    try:
        el.click(timeout=4000)
        return True
    except Exception:
        try:
            el.click(timeout=3000, force=True)
            return True
        except Exception:
            return False


def click_button(root, name: str, timeout_ms: int = 6000, hint: str = "") -> bool:
    """按按钮名称点击（忽略图标/&nbsp;），单个 root。"""
    el = poll(lambda: _find_button_in_root(root, name, hint), timeout_ms, 200)
    if el is None:
        return False
    return _click_locator(el)


def click_button_in_page(page: Page, name: str, timeout_ms: int = 10000, hint: str = "") -> bool:
    """在整页所有 iframe 里找按钮：每轮快速扫一遍，共享一个总超时。"""

    def _attempt():
        for root in roots(page):
            el = _find_button_in_root(root, name, hint)
            if el is not None:
                return el
        return None

    el = poll(_attempt, timeout_ms, 250)
    if el is None:
        return False
    return _click_locator(el)


def find_data_table(page: Page, headers: Sequence[str], exclude: Sequence[str] = ()):
    """取第一个匹配的数据表（兼容 bootstrap-table）。"""
    found = find_data_tables(page, headers, exclude=exclude)
    return (found[0][0], found[0][1]) if found else (None, None)


def find_data_tables(page: Page, headers: Sequence[str], exclude: Sequence[str] = ()):
    """找数据表，返回 [(root, 可读行的 table, 是否 bootstrap-table)]。

    兼容 bootstrap-table：表头在 .fixed-table-header，数据在 .fixed-table-body，
    是两个不同的 <table>。
    """
    out: list[tuple] = []
    for root in roots(page):
        try:
            bodies = root.locator(".fixed-table-body table")
            total = min(bodies.count(), 8)
        except Exception:
            total = 0
        for i in range(total):
            body = bodies.nth(i)
            try:
                if not body.is_visible():
                    continue
                container = body.locator("xpath=ancestor::div[contains(@class,'bootstrap-table')][1]")
                if not container.count():
                    container = body.locator("xpath=ancestor::div[contains(@class,'fixed-table-container')][1]")
                if not container.count():
                    continue
                head = ""
                try:
                    holder = container.first.locator(".fixed-table-header")
                    if holder.count():
                        head = norm(holder.first.inner_text(timeout=1200))
                except Exception:
                    head = ""
                check = head or norm(container.first.inner_text(timeout=2000))
                if all(norm(h) in check for h in headers) and not any(norm(x) in check for x in exclude):
                    out.append((root, body, True))
            except Exception:
                continue

        table = table_by_headers(root, headers, exclude=exclude)
        if table is not None:
            out.append((root, table, False))

        # 普通 table 可能有多个匹配（查询表单 + 结果表），全部收集后再按行数挑选
        try:
            tables = root.locator("table")
            total = min(tables.count(), 40)
        except Exception:
            total = 0
        for i in range(total):
            cand = tables.nth(i)
            try:
                if not cand.is_visible():
                    continue
                joined = "".join(header_texts(cand))
                if not joined:
                    continue
                if all(norm(h) in joined for h in headers) and not any(
                    norm(x) in joined for x in exclude
                ):
                    if all(cand != item[1] for item in out):
                        out.append((root, cand, False))
            except Exception:
                continue
    return out


def find_text_in_page(page: Page, text: str, **kwargs) -> Optional[Locator]:
    for root in roots(page):
        el = find_text(root, text, **kwargs)
        if el is not None:
            return el
    return None


def page_has_text(page: Page, text: str, timeout_ms: int = 0) -> bool:
    def _check():
        for root in roots(page):
            try:
                if root.get_by_text(text, exact=False).count():
                    return True
            except Exception:
                continue
        return False

    if timeout_ms <= 0:
        return _check()
    return poll(_check, timeout_ms=timeout_ms) is not None


def page_text(page: Page, limit: int = 20000) -> str:
    chunks = []
    for root in roots(page):
        try:
            body = root.locator("body")
            if body.count():
                chunks.append(body.first.inner_text(timeout=3000))
        except Exception:
            continue
    return "\n".join(chunks)[:limit]


# --------------------------------------------------------------------------- #
# 表格
# --------------------------------------------------------------------------- #
def _head_text(table: Locator) -> str:
    for expr in ("thead", "tr"):
        try:
            part = table.locator(expr)
            if part.count():
                return norm(part.first.inner_text(timeout=1500))
        except Exception:
            continue
    return ""


def table_by_headers(
    root,
    headers: Sequence[str],
    *,
    exclude: Sequence[str] = (),
    limit: int = 30,
) -> Optional[Locator]:
    """找表头同时包含 headers 全部关键字、且不含 exclude 关键字的表格。"""
    try:
        tables = root.locator("table")
        total = min(tables.count(), limit)
    except Exception:
        return None
    for i in range(total):
        table = tables.nth(i)
        try:
            if not table.is_visible():
                continue
        except Exception:
            continue
        head = _head_text(table)
        if not head:
            continue
        if all(norm(h) in head for h in headers) and not any(norm(x) in head for x in exclude):
            return table
    return None


def find_table(page: Page, headers: Sequence[str], exclude: Sequence[str] = ()):
    """返回 (root, table)；root 是该表格所在的 page/frame。"""
    for root in roots(page):
        table = table_by_headers(root, headers, exclude=exclude)
        if table is not None:
            return root, table
    return None, None


def header_texts(table: Locator) -> list[str]:
    out: list[str] = []
    try:
        cells = table.locator("thead th, thead td")
        for i in range(min(cells.count(), 40)):
            try:
                out.append(norm(cells.nth(i).inner_text(timeout=1000)))
            except Exception:
                out.append("")
    except Exception:
        pass
    if not out:
        try:
            row = table.locator("tr").first
            cells = row.locator("th, td")
            for i in range(min(cells.count(), 40)):
                out.append(norm(cells.nth(i).inner_text(timeout=1000)))
        except Exception:
            pass
    return out


def rows_of(table: Locator, min_cells: int = 2) -> list[Locator]:
    out: list[Locator] = []
    try:
        rows = table.locator("tbody tr")
        if not rows.count():
            rows = table.locator("tr")
        total = rows.count()
    except Exception:
        return out
    for i in range(total):
        row = rows.nth(i)
        try:
            if row.locator("td").count() < min_cells:
                continue
            out.append(row)
        except Exception:
            continue
    return out


def row_cells(row: Locator, limit: int = 40) -> list[str]:
    """一次取回整行文本（比逐个单元格 inner_text 快很多，几百行时不至于卡住）。"""
    try:
        tds = row.locator("td, th")
        if not tds.count():
            return []
        values = tds.all_inner_texts()
        return values[:limit]
    except Exception:
        pass
    out: list[str] = []
    try:
        tds = row.locator("td, th")
        for i in range(min(tds.count(), limit)):
            try:
                out.append(tds.nth(i).inner_text(timeout=1200))
            except Exception:
                out.append("")
    except Exception:
        pass
    return out


# --------------------------------------------------------------------------- #
# 快照（排查选择器用）
# --------------------------------------------------------------------------- #
def dump_snapshot(page: Page, base_dir: Path, prefix: str = "snap") -> Optional[Path]:
    """把当前页所有 frame 的 URL / 可见控件 / HTML 存下来，便于排查。"""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = Path(base_dir) / f"{prefix}-{stamp}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        lines: list[str] = [f"page_url: {getattr(page, 'url', '')}", ""]
        for idx, root in enumerate(roots(page)):
            try:
                url = getattr(root, "url", "") or ""
            except Exception:
                url = ""
            lines.append(f"--- frame #{idx}  url={url}")
            try:
                html = root.locator("html").first.inner_html(timeout=5000)
            except Exception as exc:
                html = f"<!-- 读取失败: {exc} -->"
            (folder / f"frame-{idx}.html").write_text(html, encoding="utf-8", errors="replace")
            try:
                info = root.evaluate(
                    """() => {
                        const pick = (sel, attr, textLimit) => Array.from(document.querySelectorAll(sel))
                            .filter(el => el.offsetParent !== null)
                            .slice(0, 200)
                            .map(el => {
                                const o = {tag: el.tagName.toLowerCase()};
                                if (attr) o[attr] = (el.getAttribute(attr) || '').slice(0, 120);
                                o.text = (el.innerText || el.value || '').trim().slice(0, textLimit);
                                o.cls = (el.className && typeof el.className === 'string') ? el.className.slice(0, 80) : '';
                                return o;
                            });
                        return {
                            title: document.title,
                            inputs: pick('input,textarea', 'placeholder', 80),
                            selects: pick('select', 'name', 80),
                            buttons: pick('button,a,[role=button]', 'class', 60),
                            tables: Array.from(document.querySelectorAll('table')).slice(0, 30).map(t =>
                                (t.innerText || '').split('\\n').slice(0, 3).join(' | ').slice(0, 200)),
                        };
                    }"""
                )
                import json as _json

                lines.append(_json.dumps(info, ensure_ascii=False, indent=2))
            except Exception as exc:
                lines.append(f"(evaluate 失败: {exc})")
            lines.append("")
        (folder / "summary.txt").write_text("\n".join(lines), encoding="utf-8", errors="replace")
        return folder
    except Exception:
        return None
