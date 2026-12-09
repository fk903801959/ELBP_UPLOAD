"""把 MES 数据库密码加密成 config.json 里可用的 password_enc。

用法（在项目根目录执行）：
    python tools/make_mes_secret.py
    python tools/make_mes_secret.py "你的密码"   # 不推荐：会留在命令历史里

输出形如：
    enc:v1:AbCdEf...
把它填到 config.json 的 mes.password_enc 即可。
"""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.secret import decrypt, encrypt  # noqa: E402


def main() -> int:
    if len(sys.argv) > 1:
        plain = sys.argv[1]
    else:
        plain = getpass.getpass("MES 密码：")
        again = getpass.getpass("再输一次：")
        if plain != again:
            print("两次输入不一致。")
            return 1
    if not plain:
        print("密码为空。")
        return 1
    blob = encrypt(plain)
    if decrypt(blob) != plain:
        print("加密自检失败。")
        return 1
    print(blob)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
