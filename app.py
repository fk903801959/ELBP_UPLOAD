"""本地操作界面（Flask）。

启动后浏览器自动打开 http://127.0.0.1:8765 ，页面上可以：
- 检测环境（调试端口 / 海关网址 / 质检台 / 图片目录）；
- 一键开始、暂停、继续、停止；
- 实时看进度和日志；
- 查看历史运行的日志（含上传明细 CSV）。

自动化本身跑在后台线程里，界面只读取状态，不会干扰 Playwright。
"""

from __future__ import annotations

import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

# 管理员文件框小助手：要在导入 Flask / Runner 之前处理，启动更快、也不碰界面
if "--dialog-helper" in sys.argv:
    from core.dialog_helper import run_helper

    def _helper_arg(name: str, default: str = "") -> str:
        try:
            return str(sys.argv[sys.argv.index(name) + 1])
        except Exception:
            return default

    raise SystemExit(run_helper(int(_helper_arg("--port", "0") or 0), _helper_arg("--token")))

from core.applog import RunLogger  # noqa: E402
from core.config import (  # noqa: E402
    CONFIG_PATH,
    app_dir,
    load_config,
    resource_dir,
    save_config,
)
from core.browser import (  # noqa: E402
    cdp_alive,
    close_noise_tabs,
    launch_debug_browser,
    open_ui_in_browser,
)
from core.pipeline import Runner  # noqa: E402

STATIC_DIR = resource_dir() / "static"

app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="/static")
app.json.ensure_ascii = False

runner = Runner()


# --------------------------------------------------------------------------- #
# 页面
# --------------------------------------------------------------------------- #
@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/favicon.ico")
def favicon():
    return ("", 204)


# --------------------------------------------------------------------------- #
# 状态 / 控制
# --------------------------------------------------------------------------- #
@app.get("/api/state")
def api_state():
    after = int(request.args.get("after", "0") or 0)
    state = runner.snapshot_state()
    state["events"] = runner.log.since(after)
    state["config_path"] = str(CONFIG_PATH)
    state["log_dir"] = str(runner.dirs["log"])
    state["background_mode"] = bool(runner.cfg["browser"].get("background_mode"))
    return jsonify(state)


@app.post("/api/start")
def api_start():
    payload = request.get_json(silent=True) or {}
    dry_run = bool(payload.get("dry_run"))
    max_records = int(payload.get("max_records") or 0)
    batch_no = str(payload.get("batch_no") or "").strip()
    background = bool(payload.get("background"))
    try:
        cfg = load_config()
        cfg["browser"]["background_mode"] = background
        save_config(cfg)
    except Exception:
        pass
    try:
        runner.start(
            dry_run=dry_run, max_records=max_records, batch_no=batch_no, background=background
        )
    except RuntimeError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 409
    return jsonify({"ok": True, "message": "已开始"})


@app.post("/api/stop")
def api_stop():
    runner.stop()
    return jsonify({"ok": True, "message": "已发送停止指令"})


@app.post("/api/resume")
def api_resume():
    runner.resume()
    return jsonify({"ok": True, "message": "继续执行"})


@app.post("/api/snapshot")
def api_snapshot():
    runner.request_snapshot()
    return jsonify({"ok": True, "message": "已请求保存页面结构，稍后查看 logs/snapshots"})


@app.post("/api/launch-browser")
def api_launch_browser():
    ok, message = launch_debug_browser(load_config())
    return jsonify({"ok": ok, "message": message})


@app.post("/api/open-logs")
def api_open_logs():
    path = runner.dirs["log"]
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return jsonify({"ok": True, "message": str(path)})
    except Exception as exc:
        return jsonify({"ok": False, "message": f"打不开目录：{exc}"}), 500


# --------------------------------------------------------------------------- #
# 日志
# --------------------------------------------------------------------------- #
@app.get("/api/runs")
def api_runs():
    logger = RunLogger(runner.dirs["log"])
    return jsonify({"runs": logger.list_runs(80)})


