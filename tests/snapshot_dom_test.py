"""用真实页面快照验证选择器（离线，不联网、不点真页面）。

用法：
    python tests/snapshot_dom_test.py "logs/snapshots/no-query-button-20261111-173911"

验证点：
  - 结果表（bootstrap-table：表头/表体分离）能被识别，能读出 通知编号/生产批次号/状态
  - “查询”按钮文字带图标和 &nbsp; 也能点中
  - “信息补录状态”定位到 #declStatusName，而不是通知时间的日期框
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from core.applog import RunLogger  # noqa: E402
from core.config import ensure_dirs, load_config  # noqa: E402
from core.customs import CustomsPortal  # noqa: E402


class Ctl:
    dry_run = True

    def stage(self, text: str) -> None:
        pass

    def ask_user(self, reason: str) -> None:
        pass

    def checkpoint(self) -> None:
        pass

    def snapshot(self, page, prefix: str) -> None:
        pass


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: python tests/snapshot_dom_test.py <快照目录>")
        return 2
    snap = Path(sys.argv[1])
    if not snap.is_absolute():
        snap = ROOT / snap
    frames = sorted(snap.glob("frame-*.html"))
    target = None
    for frame in frames:
        text = frame.read_text(encoding="utf-8", errors="replace")
        if "信息补录状态" in text and "通知编号" in text:
            target = frame
            break
    if target is None:
        print("× 快照里没有包含“信息补录状态”的 frame")
        return 1
    print(f"使用快照：{target}")

    html = target.read_text(encoding="utf-8", errors="replace")
    html = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.S | re.I)

    cfg = load_config()
    dirs = ensure_dirs(cfg)
    log = RunLogger(dirs["log"])
    log.new_run("snap")
    ctl = Ctl()
    failures: list[str] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        print(("  √ " if cond else "  × ") + name + (f"  [{detail}]" if detail and not cond else ""))
        if not cond:
            failures.append(name)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        page.set_content(html, wait_until="domcontentloaded")

        portal = CustomsPortal(page.context, cfg, log, ctl)
        portal.page = page

        root, table = portal._find_list_table(page)
        check("能定位结果表（bootstrap-table 表体）", table is not None)
        records = portal.read_records(page, only_status="暂存")
        check("能读出记录", len(records) > 0, str(len(records)))
        if records:
            first = records[0]
            check("通知编号正确", first.notice.startswith("2026"), first.notice)
            check("生产批次号正确", first.batch.startswith("L2026"), first.batch)
            check("状态识别为暂存", first.status == "暂存", first.status)
            print(f"    第一条：{first.notice} / {first.batch} / {first.status}")

        ctrl = portal._find_status_control(page)
        check("状态控件定位到 #declStatusName", ctrl is not None and ctrl.get_attribute("id") == "declStatusName",
              ctrl.get_attribute("id") if ctrl is not None else "None")

        clicked = False
        try:
            page.evaluate("window.__q = false; document.querySelector('button[onclick*=queryBtnClick]')?.addEventListener('click', () => window.__q = true)")
        except Exception:
            pass
        from core import util

        clicked = util.click_button(page, "查询", timeout_ms=3000)
        check("“查询”按钮可点击", clicked)
        if clicked:
            check("确实触发了查询按钮", bool(page.evaluate("() => !!window.__q")))

        import time as _time

        started = _time.perf_counter()
        ok_submit = util.click_button(page, "提交材料", timeout_ms=5000)
        cost = _time.perf_counter() - started
        check(f"“提交材料”按钮快速命中（{cost:.2f}s）", ok_submit and cost < 1.5, f"{cost:.2f}s")

        page.set_content(
            '<button id="docBtn" class="btn" onclick="window.__doc=1">'
            '<i class="fa fa-file-pdf-o"></i>&nbsp;随附单据</button>'
        )
        started = _time.perf_counter()
        ok_doc = util.click_button_in_page(page, "随附单据", timeout_ms=3000, hint="#docBtn")
        cost = _time.perf_counter() - started
        check(f"“随附单据”(#docBtn) 快速命中（{cost:.2f}s）", ok_doc and cost < 0.8, f"{cost:.2f}s")

        # 还原快照页继续验证状态选择
        page.set_content(html, wait_until="domcontentloaded")

        status_ok = portal._set_status(page)
        check(
            "能在真实 DOM 上选中“暂存”（隐藏代码=1）",
            status_ok
            and page.locator("#declStatus").input_value() == "1"
            and "暂存" in page.locator("#declStatusName").input_value(),
            f"{page.locator('#declStatus').input_value()} / {page.locator('#declStatusName').input_value()}",
        )

        browser.close()

    log.close()
    print()
    if failures:
        print(f"失败 {len(failures)} 项：{failures}")
        return 1
    print("真实快照验证通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
