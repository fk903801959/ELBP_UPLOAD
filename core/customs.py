"""单一窗口「货物申报 → 商品检验 → 出口锂电包装 → 信息补录」页面自动化。

页面特点（按 2026-11 截图的页面结构）：
- 老式 SPA，内容可能在 iframe 内，按钮文字常带空格；
- 列表：通知编号 / 生产批次号 / 出口企业名称 / 海关通知时间 / 信息补录状态，左侧复选框；
- 勾选一行后点「提交材料」，进入「图片材料提交…」标签页；
- 该页有「箱号信息」表格（序号 + 箱号）和「随附单据」弹窗；
- 弹窗里填「箱号序号」、选「随附单据文件类别」（…A1/A2/A3/A4/B1），
  点「添加文件」选文件，再点弹窗内的「上传」。

所有选择器都按“最稳的特征”兜底，找不到时会把页面快照存到 logs/snapshots 并提示人工介入。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from playwright.sync_api import Locator, Page, TimeoutError as PWTimeoutError

from . import util
from .util import norm

CATEGORY_ORDER = ["A1", "A2", "A3", "A4", "B1"]


class CustomsError(RuntimeError):
    """海关页面操作失败，消息可直接展示给用户。"""


@dataclass
class Record:
    notice: str = ""
    batch: str = ""
    status: str = ""
    enterprise: str = ""
    notice_time: str = ""

    @property
    def key(self) -> str:
        return f"{self.notice}|{self.batch}"

    @property
    def title(self) -> str:
        return f"{self.notice or '-'} / {self.batch or '-'}"


@dataclass
class Box:
    seq: str
    box: str
    raw: list[str] = field(default_factory=list)


@dataclass
class Attachment:
    seq: str
    code: str
    name: str
    category_text: str = ""
    row_index: int = -1


class CustomsPortal:
    def __init__(self, ctx, cfg: dict, log, ctl) -> None:
        self.ctx = ctx
        self.cfg = cfg
        self.log = log
        self.ctl = ctl
        self.page: Optional[Page] = None
        self.material_page: Optional[Page] = None
        self.modal: Optional[Locator] = None
        self._status_applied = False
        # 后台模式：不主动把浏览器窗口拉到前台，文件对话框也不抢鼠标
        self.background = bool((cfg.get("browser") or {}).get("background_mode"))
        # 把“选择文件”框挪到屏幕外：默认关闭（个别机型挪走后选不到图，风险大）
        self.mute_dialog = bool((cfg.get("browser") or {}).get("mute_dialog"))
        self._bg_dialog_failures = 0

    # ================================================================== #
    # 进入页面 / 登录
    # ================================================================== #
    def _bring_to_front(self, page: Page) -> None:
        """后台模式下不把窗口拉到前台，避免打断用户正在做的事。"""
        if self.background:
            return
        try:
            page.bring_to_front()
        except Exception:
            pass

    def _restore_window(self, page: Page) -> bool:
        from .browser import set_window_state

        return set_window_state(page, "normal")

    def _minimize_window(self, page: Page) -> bool:
        from .browser import set_window_state

        return set_window_state(page, "minimized")

    def _wake_page(self, page: Page) -> None:
        """页面在后台/最小化时可能被浏览器节流：临时激活一下再最小化。"""
        try:
            page.bring_to_front()
        except Exception:
            return
        util.sleep(0.6)
        if self.background:
            try:
                self._minimize_window(page)
            except Exception:
                pass
        try:
            self.log.warn(
                "箱号信息",
                "箱号表迟迟没有渲染，已临时激活页面（随后恢复最小化）并继续等待。",
            )
        except Exception:
            pass

    def _bg_dialog_fallback(self, page: Page, name: str) -> None:
        """最小化时系统“选择文件”框没出现：还原窗口，并改为前台运行（只还原一次）。"""
        self._bg_dialog_failures += 1
        restored = self._restore_window(page)
        if self.background:
            self.background = False
            # 同步给 Runner：后面别再最小化了（每次还原/最小化会拖慢每一张图）
            try:
                self.cfg["browser"]["background_mode"] = False
            except Exception:
                pass
            self.log.warn(
                "后台模式",
                f"{name} 的“选择文件”窗口在浏览器最小化时不出现（还原窗口"
                f"{'成功' if restored else '失败'}），已改为前台运行："
                "浏览器窗口保持还原，程序仍用窗口消息填框、不移动鼠标；"
                "可把浏览器窗口拖到其他虚拟桌面减少干扰。",
            )
        else:
            self.log.warn(
                "后台模式",
                f"{name} 的“选择文件”窗口没有出现（已还原窗口{'成功' if restored else '失败'}），重试中。",
            )

    def open_entry(self) -> Page:
        url = self.cfg["customs"]["url"]
        page = (
            self._find_page_with_list()
            or self._find_page("swapp.singlewindow.cn")
            or self._find_page("singlewindow.cn")
        )
        if page is None:
            self.log.step("打开页面", f"打开单一窗口：{url}")
            page = self.ctx.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=90000)
            except Exception as exc:
                raise CustomsError(
                    f"打不开单一窗口页面：{exc}\n请确认网络/VPN 正常，或先在浏览器里手动打开该地址。"
                ) from exc
        else:
            self.log.info("打开页面", "复用已打开的海关页面")
        self.page = page
        self._bring_to_front(page)
        util.sleep(1200)

        if self._login_required(page):
            self.log.warn("登录", "未检测到登录态")
            self.ctl.ask_user(
                "海关系统看起来还没有登录。\n"
                "请在已打开的浏览器窗口中插入电子口岸卡并完成登录（含短信/证书口令），"
                "登录成功后回到本页面点击“继续”。"
            )
            if self._login_required(page):
                raise CustomsError("仍未检测到登录态，请确认浏览器中已登录单一窗口。")

        # 登录后可能弹出“卡口令强度较低”提示，先点掉再继续
        self._dismiss_notice(page, timeout_ms=2500)
        self._goto_entry(page)
        return self.page or page

    def _dismiss_notice(self, page: Page, timeout_ms: int = 2000) -> bool:
        """关掉登录后弹出的“修改密码/卡口令强度较低”提示。"""
        def _find():
            for root in util.roots(page):
                try:
                    loc = root.get_by_text("已了解", exact=False)
                    for i in range(min(loc.count(), 10)):
                        el = loc.nth(i)
                        try:
                            if el.is_visible():
                                return el
                        except Exception:
                            continue
                except Exception:
                    continue
            return None

        el = util.poll(_find, timeout_ms, 250)
        if el is None:
            return False
        clicked = False
        try:
            el.click(timeout=4000)
            clicked = True
        except Exception:
            try:
                el.click(timeout=3000, force=True)
                clicked = True
            except Exception:
                clicked = False
        if clicked:
            util.sleep(800)
            self.log.info("登录提示", "已点击「已了解，继续访问应用系统」")
        return clicked

    def _find_page(self, url_part: str) -> Optional[Page]:
        for page in reversed(self.ctx.pages):
            try:
                if url_part in (page.url or ""):
                    return page
            except Exception:
                continue
        return None

    def _looks_material_page(self, page: Page) -> bool:
        """是否为“图片材料提交”页（有随附单据按钮 / 箱号LOTID 表头）。"""
        for frame in util.roots(page):
            try:
                if frame.locator("#docBtn").count():
                    return True
            except Exception:
                pass
            try:
                if frame.get_by_text("箱号LOTID", exact=False).count():
                    return True
            except Exception:
                pass
            try:
                if frame.get_by_text("箱号信息", exact=False).count():
                    return True
            except Exception:
                pass
        return False

    def _find_page_with_list(self) -> Optional[Page]:
        """优先挑“已经停在信息补录列表”的标签页，别被材料提交页带偏。"""
        for page in reversed(self.ctx.pages):
            try:
                if "singlewindow" not in (page.url or ""):
                    continue
            except Exception:
                continue
            try:
                if self._find_list_table(page)[1] is not None:
                    return page
            except Exception:
                continue
        return None

    def _login_required(self, page: Page) -> bool:
        try:
            current = (page.url or "").lower()
            if "login" in current or "/cas/" in current:
                return True
        except Exception:
            pass
        if self._find_list_table(page)[1] is not None:
            return False
        # 已经在业务页面（如图片材料提交页）上，就不要再判成“未登录”
        if self._looks_material_page(page):
            return False
        text = util.page_text(page, 6000)
        if not text.strip():
            return True
        has_login_word = ("登录" in text) or ("登 录" in text)
        has_secret_word = ("密码" in text) or ("口令" in text) or ("证书" in text)
        return has_login_word and has_secret_word

    ENTRY_MENUID = "elbp001pre05"
    ENTRY_TITLE = "信息补录"
    ENTRY_HREF_HINT = "reUploadQuery"
    DEFAULT_ENTRY_URL = (
        "https://swapp.singlewindow.cn/elbpwebserver/sw/elbp/view/reUploadQuery"
        "?ngBasePath=https%3A%2F%2Fswapp.singlewindow.cn%3A443%2Felbpwebserver%2F"
    )

    def _goto_entry(self, page: Page) -> None:
        self.page = page
        self._dismiss_notice(page, timeout_ms=600)
        if self._list_ready(page):
            self.log.info("进入页面", "已在信息补录列表页")
            return

        # 0) 最常见：单窗口是多标签页，“图片材料提交”在前面，先切回「信息补录」标签
        if self._switch_to_list_tab(page):
            self.log.info("进入页面", "已切回「信息补录」标签页")
            return

        # 1) 首选：按 menuid / title / data-href 精确定位菜单（比按文本稳）
        self.ctl.stage("进入菜单：信息补录")
        if self._click_entry_menu(page) and self._wait_list(12000):
            self.log.info("进入页面", "已通过菜单元素进入「信息补录」")
            return
        self.log.warn("进入页面", "没有直接找到「信息补录」菜单项，尝试逐级展开")

        # 2) 逐级展开父菜单（按 title 属性定位，不依赖文字是否被折行）
        parents = [
            name
            for name in (self.cfg["customs"].get("menu_path") or [])
            if name and name != self.ENTRY_TITLE
        ]
        for name in parents:
            self.ctl.stage(f"展开菜单：{name}")
            if self._click_menu_title(page, name):
                self.log.info("进入页面", f"已展开菜单：{name}")
            else:
                self.log.warn("进入页面", f"没有找到菜单项：{name}")
            util.sleep(700)
            if self._click_entry_menu(page) and self._wait_list(10000):
                self.log.info("进入页面", "已通过菜单元素进入「信息补录」")
                return

        # 3) 兜底：直接打开菜单的 data-href（新标签页，不动用户当前窗口）
        self.log.warn("进入页面", "菜单点击失败，改为直接打开「信息补录」页面地址")
        self.ctl.stage("直接打开信息补录页面")
        if self._open_entry_url(page) and self._wait_list(15000):
            self.log.ok("进入页面", "已直接打开「信息补录」列表页")
            return

        self.log.warn("进入页面", "自动进入信息补录列表失败，等待人工操作")
        self.ctl.ask_user(
            "没有自动进入“信息补录”列表页。\n"
            "请在浏览器里手动依次点击：货物申报 → 商品检验 → 出口锂电包装 → 信息补录，"
            "看到“通知编号 / 生产批次号”列表后点击“继续”。"
        )
        if not self._wait_list(30000):
            self._snapshot(page, "entry-failed")
            raise CustomsError("仍然没有找到信息补录列表，请先手动进入该页面再重新开始。")

    # ------------------------------------------------------------------ #
    # 菜单定位
    # ------------------------------------------------------------------ #
    def _entry_selectors(self) -> list[str]:
        return [
            f'a[menuid="{self.ENTRY_MENUID}"]',
            f'a.J_menuItem[title="{self.ENTRY_TITLE}"]',
            f'a[title="{self.ENTRY_TITLE}"]',
            f'a[data-href*="{self.ENTRY_HREF_HINT}"]',
        ]

    def _first_visible(self, page: Page, selectors: list[str]) -> Optional[Locator]:
        for root in util.roots(page):
            for selector in selectors:
                try:
                    loc = root.locator(selector)
                    total = min(loc.count(), 8)
                except Exception:
                    continue
                for i in range(total):
                    el = loc.nth(i)
                    try:
                        if el.is_visible():
                            return el
                    except Exception:
                        continue
        return None

    def _click_menu_el(self, el: Locator) -> bool:
        """菜单是 jQuery 绑定的，JS click 最稳；失败再退回 Playwright 点击。"""
        try:
            el.scroll_into_view_if_needed(timeout=1500)
        except Exception:
            pass
        try:
            el.evaluate("node => node.click()")
            return True
        except Exception:
            pass
        try:
            el.click(timeout=2500, force=True)
            return True
        except Exception:
            return False

    def _click_entry_menu(self, page: Page) -> bool:
        # 首选 menuid：即使子菜单被折叠（display:none），JS click 也能触发 SPA 打开标签页
        for root in util.roots(page):
            try:
                loc = root.locator(f'a[menuid="{self.ENTRY_MENUID}"]')
                if loc.count() and self._click_menu_el(loc.first):
                    util.sleep(600)
                    self._follow_new_page()
                    return True
            except Exception:
                continue

        el = self._first_visible(page, self._entry_selectors())
        if el is None:
            return False
        if self._click_menu_el(el):
            util.sleep(600)
            self._follow_new_page()
            return True
        return False

    def _click_menu_title(self, page: Page, name: str) -> bool:
        selectors = [
            f'a[title="{name}"]',
            f'li[title="{name}"] > a',
            f'a.J_menuItem[title="{name}"]',
            f'[data-title="{name}"]',
        ]
        el = self._first_visible(page, selectors)
        if el is None:
            for root in util.roots(page):
                if util.click_text(root, name, exact=False, timeout_ms=1500):
                    return True
            return False
        return self._click_menu_el(el)

    def _entry_href(self, page: Page) -> str:
        expr = (
            "() => { const a = document.querySelector("
            f"'a[data-href*=\"{self.ENTRY_HREF_HINT}\"]');"
            " return a ? a.getAttribute('data-href') : ''; }"
        )
        for root in util.roots(page):
            try:
                href = (root.evaluate(expr) or "").strip()
            except Exception:
                continue
            if href:
                from urllib.parse import urljoin

                return urljoin(page.url or "", href)
        return ""

    def _open_entry_url(self, page: Page) -> bool:
        url = self._entry_href(page) or (
            self.cfg["customs"].get("entry_url") or self.DEFAULT_ENTRY_URL
        )
        try:
            new_page = self.ctx.new_page()
            new_page.goto(url, wait_until="domcontentloaded", timeout=30000)
            self.page = new_page
            self.log.info("进入页面", f"已打开：{url[:120]}")
            return True
        except Exception as exc:
            self.log.warn("进入页面", f"直接打开页面失败：{exc}")
            return False

    def _list_ready(self, page: Optional[Page] = None) -> bool:
        page = page or self.page
        if page is None:
            return False
        return self._find_list_table(page)[1] is not None

    LIST_TAB_SELECTORS = [
        'a.J_menuTab[title="信息补录"]',
        'li[title="信息补录"] a.J_menuTab',
        '.J_menuTabs a[title="信息补录"]',
        '#tabCont a[title="信息补录"]',
        'a[title="信息补录"]',
        '.J_menuTab:has-text("信息补录")',
        '#tabCont .J_menuTab:has-text("信息补录")',
        '.J_menuTabs li:has-text("信息补录")',
    ]

    def _switch_to_list_tab(self, page: Page) -> bool:
        """当前停在其他标签页（如“图片材料提交”）时，切回「信息补录」标签页。

        单窗口是一个页面里挂多个 iframe 标签页，切换后列表数据仍在。
        """
        el = self._first_visible(page, self.LIST_TAB_SELECTORS)
        if el is None:
            return False
        if not self._click_menu_el(el):
            return False
        util.sleep(500)
        return self._wait_list(8000)

    def _wait_list(self, timeout_ms: int) -> bool:
        """等列表出现：当前页面没有时，再扫一遍其它已打开的海关标签页。"""

        def _check() -> bool:
            if self._list_ready(self.page):
                return True
            for other in self.ctx.pages:
                if other is self.page:
                    continue
                try:
                    if "singlewindow" not in (other.url or ""):
                        continue
                except Exception:
                    continue
                if self._find_list_table(other)[1] is not None:
                    self.page = other
                    return True
            return False

        if util.poll(_check, timeout_ms, 250):
            return True
        return self._list_ready()

    def _follow_new_page(self) -> None:
        newest = self._newest_page()
        if newest is None or newest is self.page:
            return
        try:
            # 只有确实像“信息补录列表页”的页面才切过去，避免被材料页带偏
            if self._find_list_table(newest)[1] is not None or self.ENTRY_HREF_HINT in (
                newest.url or ""
            ):
                self.page = newest
        except Exception:
            pass

    def _newest_page(self) -> Page:
        pages = []
        for page in self.ctx.pages:
            try:
                if "singlewindow" in (page.url or ""):
                    pages.append(page)
            except Exception:
                continue
        return pages[-1] if pages else self.page

    # ================================================================== #
    # 查询
    # ================================================================== #
    def query(self, batch_no: str = "") -> int:
        page = self.page
        assert page is not None
        self.ctl.stage("设置查询条件")
        root, table = self._find_list_table(page)
        if table is None:
            self._goto_entry(page)
            page = self.page or page  # 可能切到了别的标签页
            root, table = self._find_list_table(page)
        if table is None:
            raise CustomsError("找不到信息补录列表表格。")

        self._set_batch_no(root, batch_no)
        status_ok = self._set_status(root)
        time_ok = self._set_time_range(root)

        if status_ok:
            self.log.info("设置查询条件", f"信息补录状态已设为「{self.cfg['customs']['status_value']}」")
        else:
            # 不阻塞：查询后按“暂存”在本地过滤，避免整批任务卡住
            self.log.warn(
                "设置查询条件",
                f"“信息补录状态”没能自动选中「{self.cfg['customs']['status_value']}」，"
                "将照常查询，并在结果里只保留“暂存”记录",
            )
            self._snapshot(page, "filter-status-failed")
        if not time_ok:
            self.log.warn("设置查询条件", "时间范围未能自动选择，继续查询")

        self._status_applied = status_ok
        self.ctl.stage("查询暂存批次")
        self._dismiss_notice(page, timeout_ms=400)
        before = self._table_signature(table)
        clicked = util.click_button(root, "查询", timeout_ms=8000) or util.click_button_in_page(
            page, "查询", timeout_ms=3000
        )
        if not clicked:
            self._snapshot(page, "no-query-button")
            raise CustomsError("找不到「查询」按钮。")
        util.poll(lambda: self._table_signature(self._find_list_table(page)[1]) != before, 12000)
        util.sleep(800)

        rows = self.read_records(page, only_status=self.cfg["customs"]["status_value"])
        self.log.ok("查询", f"查询完成，共 {len(rows)} 条“暂存”记录")

        # 结果分页时提示（避免只处理了第一页却以为全做完了）
        try:
            info = root.locator(".pagination-info").first.inner_text(timeout=1200)
            match = re.search(r"总共\s*(\d+)\s*条", info or "")
            if match:
                total = int(match.group(1))
                if total > len(rows):
                    self.log.warn(
                        "查询",
                        f"列表共 {total} 条，当前页只读取到 {len(rows)} 条；"
                        "如需一次处理更多，请在页面上把“每页显示”调到最大后重跑",
                    )
        except Exception:
            pass
        return len(rows)

    # ------------------------------------------------------------------ #
    # 查询条件：按“标签文字”定位控件（不依赖 id/class）
    # ------------------------------------------------------------------ #
    def _control_by_label(self, root, label: str) -> Optional[Locator]:
        """找到与标签同一行、位于其右侧最近的输入控件（input/select/textarea）。"""
        try:
            found = root.evaluate(
                """(labelText) => {
                    document.querySelectorAll('[data-elbp-ctrl]').forEach(e => e.removeAttribute('data-elbp-ctrl'));
                    const labels = Array.from(document.querySelectorAll('td,th,label,span,div,dt'))
                        .filter(n => (n.innerText || '').trim() === labelText)
                        .filter(n => {
                            const r = n.getBoundingClientRect();
                            return r.width > 2 && r.height > 2;
                        });
                    if (!labels.length) return false;
                    labels.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
                    const lb = labels[0].getBoundingClientRect();

                    const controls = Array.from(document.querySelectorAll('input,select,textarea')).filter(el => {
                        const r = el.getBoundingClientRect();
                        const st = getComputedStyle(el);
                        return r.width > 2 && r.height > 2 && st.visibility !== 'hidden'
                            && st.display !== 'none' && (el.type || '') !== 'hidden';
                    });
                    let best = null, bestScore = Infinity;
                    for (const el of controls) {
                        // 状态框不可能是日期/时间控件，直接排除（避免误写进“通知时间”）
                        if (/time|date/i.test(el.id || '') || /time|date/i.test(el.name || '')) continue;
                        const r = el.getBoundingClientRect();
                        const cy = (r.top + r.bottom) / 2;
                        if (cy < lb.top - 10 || cy > lb.bottom + 10) continue;   // 同一行
                        if (r.left < lb.right - 80) continue;                    // 在标签右侧
                        const score = (r.left - lb.right) + Math.abs(cy - (lb.top + lb.bottom) / 2) * 2;
                        if (score < bestScore) { bestScore = score; best = el; }
                    }
                    if (!best) return false;
                    best.setAttribute('data-elbp-ctrl', '1');
                    return true;
                }""",
                label,
            )
        except Exception:
            return None
        if not found:
            return None
        try:
            loc = root.locator("[data-elbp-ctrl='1']").first
            return loc if loc.count() else None
        except Exception:
            return None

    @staticmethod
    def _control_value(ctrl: Locator) -> str:
        try:
            tag = ctrl.evaluate("e => e.tagName.toLowerCase()")
        except Exception:
            return ""
        try:
            if tag in ("input", "textarea"):
                return norm(ctrl.input_value())
            if tag == "select":
                return norm(ctrl.evaluate("e => e.options[e.selectedIndex] ? e.options[e.selectedIndex].text : ''"))
            return norm(ctrl.inner_text())
        except Exception:
            return ""

    def _pick_option_for(self, root, text: str, timeout_ms: int = 4000, mode: str = "exact") -> Optional[Locator]:
        """在弹出层里找选项。

        mode="exact"  ：去掉“数字-”前缀后完全相等（箱号序号 12、35…）
        mode="prefix" ：以代码开头（类别 A1-包装外观…）
        同时排除结果表格里的同名单元格。
        """

        # Locator 的 evaluate 会把元素作为第一个参数传入，这里统一提升到 Page
        scope = getattr(root, "page", root)

        def _find():
            try:
                hit = scope.evaluate(
                    """([text, mode]) => {
                        document.querySelectorAll('[data-elbp-pick]').forEach(e => e.removeAttribute('data-elbp-pick'));
                        const clean = (s) => String(s || '')
                            .replace(/^\\s*\\d+\\s*[-–—.、]\\s*/, '')
                            .replace(/\\s+/g, '')
                            .trim();
                        const target = clean(text);
                        const resultTables = Array.from(document.querySelectorAll('table'))
                            .filter(t => (t.innerText || '').includes('通知编号') || (t.innerText || '').includes('生产批次号'));
                        const inResult = (n) => resultTables.some(t => t.contains(n));
                        const nodes = Array.from(document.querySelectorAll(
                            'li,dd,[role=option],[class*=option],[class*=Option],[class*=opt],[class*=item],'
                            + '[class*=dropdown] div,[class*=dropdown] span,[class*=Dropdown] div'
                        ));
                        const hits = nodes.filter(n => {
                            const t = clean(n.innerText);
                            if (!t) return false;
                            const matched = mode === 'prefix' ? t.startsWith(target) : t === target;
                            if (!matched) return false;
                            if (inResult(n)) return false;
                            if (n.querySelector('table')) return false;
                            const r = n.getBoundingClientRect();
                            const st = getComputedStyle(n);
                            return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none';
                        });
                        if (!hits.length) return false;
                        const preferred = hits.filter(n => n.closest('.autocompleter,[class*=dropdown],[class*=select],[class*=Select]'));
                        const pool = preferred.length ? preferred : hits;
                        const el = pool[pool.length - 1];
                        el.setAttribute('data-elbp-pick', '1');
                        return true;
                    }""",
                    [text, mode],
                )
            except Exception:
                return None
            if not hit:
                return None
            try:
                loc = scope.locator("[data-elbp-pick='1']").first
                return loc if loc.count() else None
            except Exception:
                return None

        return util.poll(_find, timeout_ms, 300)

    @staticmethod
    def _js_set_value(ctrl: Locator, value: str) -> None:
        ctrl.evaluate(
            """(el, v) => {
                const proto = el.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
                const desc = Object.getOwnPropertyDescriptor(proto, 'value');
                if (desc && desc.set) desc.set.call(el, v); else el.value = v;
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
                el.dispatchEvent(new Event('blur', { bubbles: true }));
            }""",
            value,
        )

    def _select_option(self, ctrl: Locator, value: str) -> bool:
        try:
            options = ctrl.locator("option")
            for i in range(options.count()):
                opt = options.nth(i)
                if norm(opt.inner_text()) == norm(value):
                    val = opt.get_attribute("value")
                    ctrl.select_option(value=val if val is not None else norm(value))
                    util.sleep(400)
                    return value in self._control_value(ctrl) or True
        except Exception:
            pass
        return False

    def _status_code(self) -> str:
        return str(self.cfg["customs"].get("status_code") or "").strip()

    def _status_is_ok(self, root, ctrl: Locator, value: str) -> bool:
        """显示文字含“暂存”，且隐藏域代码等于配置代码，才算真的选中。"""
        display = self._control_value(ctrl)
        if not display or value not in display:
            return False
        try:
            has_hidden = root.locator("#declStatus").count() > 0
        except Exception:
            has_hidden = False
        if not has_hidden:
            # 没有隐藏域时，页面提交的就是显示值
            return True
        code = self._status_code()
        if code:
            return self._status_hidden_value(root) == code
        return bool(self._status_hidden_value(root))

    def _force_status(self, root, ctrl: Locator, text: str, code: str) -> None:
        """直接写隐藏代码 + 显示文本（页面 queryBtnClick 只读 #declStatus）。"""
        try:
            hidden = root.locator("#declStatus").first
            if hidden.count():
                hidden.evaluate(
                    "(el, v) => { el.value = v; el.dispatchEvent(new Event('change', {bubbles: true})); }",
                    code,
                )
        except Exception:
            pass
        try:
            ctrl.evaluate(
                """(el, v) => {
                    const desc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
                    if (desc && desc.set) desc.set.call(el, v); else el.value = v;
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                }""",
                text,
            )
        except Exception:
            pass

    def _set_status(self, root) -> bool:
        value = self.cfg["customs"]["status_value"]
        code = self._status_code()

        ctrl = self._find_status_control(root)
        if ctrl is None:
            self.log.warn("设置查询条件", "找不到“信息补录状态”输入框")
            return False
        if self._status_is_ok(root, ctrl, value):
            return True

        try:
            desc = ctrl.evaluate(
                "e => e.tagName + '#' + (e.id||'') + '.' + (typeof e.className === 'string' ? e.className : '')"
            )
        except Exception:
            desc = ""

        # 1) 走下拉：点开 → 点「1-暂存」这类选项（先 hover 再点，兼容插件的选中索引）
        scope = getattr(root, "page", root)
        for _ in range(2):
            try:
                ctrl.scroll_into_view_if_needed(timeout=2000)
            except Exception:
                pass
            try:
                ctrl.click(timeout=3000)
                util.sleep(300)
            except Exception:
                try:
                    ctrl.focus()
                except Exception:
                    pass

            # A) 列表已打开：直接 mousedown 精确项（插件只认 mousedown）
            if self._js_pick_item(scope, value, "exact"):
                util.sleep(300)
                if self._status_is_ok(root, ctrl, value):
                    self.log.ok("设置查询条件", f"已选中「{value}」（控件 {desc[:60]}）")
                    return True

            # B) 输入关键字过滤后再选
            try:
                ctrl.fill("")
                self._type_text(ctrl, value)
                util.sleep(600)
            except Exception:
                pass
            if self._js_pick_item(scope, value, "exact"):
                util.sleep(300)
                if self._status_is_ok(root, ctrl, value):
                    self.log.ok("设置查询条件", f"已选中「{value}」（控件 {desc[:60]}）")
                    return True

            # C) 回车确认
            try:
                ctrl.press("Enter")
                util.sleep(300)
                if self._status_is_ok(root, ctrl, value):
                    self.log.ok("设置查询条件", f"已选中「{value}」（控件 {desc[:60]}）")
                    return True
            except Exception:
                pass

            if self._control_value(ctrl):
                self.log.warn(
                    "设置查询条件",
                    f"点了「{value}」但当前是「{self._control_value(ctrl)}」"
                    f"（代码 {self._status_hidden_value(root) or '空'}），重试",
                )

        # 2) 直接按页面契约写值：queryBtnClick 只读 #declStatus
        if code:
            try:
                self._force_status(root, ctrl, value, code)
                util.sleep(300)
                if self._status_is_ok(root, ctrl, value):
                    self.log.ok("设置查询条件", f"已写入状态「{value}」（代码 {code}）")
                    return True
            except Exception:
                pass

        # 3) 仍然失败：清空状态条件，绝不带着错的状态去查询
        try:
            self._force_status(root, ctrl, "", "")
            util.sleep(200)
        except Exception:
            pass
        self.log.warn(
            "设置查询条件",
            "状态未能选中，已清空该条件（避免按错状态查询）；查询后会按“暂存”本地过滤",
        )
        return False

    def _find_status_control(self, root) -> Optional[Locator]:
        """真实页面的状态框是 #declStatusName（jQuery autocompleter 组件）。"""
        for selector in ("#declStatusName", "input[name='declStatusName']"):
            try:
                loc = root.locator(selector).first
                if loc.count() and loc.is_visible():
                    return loc
            except Exception:
                pass
        loc = self._control_by_label(root, "信息补录状态")
        if loc is not None:
            return loc
        return self._find_status_input(root, "")

    @staticmethod
    def _status_hidden_value(root) -> str:
        """#declStatus 是提交时真正使用的状态代码，非空说明选上了。"""
        for selector in ("#declStatus", "input[name='declStatus']"):
            try:
                loc = root.locator(selector).first
                if loc.count():
                    return (loc.input_value() or "").strip()
            except Exception:
                continue
        return ""

    @staticmethod
    def _type_text(ctrl: Locator, text: str) -> None:
        try:
            ctrl.press_sequentially(text, delay=80)
        except Exception:
            try:
                ctrl.type(text, delay=80)
            except Exception:
                try:
                    ctrl.fill(text)
                except Exception:
                    pass

    def _find_status_input(self, root, value: str) -> Optional[Locator]:
        try:
            inputs = root.locator("input")
            total = min(inputs.count(), 40)
        except Exception:
            return None
        for i in range(total):
            inp = inputs.nth(i)
            try:
                if not inp.is_visible():
                    continue
                placeholder = inp.get_attribute("placeholder") or ""
                title = inp.get_attribute("title") or ""
                current = inp.input_value() or ""
            except Exception:
                continue
            if value and value in current:
                return inp
            if ("状态" in placeholder) or ("状态" in title):
                return inp
        return None

    def _set_batch_no(self, root, value: str) -> None:
        """填写「生产批次号」；同时清掉通知编号/出口企业，避免沿用上次条件。"""
        for selector in ("#nnNo", "#inputEtpsScc"):
            try:
                field = root.locator(selector).first
                if field.count():
                    field.fill("")
            except Exception:
                pass

        try:
            inp = root.locator("#proBatchNumber").first
            if not inp.count():
                inp = root.locator("input[name='proBatchNumber']").first
            if not inp.count():
                self.log.warn("设置查询条件", "找不到「生产批次号」输入框")
                return
            inp.fill(value or "")
            util.sleep(150)
            if value and norm(inp.input_value()) != norm(value):
                inp.evaluate(
                    """(el, v) => {
                        const desc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
                        if (desc && desc.set) desc.set.call(el, v); else el.value = v;
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                        el.dispatchEvent(new Event('change', { bubbles: true }));
                    }""",
                    value,
                )
                util.sleep(100)
            if value:
                self.log.info("设置查询条件", f"生产批次号：{value}")
        except Exception:
            pass

    def _set_time_range(self, root) -> bool:
        cfg = self.cfg["customs"]
        mode = str(cfg.get("time_mode") or "preset").lower()

        # 自定义日期范围（配置页设置，YYYY-MM-DD）
        if mode == "custom":
            start = str(cfg.get("date_start") or "").strip()
            end = str(cfg.get("date_end") or "").strip()
            if not (start and end):
                self.log.warn("设置查询条件", "自定义时间范围缺少开始或结束日期")
                return False
            ok_start = self._set_date(root, "#startTimeStr", start)
            ok_end = self._set_date(root, "#endTimeStr", end)
            if ok_start and ok_end:
                self.log.info("设置查询条件", f"通知时间：{start} 至 {end}")
                return True
            self.log.warn("设置查询条件", f"自定义日期未能写入（开始 {start} / 结束 {end}）")
            return False

        value = cfg["time_range"]
        # 真实页面的单选项文字带 &nbsp;（<span>&nbsp;三个月</span>），精确匹配会失败
        el = util.find_text(root, value, exact=True, timeout_ms=1200)
        if el is None:
            el = util.find_text(root, value, exact=False, timeout_ms=2000)
        if el is None:
            return False
        try:
            checked = el.evaluate(
                """e => {
                    const scope = e.closest('label') || e.parentElement || e;
                    const box = scope.querySelector('input[type=radio],input[type=checkbox]');
                    if (box) return !!box.checked;
                    return /(checked|active|selected|current)/i.test(String(scope.className || ''));
                }"""
            )
            if checked:
                return True
        except Exception:
            pass
        try:
            el.click(timeout=4000)
            util.sleep(400)
            return True
        except Exception:
            return util.click_text(root, value, exact=False, timeout_ms=3000)

    @staticmethod
    def _set_date(root, selector: str, value: str) -> bool:
        """写入通知时间（开始/结束），兼容 laydate 只读输入框。"""
        try:
            inp = root.locator(selector).first
            if not inp.count():
                return False
            if norm(inp.input_value()) == norm(value):
                return True
            try:
                inp.click(timeout=2000)
            except Exception:
                pass
            try:
                inp.fill(value)
            except Exception:
                inp.evaluate(
                    """(el, v) => {
                        const desc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
                        if (desc && desc.set) desc.set.call(el, v); else el.value = v;
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                        el.dispatchEvent(new Event('change', { bubbles: true }));
                        el.dispatchEvent(new Event('blur', { bubbles: true }));
                    }""",
                    value,
                )
            util.sleep(150)
            try:
                inp.press("Escape")
            except Exception:
                pass
            util.sleep(150)
            return norm(inp.input_value()) == norm(value)
        except Exception:
            return False

    # ================================================================== #
    # 记录
    # ================================================================== #
    def read_records(self, page: Optional[Page] = None, only_status: str = "") -> list[Record]:
        page = page or self.page
        assert page is not None
        root, table = self._find_list_table(page)
        if table is None:
            return []
        out: list[Record] = []
        for row in util.rows_of(table, min_cells=3):
            cells = [util.norm(c) for c in util.row_cells(row)]
            if not cells:
                continue
            rec = Record(
                notice=self._pick_notice(cells),
                batch=self._pick_batch(cells),
                status=self._pick_status(cells),
                enterprise=self._pick_by_regex(cells, r".+公司|.+厂"),
                notice_time=self._pick_by_regex(cells, r"\d{4}-\d{2}-\d{2}"),
            )
            if not (rec.notice or rec.batch):
                continue
            # 只处理“暂存”（状态列识别不到时不过滤，避免误伤）
            if only_status and rec.status and rec.status != only_status:
                continue
            out.append(rec)
        return out

    @staticmethod
    def _pick_by_regex(cells: list[str], pattern: str) -> str:
        for cell in cells:
            if cell and re.search(pattern, cell):
                return cell
        return ""

    @staticmethod
    def _pick_notice(cells: list[str]) -> str:
        for cell in cells:
            if re.fullmatch(r"\d{14,40}", cell or ""):
                return cell
        return ""

    @staticmethod
    def _pick_batch(cells: list[str]) -> str:
        for cell in cells:
            if re.fullmatch(r"[A-Za-z]{1,4}\d{8,40}", cell or ""):
                return cell
        return ""

    @staticmethod
    def _pick_status(cells: list[str]) -> str:
        for cell in reversed(cells):
            if cell in ("暂存", "已申报", "已受理", "退单", "待补录", "已完成", "审核中"):
                return cell
        return ""

    def select_record(self, record: Record) -> bool:
        page = self.page
        assert page is not None
        root, table = self._find_list_table(page)
        if table is None:
            raise CustomsError("找不到信息补录列表表格。")
        self.clear_selection(table)

        for row in util.rows_of(table, min_cells=3):
            cells = [util.norm(c) for c in util.row_cells(row)]
            if record.notice and record.notice in cells or (record.batch and record.batch in cells):
                if self._check_row(row):
                    self.log.info("勾选记录", f"已勾选：{record.title}")
                    util.sleep(600)
                    return True
                self.log.warn("勾选记录", f"勾选失败：{record.title}")
                return False
        self.log.warn("勾选记录", f"列表中已找不到：{record.title}")
        return False

    def clear_selection(self, table: Locator) -> None:
        try:
            boxes = table.locator("tbody input[type='checkbox']")
            for i in range(min(boxes.count(), 200)):
                box = boxes.nth(i)
                try:
                    if box.is_visible() and box.is_checked():
                        box.click()
                except Exception:
                    continue
        except Exception:
            pass

    def _check_row(self, row: Locator) -> bool:
        # 1) 标准 checkbox
        try:
            box = row.locator("input[type='checkbox']").first
            if box.count():
                if not box.is_checked():
                    box.click(force=True)
                if box.is_checked():
                    return True
                # bootstrap-table 选中后会行加 selected 类
                if row.evaluate("e => e.classList.contains('selected')"):
                    return True
        except Exception:
            pass
        # 2) 自定义 checkbox（iView / Element 等）
        for selector in ("[class*='checkbox']", "td:first-child", "td:first-child *"):
            try:
                el = row.locator(selector).first
                if el.count():
                    el.click(force=True)
                    try:
                        if row.evaluate("e => e.classList.contains('selected')"):
                            return True
                    except Exception:
                        pass
                    return True
            except Exception:
                continue
        return False

    def _table_signature(self, table: Optional[Locator]) -> str:
        if table is None:
            return ""
        try:
            text = table.inner_text(timeout=2000)
        except Exception:
            return ""
        return str(len(util.norm(text)))

    # ================================================================== #
    # 提交材料 → 图片材料提交页
    # ================================================================== #
    def submit_material(self, record: Record) -> Page:
        page = self.page
        assert page is not None
        self.ctl.stage("提交材料")
        before_pages = {id(p) for p in self.ctx.pages}
        if not util.click_button_in_page(page, "提交材料", timeout_ms=8000):
            self._snapshot(page, "no-submit-button")
            raise CustomsError("找不到「提交材料」按钮。")

        material = self._wait_material_page(page, before_pages, 30000)
        if material is None:
            self._snapshot(page, "no-material-page")
            raise CustomsError(
                "点击「提交材料」后没有出现图片材料提交页面。可能是未勾选记录，或页面响应超时。"
            )
        self.material_page = material
        self.modal = None  # 新标签页：不要沿用上一个批次的弹窗句柄
        self.log.ok("提交材料", f"已进入图片材料提交页：{record.title}")
        return material

    def _wait_material_page(self, list_page: Page, before_ids: set[int], timeout_ms: int) -> Optional[Page]:
        def _looks_material(target: Page) -> bool:
            # 图片材料提交页有 #docBtn（随附单据），比全文搜索快得多
            for frame in util.roots(target):
                try:
                    if frame.locator("#docBtn").count():
                        return True
                except Exception:
                    continue
            try:
                if util.page_has_text(target, "随附单据") or util.page_has_text(target, "箱号序号"):
                    return True
            except Exception:
                pass
            return False

        def _find():
            for page in self.ctx.pages:
                if id(page) in before_ids:
                    continue
                if _looks_material(page):
                    return page
            if _looks_material(list_page):
                return list_page
            return None

        return util.poll(_find, timeout_ms, interval_ms=300)

    # 「箱号LOTID」这类表头在不同版本里不一样，按前缀识别即可
    _BOX_HEADER_BAD = ("箱号序号", "文件名称", "类别")
    # 箱号两种形态：ASKDNN50G44501540（字母+数字）、229023648523（纯数字 LOTID）
    _BOX_CELL_RE = re.compile(r"^(?=.*\d)[A-Za-z0-9\-]{8,40}$")
    _SEQ_CELL_RE = re.compile(r"^\d{1,6}$")

    def _iter_visible_tables(self, page: Page, include_hidden: bool = False):
        for root in util.roots(page):
            try:
                tables = root.locator("table")
                total = min(tables.count(), 80)
            except Exception:
                continue
            for i in range(total):
                table = tables.nth(i)
                if not include_hidden:
                    try:
                        if not table.is_visible():
                            continue
                    except Exception:
                        continue
                yield root, i, table

    def _header_names(self, table: Locator) -> list[str]:
        try:
            return [util.norm(h) for h in util.header_texts(table)]
        except Exception:
            return []

    @staticmethod
    def _col_pos(headers: list[str], prefix: str, bad: tuple[str, ...] = ()) -> Optional[int]:
        """按前缀找列：'箱号' 也能匹配 '箱号LOTID'。"""
        for pos, name in enumerate(headers):
            if not name or not name.startswith(prefix):
                continue
            if any(name.startswith(word) for word in bad):
                continue
            return pos
        return None

    def _table_box_rows(self, table: Locator) -> tuple[int, int]:
        """返回 (数据行数, 像箱号的行数)。只看前 60 行，避免大表格拖慢判断。

        按单元格判断，而不是整行文字：箱号可能是 ASKDNN50G44501540，
        也可能是纯数字 LOTID（229023648523），后者以前会被误判成 0 行。
        """
        rows = util.rows_of(table, min_cells=1)
        total = len(rows)
        box_rows = 0
        for row in rows[:60]:
            try:
                cells = [util.norm(c) for c in util.row_cells(row)]
            except Exception:
                continue
            if any(self._BOX_CELL_RE.match(cell or "") for cell in cells):
                box_rows += 1
        return total, box_rows

    def _locate_box_table(self, page: Page, include_hidden: bool = False):
        """找「箱号信息」表格。

        真实页面有两种结构：
        1) 表头和数据在同一个 table；
        2) 表头是一个空 table（蓝色标题行），数据在紧邻的另一个 table 里，
           此时表头文字是「箱号LOTID」，不能直接当「箱号」用。

        所以这里给所有表打分：优先“表头含箱号且真的有钱数据”的表，
        其次“同一 frame 里紧跟在箱号表头后面的数据表”，避免抓到空表头。
        """
        best = None  # (score, box_rows, table, headers)
        headers_only: list[tuple[object, list[str]]] = []

        def has_header_table(root) -> bool:
            return any(item_root is root for item_root, _ in headers_only)

        for root, _idx, table in self._iter_visible_tables(page, include_hidden=include_hidden):
            headers = self._header_names(table)
            joined = "".join(headers)
            if any(word in joined for word in self._BOX_HEADER_BAD):
                continue
            has_box_header = "箱号" in joined
            has_seq_header = "序号" in joined
            total, box_rows = self._table_box_rows(table)

            if has_box_header and has_seq_header:
                if box_rows == 0:
                    headers_only.append((root, headers))
                    continue
                score = box_rows * 10 + 8
                candidate = (score, box_rows, table, headers)
                if best is None or score > best[0]:
                    best = candidate
                continue

            # 没有表头的纯数据表：只有“同 frame 里存在箱号表头”时才认
            if box_rows and has_header_table(root):
                score = box_rows * 10
                candidate = (score, box_rows, table, self._pick_header_for(headers_only, root))
                if best is None or score > best[0]:
                    best = candidate

        if best is not None:
            return best[2], best[3], best[1]

        # 第二遍：数据表先出现、表头表后出现（或表头被判定为“无序号”）
        for root, _idx, table in self._iter_visible_tables(page, include_hidden=include_hidden):
            total, box_rows = self._table_box_rows(table)
            if not box_rows:
                continue
            parent_text = self._container_text(table)
            if "箱号" not in parent_text:
                continue
            headers = self._header_names(table)
            score = box_rows * 10 + (5 if "箱号" in "".join(headers) else 0)
            if best is None or score > best[0]:
                best = (score, box_rows, table, headers)

        if best is None:
            return None, [], 0
        return best[2], best[3], best[1]

    def _pick_header_for(self, headers_only, root) -> list[str]:
        for item_root, headers in headers_only:
            if item_root is root:
                return headers
        return []

    @staticmethod
    def _container_text(table: Locator, depth: int = 3) -> str:
        """往上找几层容器文字，用来判断这块区域是不是“箱号信息”。"""
        try:
            return util.norm(table.locator(f"xpath=ancestor::*[{depth}]").first.inner_text(timeout=1500))
        except Exception:
            pass
        try:
            return util.norm(table.locator("xpath=ancestor::div[2]").first.inner_text(timeout=1500))
        except Exception:
            return ""

    def read_boxes(self, page: Optional[Page] = None) -> list[Box]:
        page = page or self.material_page
        assert page is not None

        timeout_ms = int(self.cfg["customs"].get("step_timeout_ms") or 25000)
        timeout_ms = max(12000, min(timeout_ms, 45000))
        started = time.monotonic()
        deadline = started + timeout_ms / 1000.0
        clicked_tab = False
        woken = False
        table = None
        headers: list[str] = []
        box_rows = 0

        while True:
            table, headers, box_rows = self._locate_box_table(page)
            if table is not None and box_rows > 0:
                break
            # 有的版本要切到“箱号信息”页签，表格才会渲染数据
            if not clicked_tab and (table is None or box_rows == 0):
                clicked_tab = True
                try:
                    if util.click_text_in_page(page, "箱号信息", exact=False, timeout_ms=2500):
                        util.sleep(600)
                        continue
                except Exception:
                    pass
            # 浏览器最小化/标签页在后台时，页面可能被节流、迟迟不渲染表格：
            # 先试试隐藏容器里的表格；仍然没有，再临时激活页面（随后立刻最小化）。
            if not woken and time.monotonic() - started >= 8.0:
                woken = True
                hidden_table, hidden_headers, hidden_rows = self._locate_box_table(
                    page, include_hidden=True
                )
                if hidden_table is not None and hidden_rows > 0:
                    table, headers, box_rows = hidden_table, hidden_headers, hidden_rows
                    self.log.warn(
                        "箱号信息",
                        f"箱号表在隐藏容器里，已直接读取 {hidden_rows} 行（不影响后续操作）",
                    )
                    break
                self._wake_page(page)
                deadline = max(deadline, time.monotonic() + 12.0)
                continue
            if time.monotonic() >= deadline:
                break
            util.sleep(0.6)

        if table is None or box_rows == 0:
            # 表格可能被放在隐藏的页签/容器里：再扫一遍隐藏表格，不再干等
            table, headers, box_rows = self._locate_box_table(page, include_hidden=True)
            if table is not None and box_rows > 0:
                self.log.warn(
                    "箱号信息",
                    f"箱号表在隐藏容器里，已直接读取 {box_rows} 行（不影响后续操作）",
                )

        if table is None or box_rows == 0:
            self._snapshot(page, "no-box-rows")
            scanned = []
            for _root, _i, t in self._iter_visible_tables(page, include_hidden=True):
                hs = "".join(self._header_names(t))[:30]
                total, br = self._table_box_rows(t)
                scanned.append(f"{hs or '无表头'}({total}行/{br}箱)")
                if len(scanned) >= 6:
                    break
            self.log.error(
                "箱号信息",
                f"等待 {timeout_ms // 1000} 秒仍未读到箱号数据"
                f"（匹配到 {box_rows} 行；页面表格：{'；'.join(scanned) or '无'}）；"
                "已保存页面快照，请把 logs/snapshots 下最新的 no-box-rows 目录发给维护人",
            )
            return []

        # 表头列位：'序号' / '箱号LOTID' 都按前缀匹配
        seq_pos = self._col_pos(headers, "序号")
        box_pos = self._col_pos(headers, "箱号", bad=("箱号序号",))

        boxes: list[Box] = []
        for row in util.rows_of(table, min_cells=1):
            try:
                cells = [util.norm(c) for c in util.row_cells(row)]
            except Exception:
                continue
            if not cells:
                continue

            seq = cells[seq_pos] if seq_pos is not None and seq_pos < len(cells) else ""
            box_no = cells[box_pos] if box_pos is not None and box_pos < len(cells) else ""
            if box_no and not self._BOX_CELL_RE.match(box_no):
                # 列位对不上（比如表头来自另一张表）时不要盲信
                box_no = ""

            if not seq or not self._SEQ_CELL_RE.match(seq):
                for cell in cells:
                    if self._SEQ_CELL_RE.match(cell or ""):
                        seq = cell
                        break
            if not box_no:
                for cell in cells:
                    if self._BOX_CELL_RE.match(cell or ""):
                        box_no = cell
                        break
            if box_no:
                boxes.append(Box(seq=seq, box=box_no, raw=cells))

        self.log.info("箱号信息", f"本批次共 {len(boxes)} 个箱号")
        return boxes

    # ================================================================== #
    # 随附单据弹窗
    # ================================================================== #
    def open_attachments(self, page: Optional[Page] = None) -> Locator:
        page = page or self.material_page
        assert page is not None
        modal = self._modal_locator(page, timeout_ms=800)
        if modal is not None:
            self.modal = modal
            return modal

        self.ctl.stage("打开随附单据")
        # 真实页面：<button id="docBtn" onclick="othereciqDocFun()">…随附单据</button>
        if not util.click_button_in_page(page, "随附单据", timeout_ms=10000, hint="#docBtn"):
            self._snapshot(page, "no-attachment-button")
            raise CustomsError("找不到「随附单据」按钮。")
        modal = util.poll(lambda: self._modal_locator(page, timeout_ms=1500), 15000, interval_ms=300)
        if modal is None:
            self._snapshot(page, "no-attachment-modal")
            raise CustomsError("「随附单据」弹窗没有出现。")
        self.modal = modal
        util.sleep(400)
        return modal

    def _modal_locator(self, page: Page, timeout_ms: int = 3000) -> Optional[Locator]:
        def _find():
            best = None
            best_area = None
            for root in util.roots(page):
                try:
                    cands = root.locator(
                        "#layui-layer1, .layui-layer, [class*='dialog'], [class*='modal'],"
                        " [class*='Modal'], [class*='Dialog'], [role='dialog']"
                    )
                    total = min(cands.count(), 40)
                except Exception:
                    continue
                for i in range(total):
                    cand = cands.nth(i)
                    try:
                        if not cand.is_visible():
                            continue
                        text = cand.inner_text(timeout=800)
                    except Exception:
                        continue
                    if "箱号序号" not in text or "类别" not in text:
                        continue
                    area = util.rect_area(cand)
                    if best_area is None or area < best_area:
                        best, best_area = cand, area
            return best

        return util.poll(_find, max(300, timeout_ms), interval_ms=250) if page else None

    def _attachment_table(self, page: Page):
        """返回 (frame, 附随单据表格)。优先用弹窗里的 #othereciqDocTable。"""
        for frame in util.roots(page):
            try:
                loc = frame.locator("#othereciqDocTable")
                if loc.count() and loc.first.is_visible():
                    return frame, loc.first
            except Exception:
                continue
        return util.find_data_table(page, ["类别", "箱号序号", "文件名称"])

    @staticmethod
    def _table_text_rows(table: Locator) -> list[list[str]]:
        """一次性取回整张表的文本（比逐行 inner_text 快一个数量级）。"""
        try:
            rows = table.evaluate(
                """(t) => {
                    const bodyRows = Array.from(t.querySelectorAll('tbody tr'));
                    const use = bodyRows.length
                        ? bodyRows
                        : Array.from(t.querySelectorAll('tr')).filter(tr => !tr.querySelector('th'));
                    return use.map(tr =>
                        Array.from(tr.querySelectorAll('td, th')).map(td => td.innerText || '')
                    );
                }"""
            )
            if rows:
                return rows
        except Exception:
            pass
        out: list[list[str]] = []
        try:
            for row in util.rows_of(table, min_cells=1):
                try:
                    out.append(util.row_cells(row))
                except Exception:
                    continue
        except Exception:
            pass
        return out

    def read_attachments(self, page: Optional[Page] = None) -> list[Attachment]:
        page = page or self.material_page
        assert page is not None
        root, table = self._attachment_table(page)
        if table is None:
            return []
        headers = util.header_texts(table)
        index: dict[str, int] = {}
        for position, name in enumerate(headers):
            if name and name not in index:
                index[name] = position

        # 一次性把整张表取回来：500+ 行时逐行逐格读会卡几十秒
        rows = self._table_text_rows(table)
        out: list[Attachment] = []
        for row_index, cells in enumerate(rows):
            if len(cells) < 3:
                continue

            def pick(name: str) -> str:
                pos = index.get(name)
                if pos is not None and pos < len(cells):
                    return util.norm(cells[pos])
                return ""

            code = ""
            cat_text = pick("类别")
            if cat_text:
                match = re.search(r"([A-Z]\d{1,2})$", cat_text)
                code = match.group(1) if match else ""
            if not code:
                for cell in cells:
                    match = re.search(r"（[^）]*）\s*([A-Z]\d{1,2})\s*$", cell or "")
                    if match:
                        code = match.group(1)
                        cat_text = cell.strip()
                        break

            name = pick("文件名称")
            if not name:
                for cell in cells:
                    if re.search(r"\.(jpg|jpeg|png|bmp|pdf)$", util.norm(cell), re.I):
                        name = util.norm(cell)
                        break

            seq = pick("箱号序号")
            if not seq:
                # 没有表头时：文件名称前面那一列通常就是箱号序号
                if name:
                    for cell in cells:
                        if util.norm(cell) == name and cells.index(cell) > 0:
                            candidate = util.norm(cells[cells.index(cell) - 1])
                            if re.fullmatch(r"\d{1,8}", candidate or ""):
                                seq = candidate
                            break

            if code or name:
                out.append(
                    Attachment(
                        seq=seq, code=code, name=name, category_text=cat_text, row_index=row_index
                    )
                )
        return out

    # ------------------------------------------------------------------ #
    def _delete_row(self, page: Page, row_index: int) -> bool:
        """点掉「随附单据」表格第 N 行的删除按钮。"""
        root, table = self._attachment_table(page)
        if table is None or row_index < 0:
            return False
        try:
            row = table.locator("tbody tr").nth(row_index)
            if not row.count():
                return False
        except Exception:
            return False

        candidates = [
            "td:last-child button",
            "td:last-child a",
            "button:has-text('删除')",
            "a:has-text('删除')",
            ".btn-delete",
        ]
        for selector in candidates:
            try:
                btn = row.locator(selector).first
                if btn.count() and btn.is_visible():
                    btn.click(timeout=2500)
                    util.sleep(300)
                    self._close_alerts(page)
                    return True
            except Exception:
                continue
        # 兜底：直接点最后一格里写着“删除”的单元格
        try:
            cell = row.locator("td").last
            if "删除" in (cell.inner_text(timeout=800) or ""):
                cell.click(timeout=2500)
                util.sleep(300)
                self._close_alerts(page)
                return True
        except Exception:
            pass
        return False

    def dedupe_all_attachments(
        self, page: Optional[Page] = None, max_rounds: int = 60
    ) -> tuple[int, list[tuple[str, str]]]:
        """整张附件表去重：同一「箱号序号 + 类别（或文件名）」只保留一行。

        用于修正历史遗留的重复图片（例如程序重试时多加了同一张）。
        返回 ``(删除行数, [(序号, 类别), ...])``。
        """
        page = page or self.material_page
        assert page is not None
        removed = 0
        details: list[tuple[str, str]] = []
        for _ in range(max(1, max_rounds)):
            items = self.read_attachments(page)
            seen: set[tuple[str, str]] = set()
            duplicate = None
            for item in items:
                key_text = item.code or item.name
                if not key_text:
                    continue
                key = (str(item.seq), key_text)
                if key in seen:
                    duplicate = item
                    break
                seen.add(key)
            if duplicate is None:
                break
            if not self._delete_row(page, duplicate.row_index):
                break
            removed += 1
            details.append((str(duplicate.seq), duplicate.code or duplicate.name))
            util.sleep(200)
            # 删除没生效就别反复点同一个按钮
            if len(self.read_attachments(page)) >= len(items):
                break
        return removed, details

    def verify_seq_attachments(
        self, seq: str, page: Optional[Page] = None, max_rounds: int = 8
    ) -> tuple[int, int]:
        """提交前检查本箱附件行：去掉重复的（同一类别/同一文件只保留一行）。

        返回 ``(该箱最终附件行数, 删掉的重复行数)``。
        """
        page = page or self.material_page
        assert page is not None
        seq = str(seq)
        removed = 0
        for _ in range(max(1, max_rounds)):
            items = [a for a in self.read_attachments(page) if str(a.seq) == seq]
            seen: set[str] = set()
            duplicate = None
            for item in items:
                key = item.code or item.name
                if not key:
                    continue
                if key in seen:
                    duplicate = item
                    break
                seen.add(key)
            if duplicate is None:
                return len(items), removed
            before_total = len(self.read_attachments(page))
            if not self._delete_row(page, duplicate.row_index):
                return len(items), removed
            removed += 1
            util.sleep(250)
            if len(self.read_attachments(page)) >= before_total:
                break

        items = [a for a in self.read_attachments(page) if str(a.seq) == seq]
        return len(items), removed

    # ------------------------------------------------------------------ #
    def _wait_quiet(self) -> None:
        """后台模式：等用户没在动鼠标键盘再动文件框，避免抢掉他正在点的位置。"""
        quiet_ms = int((self.cfg.get("browser") or {}).get("quiet_ms") or 900)
        if util.user_idle_ms() >= quiet_ms:
            return
        if self.ctl is not None and hasattr(self.ctl, "note"):
            self.ctl.note("你在用电脑，等你停手后再加图（不会打断你）")
        waited = 0
        while True:
            util.check_stop()
            if util.user_idle_ms() >= quiet_ms:
                break
            util.sleep(100)
            waited += 100
            if waited % 30000 == 0:
                self.log.info(
                    "后台模式",
                    f"正在等你停手（已等 {waited // 1000} 秒），不影响你继续操作电脑",
                )
        if self.ctl is not None and hasattr(self.ctl, "note"):
            self.ctl.note("继续处理…")

    def _foreground_window(self) -> int:
        try:
            import win32gui

            return int(win32gui.GetForegroundWindow())
        except Exception:
            return 0

    def add_attachment_file(self, seq: str, code: str, file_path: Path, page: Optional[Page] = None) -> tuple[bool, str]:
        """把一张图片加入「随附单据」待上传列表（不提交，最后统一点“上传”）。"""
        page = page or self.material_page
        assert page is not None
        if self.background:
            # 你先停手，我再动文件框：不抢你正在点的位置
            self._wait_quiet()
        self._bring_to_front(page)
        prev_fg = self._foreground_window() if self.background else 0
        dry = bool(self.ctl.dry_run)

        modal = self.modal
        if modal is None or not self._modal_alive(modal):
            modal = self.open_attachments(page)

        # 清掉可能残留的“用户未选择文件!”等提示
        self._close_alerts(page)

        # 首次：清空类别 → 选序号 → 选类别
        self._clear_category(modal)
        ok, detail = self._set_gno(modal, str(seq))
        if not ok:
            return False, detail
        cat_ok, cat_detail = self._set_category(modal, code)
        if not cat_ok:
            return False, cat_detail

        if dry:
            try:
                from .filedialog import cancel

                cancel(timeout=2.5, background=self.background, allow_hidden=self.background)
            except Exception:
                pass
            return True, f"演练模式：将加入 {file_path.name}"

        from .filedialog import cancel, choose_file, describe_windows, has_dialog
        from .filedialog import last_error as fd_last_error

        name = Path(file_path).name
        last_alert = ""

        for attempt in range(3):
            if attempt > 0:
                # 上一次可能只是“慢半拍”：多等 1 秒再确认一次，避免把同一张图加两遍
                util.sleep(1000)
            if self._attachment_exists(page, str(seq), name, code):
                return True, f"已加入待上传列表：{name}"

            if attempt > 0:
                self._close_alerts(page)
                try:
                    cancel(timeout=0.5, background=self.background, allow_hidden=self.background)
                except Exception:
                    pass
                util.sleep(300)
                self._clear_category(modal)
                ok, detail = self._set_gno(modal, str(seq))
                if not ok:
                    return False, detail
                cat_ok, cat_detail = self._set_category(modal, code)
                if not cat_ok:
                    return False, cat_detail

            before = self._attachment_row_count(page)
            # 选完类别后页面通常会自动弹出文件框，给足时间，避免重复触发第二个弹框
            # 后台模式下先短等：窗口最小化时对话框可能压根不显示，早点走“还原窗口”分支
            first_wait = 2.5 if self.background else 5.0
            handled = choose_file(
                str(file_path),
                timeout=first_wait,
                background=self.background,
                restore_to=prev_fg,
                mute=self.mute_dialog,
            )
            if not handled:
                if not has_dialog(0.3, allow_hidden=self.background):
                    if not util.click_button(
                        modal, "添加文件", timeout_ms=4000, hint="#othereciq_doc_select_files"
                    ):
                        return False, "找不到「添加文件」按钮"
                handled = choose_file(
                    str(file_path),
                    timeout=10.0,
                    background=self.background,
                    restore_to=prev_fg,
                    mute=self.mute_dialog,
                )
            if not handled and self.background:
                # 浏览器最小化时，系统文件框可能根本不会显示：还原窗口再试一次
                self._bg_dialog_fallback(page, name)
                if not has_dialog(0.3, allow_hidden=True):
                    # 框压根没弹出来：还原窗口后再点一次「添加文件」
                    util.click_button(
                        modal, "添加文件", timeout_ms=4000, hint="#othereciq_doc_select_files"
                    )
                handled = choose_file(
                    str(file_path),
                    timeout=10.0,
                    background=self.background,
                    restore_to=prev_fg,
                    mute=self.mute_dialog,
                )
                if handled and self.background:
                    self._minimize_window(page)
            if not handled:
                last_alert = fd_last_error() or "没有等到系统文件选择框（请确认电子口岸客户端控件正常）"
                continue

            if handled:
                waited = 0.0
                while waited < 20.0:
                    if self._attachment_exists(page, str(seq), name, code):
                        return True, f"已加入待上传列表：{name}"
                    msg = self._dialog_message(page)
                    if msg:
                        last_alert = msg
                        self._close_alerts(page)
                        break
                    util.sleep(0.3)
                    waited += 0.3
            if self._attachment_row_count(page) > before:
                return True, f"已加入待上传列表：{name}"

            if not last_alert:
                last_alert = self._dialog_message(page) or self._toast_message(modal)
            if last_alert:
                self._close_alerts(page)
            if attempt == 0:
                self.log.warn(
                    "加入附件",
                    f"{name} 未出现在列表，准备重试" + (f"（提示：{last_alert}）" if last_alert else ""),
                )

        try:
            # 收尾：别把残留的文件框留给下一次
            cancel(timeout=0.5, background=self.background, allow_hidden=True)
            self.log.warn("加入附件", f"{name} 选图失败，当前文件框：{describe_windows()}")
        except Exception:
            pass
        return False, "选择文件后列表没有新增记录" + (f"（{last_alert}）" if last_alert else "")

    def _attachment_row_count(self, page: Page) -> int:
        root, table = self._attachment_table(page)
        if table is None:
            return 0
        try:
            return table.locator("tbody tr").count()
        except Exception:
            return 0

    @staticmethod
    def _password_prompt_visible(page: Page) -> bool:
        for frame in util.roots(page):
            try:
                loc = frame.locator("#addSignLogin")
                if loc.count() and loc.first.is_visible():
                    return True
            except Exception:
                pass
            try:
                loc = frame.get_by_text("请输入密码", exact=False)
                for i in range(min(loc.count(), 3)):
                    if loc.nth(i).is_visible():
                        return True
            except Exception:
                continue
        return False

    def remove_pending(self, page: Page, seq: str, filenames: list[str]) -> int:
        """删掉本箱刚加入但尚未提交的行（缺图时不提交，直接回退）。"""
        root, table = self._attachment_table(page)
        if table is None:
            return 0
        targets = {norm(f).lower() for f in filenames if f}
        removed = 0
        try:
            rows = table.locator("tbody tr")
            total = rows.count()
        except Exception:
            return 0
        for i in range(total):
            row = rows.nth(i)
            try:
                cells = [norm(c) for c in util.row_cells(row)]
            except Exception:
                continue
            if norm(seq) not in cells:
                continue
            if targets and not any(c.lower() in targets for c in cells):
                continue
            try:
                button = row.locator("button:has-text('删除'), .btn-delete, a:has-text('删除')").first
                if button.count() and button.is_visible():
                    button.click(timeout=3000)
                    util.sleep(300)
                    self._close_alerts(page)
                    removed += 1
            except Exception:
                continue
        return removed

    @staticmethod
    def _loading_visible(page: Page) -> bool:
        for frame in util.roots(page):
            try:
                loc = frame.locator(".layui-layer-loading, .layui-layer-load")
                if loc.count() and loc.first.is_visible():
                    return True
            except Exception:
                continue
        return False

    def _dialog_visible(self, page: Page) -> bool:
        for frame in util.roots(page):
            try:
                loc = frame.locator(".layui-layer-dialog")
                if loc.count() and loc.last.is_visible():
                    return True
            except Exception:
                continue
        return False

    def _dialog_message(self, page: Page) -> str:
        """读取 layer 的 alert 文本（如“文件过大/上传失败”）。"""
        for frame in util.roots(page):
            try:
                loc = frame.locator(".layui-layer-dialog .layui-layer-content")
                if loc.count():
                    text = loc.last.inner_text(timeout=400)
                    if norm(text):
                        return norm(text)[:120]
            except Exception:
                continue
        return ""

    def _close_alerts(self, page: Page) -> None:
        """点掉遮在前面的 layer alert / confirm（优先点“确定/确认/是”）。"""
        for frame in util.roots(page):
            try:
                dlg = frame.locator(".layui-layer-dialog")
                if not dlg.count():
                    continue
                box = dlg.last
                button = None
                for name in ("确定", "确认", "是", "OK"):
                    candidate = box.locator(f".layui-layer-btn a:has-text('{name}')").first
                    if candidate.count() and candidate.is_visible():
                        button = candidate
                        break
                if button is None:
                    candidate = box.locator(".layui-layer-btn a").first
                    if candidate.count() and candidate.is_visible():
                        button = candidate
                if button is not None:
                    button.click(timeout=2000)
                    util.sleep(300)
            except Exception:
                continue

    def _uploaded_count(self, page: Page) -> int:
        """读取弹窗表格里已带 eDocId/eDocStatus 的行数（上传进度）。"""
        for frame in util.roots(page):
            try:
                value = frame.evaluate(
                    """() => {
                        if (!window.jQuery) return -1;
                        const t = window.jQuery('#othereciqDocTable');
                        if (!t.length) return -1;
                        const data = t.bootstrapTable('getData') || [];
                        return data.filter(r => r && (r.eDocStatus || r.eDocId)).length;
                    }"""
                )
                return int(value)
            except Exception:
                continue
        return -1

    def submit_attachments(self, page: Optional[Page] = None) -> tuple[bool, str]:
        """所有序号的图片都加好后，点一次「上传」提交。"""
        page = page or self.material_page
        assert page is not None
        modal = self.modal
        if modal is None or not self._modal_alive(modal):
            return True, "没有待提交的附件"
        rows = self._attachment_row_count(page)
        if rows <= 0:
            return True, "没有待提交的附件"

        self.ctl.stage("提交随附单据")
        self._close_alerts(page)
        self.log.info("提交随附单据", f"开始提交 {rows} 个附件（客户端逐个加签，可能需要较长时间）…")
        if not self._click_upload(modal):
            return False, "找不到弹窗内的「上传」按钮"

        asked = False
        waited = 0
        mask_seen = False
        while waited < 3600:
            util.sleep(1.0)
            waited += 1

            if self._password_prompt_visible(page):
                if not asked:
                    asked = True
                    self.ctl.ask_user(
                        "上传随附单据需要输入电子口岸卡密码。\n"
                        "请在浏览器弹出的“请输入密码”里输入密码并点“确认”，"
                        "证书加签完成后回到本页面点击“继续执行”。"
                    )
                    continue

            if not self._modal_alive(modal):
                # 弹窗已关闭：等提示条出现，区分“成功”还是“失败”
                util.sleep(0.8)
                msg = self._dialog_message(page)
                if msg:
                    self._close_alerts(page)
                    if "成功" not in msg:
                        self.modal = None
                        return False, f"提交未完成：{msg}"
                self.modal = None
                return True, f"已提交 {rows} 个附件"

            if self._loading_visible(page):
                mask_seen = True
            elif mask_seen and waited > 3:
                # 遮罩消失了但弹窗还在：可能成功提示，也可能是错误提示
                util.sleep(1.5)
                if not self._modal_alive(modal):
                    msg = self._dialog_message(page)
                    if msg:
                        self._close_alerts(page)
                        self.modal = None
                        if "成功" not in msg:
                            return False, f"提交未完成：{msg}"
                    self.modal = None
                    return True, f"已提交 {rows} 个附件"
                msg = self._dialog_message(page) or self._toast_message(modal)
                if "成功" in (msg or ""):
                    self._close_alerts(page)
                    return True, f"已提交 {rows} 个附件"
                self._close_alerts(page)
                return False, f"提交未完成：{msg or '弹窗未关闭'}"

            if waited % 15 == 0:
                done = self._uploaded_count(page)
                if done >= 0:
                    self.log.info("提交随附单据", f"上传进度 {done}/{rows}")
            if waited % 60 == 0:
                self.log.info("提交随附单据", f"仍在提交，已等待 {waited // 60} 分钟…")

            if waited % 2 == 0:
                msg = self._toast_message(modal)
                if msg and any(k in msg for k in ("失败", "错误", "不允许", "超")):
                    return False, f"提交失败：{msg}"

        return False, "提交超过 60 分钟仍未完成"

    @staticmethod
    def _toast_message(modal: Locator) -> str:
        """读取 layer 的提示条（如“【A1…】已存在”），用于快速失败。"""
        try:
            page = getattr(modal, "page", None)
            if page is None:
                return ""
            loc = page.locator(".layui-layer-msg, .layui-layer-dialog .layui-layer-content")
            if loc.count():
                text = loc.last.inner_text(timeout=400)
                return norm(text)[:80]
        except Exception:
            pass
        return ""

    @staticmethod
    def _modal_alive(modal: Locator) -> bool:
        try:
            return bool(modal.count()) and modal.first.is_visible()
        except Exception:
            return False

    @staticmethod
    def _hidden_file_input(modal: Locator):
        try:
            inputs = modal.locator("input[type='file']")
            if inputs.count():
                return inputs.first
        except Exception:
            pass
        try:
            inputs = modal.page.locator("input[type='file']")
            for i in range(min(inputs.count(), 10)):
                el = inputs.nth(i)
                try:
                    if el.is_visible():
                        return el
                except Exception:
                    continue
        except Exception:
            pass
        return None

    @staticmethod
    def _js_pick_item(scope, text: str, mode: str = "exact") -> bool:
        """直接对联想列表项派发 mousedown —— 该插件只监听 mousedown，不监听 click。"""
        try:
            return bool(
                scope.evaluate(
                    """([text, mode]) => {
                        const clean = (s) => String(s || '')
                            .replace(/^\\s*\\d+\\s*[-–—.、]\\s*/, '')
                            .replace(/\\s+/g, '')
                            .trim();
                        const target = clean(text);
                        const items = Array.from(document.querySelectorAll(
                            '.autocompleter-item, .autocompleter-list li, .autocompleter-list dd'
                        )).filter(n => {
                            const r = n.getBoundingClientRect();
                            const st = getComputedStyle(n);
                            return r.width > 0 && r.height > 0 && st.display !== 'none' && st.visibility !== 'hidden';
                        });
                        const hit = items.find(n => {
                            const t = clean(n.innerText);
                            return mode === 'prefix' ? t.startsWith(target) : t === target;
                        });
                        if (!hit) return false;
                        for (const type of ['mousedown', 'mouseup', 'click']) {
                            hit.dispatchEvent(new MouseEvent(type, {
                                bubbles: true, cancelable: true, view: window, button: 0
                            }));
                        }
                        return true;
                    }""",
                    [text, mode],
                )
            )
        except Exception:
            return False

    def _set_gno(self, modal: Locator, seq: str) -> tuple[bool, str]:
        """选箱号序号：输入/联想 → 直接派发 mousedown 选中 → 校验隐藏 lotid。"""
        try:
            inp = modal.locator("#gNoName").first
            if not inp.count():
                inp = self._field(modal, "箱号序号", "input")
        except Exception:
            inp = None
        if inp is None:
            return False, "找不到「箱号序号」输入框"

        try:
            hidden = modal.locator("#gNoValue").first
            has_hidden = hidden.count() > 0
        except Exception:
            hidden, has_hidden = None, False

        def _ok() -> bool:
            try:
                if norm(inp.input_value()) != norm(seq):
                    return False
                if has_hidden:
                    return bool((hidden.input_value() or "").strip())
                return True
            except Exception:
                return False

        if _ok():
            return True, ""

        scope = getattr(modal, "page", modal)
        for _ in range(2):
            try:
                inp.scroll_into_view_if_needed(timeout=1500)
            except Exception:
                pass
            try:
                inp.click(timeout=3000)
                util.sleep(250)
            except Exception:
                try:
                    inp.focus()
                except Exception:
                    pass

            # A) 列表已经打开：直接 mousedown 精确项
            if self._js_pick_item(scope, seq, "exact"):
                util.sleep(300)
                if _ok():
                    return True, ""

            # B) 输入关键字过滤后再选
            try:
                inp.fill("")
                self._type_text(inp, seq)
                util.sleep(600)
            except Exception:
                pass
            if self._js_pick_item(scope, seq, "exact"):
                util.sleep(300)
                if _ok():
                    return True, ""

            # C) 回车确认（插件对 Enter 会选中当前高亮项）
            try:
                inp.press("Enter")
                util.sleep(350)
                if _ok():
                    return True, ""
            except Exception:
                pass

        return False, f"「箱号序号」下拉里没能选中 {seq}"

    @staticmethod
    def _clear_category(modal: Locator) -> None:
        """清空类别，避免选箱号序号时触发“自动弹出文件框”。"""
        try:
            modal.locator("#attTypeCode").first.evaluate("(el) => { el.value = ''; }")
        except Exception:
            pass
        try:
            modal.locator("#attTypeCodeName").first.evaluate(
                """(el) => {
                    el.value = '';
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                }"""
            )
        except Exception:
            pass

    def _set_category(self, modal: Locator, code: str) -> tuple[bool, str]:
        """选类别：联想列表里点以 A1/B1… 开头的那一项，并校验隐藏代码。"""
        try:
            inp = modal.locator("#attTypeCodeName").first
            if not inp.count():
                inp = self._field(modal, "随附单据文件类别", "input")
        except Exception:
            inp = None
        if inp is None:
            return False, "找不到「随附单据文件类别」输入框"

        try:
            hidden = modal.locator("#attTypeCode").first
            has_hidden = hidden.count() > 0
        except Exception:
            hidden, has_hidden = None, False

        def _ok() -> bool:
            try:
                if code not in norm(inp.input_value()):
                    return False
                if has_hidden:
                    return norm(hidden.input_value()) == norm(code)
                return True
            except Exception:
                return False

        if _ok():
            return True, ""

        scope = getattr(modal, "page", modal)
        for _ in range(2):
            try:
                inp.click(timeout=3000)
                util.sleep(150)
            except Exception:
                pass

            if self._js_pick_item(scope, code, "prefix"):
                util.sleep(300)
                if _ok():
                    return True, ""

            try:
                inp.fill("")
                self._type_text(inp, code)
                util.sleep(500)
            except Exception:
                pass
            if self._js_pick_item(scope, code, "prefix"):
                util.sleep(300)
                if _ok():
                    return True, ""

            try:
                inp.press("Enter")
                util.sleep(300)
                if _ok():
                    return True, ""
            except Exception:
                pass

        # 兜底：类别列表是静态的，按页面约定直接写值
        label = f"{code}-包装外观各面图片（带标签标记）{code}"
        try:
            if has_hidden:
                hidden.evaluate(
                    "(el, v) => { el.value = v; el.dispatchEvent(new Event('change', {bubbles: true})); }",
                    code,
                )
            inp.evaluate(
                """(el, v) => {
                    const desc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
                    if (desc && desc.set) desc.set.call(el, v); else el.value = v;
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                }""",
                label,
            )
            util.sleep(200)
            if _ok():
                return True, ""
        except Exception:
            pass
        return False, f"「随附单据文件类别」没能选中 {code}"

    def _field(self, modal: Locator, label: str, selector: str) -> Optional[Locator]:
        """按弹窗里的中文标签找到对应控件（适用于 table/表单两种布局）。"""
        try:
            modal.evaluate(
                """(el, args) => {
                    const [label, selector] = args;
                    const all = Array.from(el.querySelectorAll('td,th,label,span,div,p'));
                    for (const node of all) {
                        const t = (node.innerText || '').trim();
                        if (t !== label) continue;
                        let row = node.closest('tr') || node.parentElement;
                        for (let i = 0; i < 4 && row; i++) {
                            const ctrl = row.querySelector(selector);
                            if (ctrl) {
                                ctrl.setAttribute('data-elbp-field', label);
                                return true;
                            }
                            row = row.parentElement;
                        }
                    }
                    return false;
                }""",
                [label, selector],
            )
            loc = modal.locator(f"[data-elbp-field='{label}']").first
            if loc.count() and loc.is_visible():
                return loc
        except Exception:
            pass
        # 兜底：第一个可见输入框
        try:
            inputs = modal.locator(selector)
            for i in range(min(inputs.count(), 8)):
                if inputs.nth(i).is_visible():
                    return inputs.nth(i)
        except Exception:
            pass
        return None

    def _click_upload(self, modal: Locator) -> bool:
        """点 layui 弹窗底部的「上传」。"""
        for selector in (".layui-layer-btn0", "a.layui-layer-btn0"):
            try:
                loc = modal.locator(selector).first
                if loc.count() and loc.is_visible():
                    loc.click(timeout=4000)
                    util.sleep(900)
                    return True
            except Exception:
                continue
        return util.click_button(modal, "上传", timeout_ms=3000)

    def _attachment_exists(self, page: Page, seq: str, filename: str, code: str = "") -> bool:
        """只看表格最后几行；同时校验类别，避免同名文件被误判为已添加。"""
        target = norm(filename).lower()
        if not target:
            return False
        root, table = self._attachment_table(page)
        if table is None:
            return False
        try:
            rows = table.locator("tbody tr")
            total = rows.count()
        except Exception:
            return False
        for i in range(max(0, total - 8), total):
            try:
                cells = [norm(c).lower() for c in util.row_cells(rows.nth(i))]
            except Exception:
                continue
            if target not in cells:
                continue
            if code and code.lower() not in " ".join(cells):
                continue
            return True
        return False

    def close_attachments(self) -> None:
        if self.modal is None:
            return
        try:
            btn = self.modal.locator(".layui-layer-btn1").first
            if btn.count() and btn.is_visible():
                btn.click(timeout=3000)
            else:
                self.modal.locator(".layui-layer-close").first.click(timeout=3000)
            util.sleep(400)
        except Exception:
            pass
        self.modal = None

    # ================================================================== #
    # 回到列表页
    # ================================================================== #
    def back_to_list(self) -> None:
        page = self.page
        if page is None:
            return
        material = self.material_page
        self.material_page = None
        self.modal = None
        if material is not None and material is not page:
            try:
                material.close()
            except Exception:
                pass
        else:
            # 内部标签页：点“图片材料提交…”后面的 ×
            self._close_material_tab(page)

        self._bring_to_front(page)
        util.sleep(700)

        if self._find_list_table(page)[1] is not None:
            return
        self._activate_tab(page, "信息补录")
        util.sleep(900)
        if self._find_list_table(page)[1] is not None:
            return
        self.log.warn("返回列表", "没有回到信息补录列表，重新打开页面")
        try:
            page.goto(self.cfg["customs"]["url"], wait_until="domcontentloaded", timeout=60000)
        except Exception:
            pass
        util.sleep(2000)
        self._goto_entry(page)

    @staticmethod
    def _close_material_tab(page: Page) -> bool:
        """关闭内部标签页“图片材料提交XXXX”（点标题后的 ×）。"""
        for root in util.roots(page):
            try:
                if root.evaluate(
                    """() => {
                        const tabs = Array.from(document.querySelectorAll('a.J_menuTab'));
                        const tab = tabs.find(a => (a.innerText || '').trim().startsWith('图片材料提交'));
                        if (!tab) return false;
                        const close = tab.querySelector('i.fa-times-circle');
                        (close || tab).click();
                        return true;
                    }"""
                ):
                    util.sleep(600)
                    return True
            except Exception:
                continue
        return False

    @staticmethod
    def _activate_tab(page: Page, name: str) -> bool:
        for root in util.roots(page):
            try:
                if root.evaluate(
                    """(name) => {
                        const tabs = Array.from(document.querySelectorAll('a.J_menuTab'));
                        const tab = tabs.find(a => (a.innerText || '').trim() === name);
                        if (!tab) return false;
                        tab.click();
                        return true;
                    }""",
                    name,
                ):
                    util.sleep(600)
                    return True
            except Exception:
                continue
        return False

    # ================================================================== #
    def _has_table_header(self, table: Locator) -> bool:
        """是否有真正的表头行（thead）。材料页的“基础信息”是纯数据行，没有 thead。"""
        try:
            return bool(table.locator("thead").count())
        except Exception:
            return False

    def _find_list_table(self, page: Page):
        """找“信息补录”结果表，兼容 bootstrap-table 的表头/表体分离结构。

        必须同时有「通知编号 / 生产批次号」两列，且是带表头的表格；
        这样不会把“图片材料提交”页的基础信息表（也有这两个词，但只是数据行）误当成列表。
        评分 = 数据行数 × 10 + 结构加分。
        """
        best = None
        best_score = -1
        headers = ["通知编号", "生产批次号"]
        exclude = ["箱号LOTID", "箱号序号", "箱号信息"]
        for root, table, is_bootstrap in util.find_data_tables(
            page, headers, exclude=exclude
        ):
            if not is_bootstrap and not self._has_table_header(table):
                continue
            try:
                rows = len(util.rows_of(table, min_cells=5))
            except Exception:
                rows = 0
            joined = "".join(util.header_texts(table))
            score = rows * 10 + (5 if is_bootstrap else 0)
            if "状态" in joined:
                score += 3
            if "信息补录状态" in joined:
                score += 3
            if score > best_score:
                best_score = score
                best = (root, table)
        if best is None:
            return None, None
        return best

    def _snapshot(self, page: Page, prefix: str) -> None:
        try:
            self.ctl.snapshot(page, prefix)
        except Exception:
            pass