@app.get("/api/runs/<run_id>")
def api_run_detail(run_id: str):
    logger = RunLogger(runner.dirs["log"])
    records = logger.read_run(run_id)
    if records is None:
        return jsonify({"ok": False, "message": "找不到该运行记录"}), 404
    return jsonify({"ok": True, "run_id": run_id, "records": records})


@app.get("/api/runs/<run_id>/download")
def api_run_download(run_id: str):
    from core.applog import safe_run_id

    safe = safe_run_id(run_id)
    for suffix in (".log", ".csv", ".jsonl"):
        path = runner.dirs["log"] / f"{safe}{suffix}"
        if path.exists():
            return send_from_directory(str(path.parent), path.name, as_attachment=True)
    return jsonify({"ok": False, "message": "找不到该运行记录"}), 404


# --------------------------------------------------------------------------- #
# 配置
# --------------------------------------------------------------------------- #
@app.get("/api/config")
def api_config_get():
    cfg = load_config()
    return jsonify({k: v for k, v in cfg.items() if not k.startswith("_")})


@app.post("/api/config")
def api_config_set():
    payload = request.get_json(silent=True) or {}
    cfg = load_config()
    for section in ("customs", "sci", "images", "browser"):
        if isinstance(payload.get(section), dict):
            cfg[section].update(payload[section])
    save_config(cfg)
    return jsonify({"ok": True, "message": "配置已保存", "path": str(CONFIG_PATH)})


# --------------------------------------------------------------------------- #
# 环境检测
# --------------------------------------------------------------------------- #
def _probe(url: str, timeout: float = 8.0) -> tuple[bool, str]:
    request_ = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ELBP-Uploader/1.0",
            "Accept": "*/*",
        },
    )
    try:
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with urllib.request.urlopen(request_, timeout=timeout, context=context) as resp:
            body = resp.read(4096)
            code = getattr(resp, "status", 200)
            return True, f"HTTP {code}，返回 {len(body)} 字节"
    except urllib.error.HTTPError as exc:
        return exc.code < 500, f"HTTP {exc.code}"
    except urllib.error.URLError as exc:
        return False, f"无法连接：{exc.reason}"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _check_cdp(cdp_url: str) -> tuple[bool, str]:
    host_port = cdp_url.split("//", 1)[-1].split("/", 1)[0]
    host, _, port = host_port.partition(":")
    host = host or "127.0.0.1"
    port_num = int(port or 9222)
    try:
        with socket.socket() as sock:
            sock.settimeout(1.5)
            if sock.connect_ex((host, port_num)) != 0:
                return False, (
                    f"{host}:{port_num} 没有监听。"
                    "请先在浏览器里打开单一窗口并完成登录，然后重新点“开始执行”。"
                )
    except Exception as exc:
        return False, f"端口检测失败：{exc}"

    try:
        with urllib.request.urlopen(f"http://{host}:{port_num}/json/version", timeout=3) as resp:
            info = json.loads(resp.read().decode("utf-8", "replace"))
        browser = info.get("Browser", "未知浏览器")
        return True, f"已连接：{browser}"
    except Exception as exc:
        return False, f"端口已监听但读不到调试信息：{exc}"


def _probe_judgment(cfg: dict) -> tuple[bool, str]:
    """用示例箱号探一次校验接口，验证 API Key 是否可用。"""
    api = (cfg["sci"].get("judgment_api") or "").strip()
    key = (cfg["sci"].get("api_key") or "").strip()
    if not api:
        return False, "未配置 sci.judgment_api"
    if not key:
        return False, "未配置 sci.api_key"
    url = f"{api}?sn=__selftest__"
    request_ = urllib.request.Request(
        url, headers={"X-Api-Key": key, "Accept": "*/*", "User-Agent": "ELBP-Uploader/1.1"}
    )
    try:
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with urllib.request.urlopen(request_, timeout=8, context=context) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace") or "{}")
            return True, f"HTTP {resp.status}，Key 有效（示例箱号返回 found={payload.get('found')}）"
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return False, f"HTTP {exc.code}，API Key 无效或已过期"
        return False, f"HTTP {exc.code}"
    except Exception as exc:
        return False, f"无法连接：{exc}"


