"""生成 docs/ui-overview.png（界面截图）。

直接打开 static/index.html，用假的 /api/state 数据渲染空闲界面，
所以不需要启动服务、也不需要登录单一窗口。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "ui-overview.png"

STATE = {
    "running": False,
    "stage": "空闲",
    "message": "尚未开始",
    "hint": "",
    "need_user": "",
    "run_id": "",
    "dry_run": False,
    "started_at": "",
    "finished_at": "",
    "error": "",
    "current": {"record": "", "box": "", "code": "", "file": ""},
    "counters": {
        "records": 0,
        "records_done": 0,
        "boxes": 0,
        "boxes_done": 0,
        "uploaded": 0,
        "skipped": 0,
        "failed": 0,
    },
    "events": [],
    "config_path": "",
    "log_dir": "",
    "background_mode": True,
}

STUB = """
window.__STUB_STATE__ = %s;
window.fetch = async (url) => {
  const body = String(url).includes('/api/state')
    ? window.__STUB_STATE__
    : { ok: true, runs: [], records: [] };
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
};
""" % json.dumps(STATE, ensure_ascii=False)


def main() -> int:
    import functools
    import threading
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    from playwright.sync_api import sync_playwright

    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(ROOT))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1300, "height": 820})
        page.add_init_script(STUB)
        page.goto(f"http://127.0.0.1:{port}/static/index.html")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(OUT))
        browser.close()
    server.shutdown()
    print(f"已生成：{OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
