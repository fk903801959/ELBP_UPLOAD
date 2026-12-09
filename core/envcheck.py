"""开始执行前的环境自检。

点“开始执行”后先跑一遍：调试浏览器、海关网址、云端图片目录、校验接口。
任何一项不通就抛出 EnvError，界面直接显示原因，不进入业务流程。
"""

from __future__ import annotations

import ssl
import urllib.error
import urllib.request

from . import cancel
from .browser import cdp_alive, launch_debug_browser
from .sci import SciClient, SciError


class EnvError(RuntimeError):
    """环境自检未通过。"""


def _probe(url: str, timeout: float = 5.0) -> tuple[bool, str]:
    if not url:
        return True, "未配置"
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 ELBP-Uploader/1.2", "Accept": "*/*"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as resp:
            return True, f"HTTP {getattr(resp, 'status', 200)}"
    except urllib.error.HTTPError as exc:
        return exc.code < 500, f"HTTP {exc.code}"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def run(cfg: dict, log) -> None:
    problems: list[str] = []
    cancel.check()

    # 1) 调试浏览器
    cdp = (cfg["browser"].get("cdp_url") or "").strip()
    if cdp and not cdp_alive(cdp):
        if cfg["browser"].get("auto_launch", True):
            log.info("环境检查", "调试浏览器未运行，正在自动启动…")
            ok, message = launch_debug_browser(cfg)
            (log.ok if ok else log.error)("环境检查", message)
            if not ok:
                problems.append(f"调试浏览器：{message}")
        else:
            problems.append("调试浏览器未启动（config.json 里 browser.auto_launch=false，已关闭自动启动）")
    elif cdp:
        log.ok("环境检查", "调试浏览器：已连接")

    cancel.check()

    # 2) 网址：单一窗口；图片目录按“主地址 → 备选地址”依次探测
    ok, detail = _probe(cfg["customs"]["url"])
    (log.ok if ok else log.error)("环境检查", f"海关单一窗口（{detail}）")
    if not ok:
        problems.append(f"海关单一窗口：{detail}")

    bases: list[str] = []
    for key in ("image_base_url", "image_base_url_fallback"):
        url = (cfg["sci"].get(key) or "").strip()
        if url and url not in bases:
            bases.append(url)
    primary_failed = ""
    image_ok = False
    for index, url in enumerate(bases):
        cancel.check()
        ok, detail = _probe(url)
        if ok:
            if index > 0:
                log.warn(
                    "环境检查",
                    f"图片主地址不可用（{primary_failed}），已启用备选地址：{url}",
                )
            else:
                log.ok("环境检查", f"云端图片目录：{detail}")
            image_ok = True
            break
        if index == 0:
            primary_failed = f"{detail} {url}"
            log.warn("环境检查", f"云端图片目录（主地址）：{detail} {url}")
        else:
            log.warn("环境检查", f"云端图片目录（备选地址）：{detail} {url}")
    if not image_ok:
        problems.append(f"云端图片目录：主地址和备选地址都不可用（{primary_failed}）")

    cancel.check()

    # 3) 校验接口
    try:
        SciClient(cfg, log).preflight(timeout=5.0)
        log.ok("环境检查", "云端校验接口：正常")
    except SciError as exc:
        log.error("环境检查", str(exc).replace("\n", " "))
        problems.append(f"云端校验接口：{str(exc).splitlines()[0]}")

    if problems:
        detail = "\n".join(f"· {item}" for item in problems)
        raise EnvError(
            "环境检查未通过：\n"
            f"{detail}\n\n"
            "请处理好以上问题后，重新点击“开始执行”。"
        )