@app.get("/api/check")
def api_check():
    cfg = load_config()
    results: list[dict] = []

    deps_ok = True
    dep_detail = []
    for name, module in (("playwright", "playwright"), ("flask", "flask"), ("Pillow", "PIL")):
        try:
            __import__(module)
            dep_detail.append(f"{name} ✓")
        except Exception:
            deps_ok = False
            dep_detail.append(f"{name} ✗")
    results.append({"name": "Python 依赖", "ok": deps_ok, "detail": "，".join(dep_detail)})

    ok, detail = _check_cdp(cfg["browser"]["cdp_url"])
    results.append({"name": "调试浏览器", "ok": ok, "detail": detail})

    targets = [
        ("海关单一窗口", cfg["customs"]["url"]),
        ("云端图片目录", cfg["sci"].get("image_base_url") or ""),
    ]
    pending: list[tuple[str, str, list]] = []
    for name, url in targets:
        if not url:
            continue
        box: list = []
        threading.Thread(
            target=lambda u=url, b=box: b.append(_probe(u)), daemon=True
        ).start()
        pending.append((name, url, box))

    judgment_box: list = []
    threading.Thread(
        target=lambda b=judgment_box: b.append(_probe_judgment(cfg)), daemon=True
    ).start()

    for name, url, box in pending:
        deadline = time.time() + 12
        while not box and time.time() < deadline:
            time.sleep(0.1)
        ok, detail = box[0] if box else (False, "检测超时")
        results.append({"name": name, "ok": ok, "detail": f"{detail}｜{url}"})

    deadline = time.time() + 12
    while not judgment_box and time.time() < deadline:
        time.sleep(0.1)
    ok, detail = judgment_box[0] if judgment_box else (False, "检测超时")
    results.append({"name": "云端校验接口", "ok": ok, "detail": detail})

    playwright_ok = deps_ok
    results.append(
        {
            "name": "浏览器内核",
            "ok": playwright_ok,
            "detail": "使用本机 Chrome/Edge（CDP 接管），无需额外下载 Chromium"
            if playwright_ok
            else "请先执行 pip install -r requirements.txt",
        }
    )
    return jsonify({"ok": all(item["ok"] for item in results), "results": results})


# --------------------------------------------------------------------------- #
def _pick_port(host: str, start: int, tries: int = 20) -> int:
    for offset in range(tries):
        port = start + offset
        with socket.socket() as sock:
            sock.settimeout(0.5)
            if sock.connect_ex((host, port)) != 0:
                return port
    return start


