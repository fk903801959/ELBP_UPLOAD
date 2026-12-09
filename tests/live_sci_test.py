"""真实接口联调（只读）：校验接口 + 图片目录 + 下载分类。

运行：
    python tests/live_sci_test.py                # 用默认的两个样例箱号
    python tests/live_sci_test.py <合格箱号> <NG箱号>

默认样例：
    合格：UB2692515319（status 全 pass，目录里 5 张图）
    NG  ：UB26B2509642（piCheck=fail，目录里 15 个文件、每个位置 3 个版本）

会验证：
  1. 校验接口：全 pass 判 OK、任一非 pass 判 NG；
  2. 图片目录：同一「箱号+位置」只取序列号最大的一张；
  3. 下载：5 张图能下到本地并映射成 A1~B1。

不会上传任何东西，下载的文件放在 downloads/_livetest，结束自动删除。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import images  # noqa: E402
from core.applog import RunLogger  # noqa: E402
from core.config import ensure_dirs, load_config  # noqa: E402
from core.customs import CATEGORY_ORDER  # noqa: E402
from core.sci import SciClient, SciError  # noqa: E402

SN_PASS = "UB2692515319"
SN_NG = "UB26B2509642"


def main() -> int:
    cfg = load_config()
    dirs = ensure_dirs(cfg)
    args = [a.strip() for a in sys.argv[1:] if a.strip()]
    sn_pass = args[0] if args else SN_PASS
    sn_ng = args[1] if len(args) > 1 else (SN_NG if not args else "")

    log = RunLogger(dirs["log"])
    log.new_run("live")
    client = SciClient(cfg, log)
    work = dirs["download"] / "_livetest"
    failures: list[str] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        print(("  √ " if cond else "  × ") + name + (f"  [{detail}]" if detail else ""))
        if not cond:
            failures.append(name)

    try:
        print(f"[1] 校验合格箱号：{sn_pass}")
        good = client.judge(sn_pass)
        print(f"    found={good.found} ok={good.ok} status={good.status}")
        check("判定为 OK", good.found and good.ok, good.message)

        if sn_ng:
            print(f"[2] 校验 NG 箱号：{sn_ng}")
            bad = client.judge(sn_ng)
            print(f"    found={bad.found} ok={bad.ok} status={bad.status}")
            check("判定为 NG", bad.found and not bad.ok, bad.message)
            check("NG 原因可读", "不通过" in bad.message, bad.message)

            refs = client.list_images(sn_ng)
            serials = {ref.position: ref.serial for ref in refs}
            print(f"    目录去重后 {len(refs)} 张：{serials}")
            check("同一位置只保留序列号最大的", len(refs) == 5, str(len(refs)))

        print(f"[3] 下载图片：{sn_pass}")
        files = client.download(sn_pass, work / sn_pass)
        print(f"    {[f.name for f in files]}")
        check("下载 5 张", len(files) == 5, str(len(files)))
        mapping, guessed = images.map_categories(files, cfg["images"]["categories"])
        codes = [c for c in CATEGORY_ORDER if c in mapping]
        check("映射 A1~B1 完整", codes == CATEGORY_ORDER and not guessed, str(codes))
        for code in CATEGORY_ORDER:
            path = mapping.get(code)
            print(f"      {code} <- {path.name if path else '缺失'}")

    except SciError as exc:
        print(f"  × 接口错误：{exc}")
        failures.append("接口错误")
    finally:
        log.close()
        shutil.rmtree(work, ignore_errors=True)
        for pattern in ("live-*.jsonl", "live-*.log", "live-*.csv"):
            for path in dirs["log"].glob(pattern):
                try:
                    path.unlink()
                except OSError:
                    pass

    print()
    if failures:
        print(f"失败 {len(failures)} 项：{failures}")
        return 1
    print("联调通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