def run_selftest() -> int:
    """exe 自检：验证打包后的依赖、浏览器内核、目录都正常。"""
    print("=" * 60)
    print("  自检开始")
    print(f"  程序目录：{app_dir()}")
    print(f"  资源目录：{resource_dir()}")
    print(f"  配置文件：{CONFIG_PATH}（{'存在' if CONFIG_PATH.exists() else '首次运行会自动生成'}）")
    print(f"  打包运行：{'是' if getattr(sys, 'frozen', False) else '否'}")
    print(f"  Python：{sys.version.split()[0]}")

    ok = True
    for name, module in (
        ("Flask", "flask"),
        ("Pillow", "PIL"),
        ("Playwright", "playwright"),
        ("pywinauto", "pywinauto"),
        ("oracledb", "oracledb"),
        ("PyCryptodome", "Crypto"),
        ("cryptography", "cryptography"),
    ):
        try:
            __import__(module)
            print(f"  [√] {name}")
        except Exception as exc:
            ok = False
            print(f"  [×] {name}：{exc}")

    # MES 配置（ED 箱号查询用）：只验证能否解密，不在这里连库
    try:
        from core.config import load_config
        from core.secret import decrypt

        cfg = load_config()
        pwd = decrypt(str(cfg["mes"].get("password_enc") or ""))
        if not pwd:
            raise RuntimeError("mes.password_enc 为空")
        print(
            "  [√] MES 配置可解密"
            f"（用户 {cfg['mes'].get('user')}，"
            f"{cfg['mes'].get('host')}:{cfg['mes'].get('port')}/{cfg['mes'].get('service_name')}）"
        )
    except Exception as exc:
        ok = False
        print(f"  [×] MES 配置解密失败：{exc}")

    print("  [*] 正在启动本机 Chrome/Edge 测试浏览器内核…")
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = None
            for channel in ("chrome", "msedge"):
                try:
                    browser = pw.chromium.launch(channel=channel, headless=True)
                    print(f"  [√] 浏览器内核可用（{channel}）")
                    break
                except Exception:
                    continue
            if browser is None:
                ok = False
                print("  [×] 没能启动 Chrome/Edge，请确认已安装其一")
            else:
                page = browser.new_page()
                page.set_content("<h1 id='t'>selftest-ok</h1>")
                text = page.inner_text("#t")
                print(f"  [√] 页面操作正常（{text}）")
                browser.close()
    except Exception as exc:
        ok = False
        print(f"  [×] Playwright 自检失败：{exc}")

    dirs = runner.dirs
    for key, path in dirs.items():
        path.mkdir(parents=True, exist_ok=True)
        writable = True
        try:
            probe = path / ".write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except Exception:
            writable = False
            ok = False
        print(f"  [{'√' if writable else '×'}] 目录可写：{key} -> {path}")

    print("=" * 60)
    print("  自检通过" if ok else "  自检发现问题，请把上面的信息发给维护人")
    print("=" * 60)
    return 0 if ok else 1


def main() -> None:
    if "--mes-test" in sys.argv:
        from core.mes import MesResolver, to_image_sn

        try:
            index = sys.argv.index("--mes-test")
            box = sys.argv[index + 1]
        except Exception:
            box = "ED26B001523"
        try:
            real = MesResolver(load_config()).resolve(box)
        except Exception as exc:
            print(f"MES 查询失败：{exc}")
            raise SystemExit(1)
        print(f"{box} -> {real}")
        print(f"取图箱号：{to_image_sn(real)}")
        raise SystemExit(0)

    if "--selftest" in sys.argv:
        raise SystemExit(run_selftest())

    cfg = load_config()
    host = cfg["app"].get("host", "127.0.0.1")
    port = _pick_port(host, int(cfg["app"].get("port", 8765)))
    url = f"http://{host}:{port}/"
    print("=" * 68)
    print("  出口锂电包装 · 云端图片批量上传工具")
    print(f"  界面地址：{url}")
    print(f"  配置文件：{CONFIG_PATH}")
    print(f"  日志目录：{runner.dirs['log']}")
    print("  提示：需要先登录单一窗口；云端质检台走接口校验，无需登录。")
    print("=" * 68)

    if cfg["browser"].get("auto_launch", True) and not cdp_alive(cfg["browser"].get("cdp_url", "")):
        print("  [*] 调试浏览器未运行，正在自动启动（首次需要在该窗口登录）…")
        ok, message = launch_debug_browser(cfg)
        print(("  [√] " if ok else "  [×] ") + message)
        print("=" * 68)

    if cfg["app"].get("open_browser", True) and "--no-browser" not in sys.argv:
        def _open_ui() -> None:
            # 后台模式下界面开在用户自己的浏览器里，避免跟着自动化窗口一起被最小化
            if not cfg["browser"].get("background_mode") and open_ui_in_browser(url, cfg):
                print(f"  [√] 操作界面已在调试浏览器中打开：{url}")
                time.sleep(1.0)
                close_noise_tabs(cfg)
            else:
                webbrowser.open(url)

        threading.Timer(2.5, _open_ui).start()
    app.run(host=host, port=port, threaded=True, debug=False, use_reloader=False)


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    main()
