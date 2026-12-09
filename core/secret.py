"""配置文件里的敏感字段加解密（AES-GCM）。

说明：客户端程序无法做到“绝对不可破解”，这里的目的是避免密码以明文出现在
config.json 里、被普通用户直接看到或随手复制。算法为 AES-256-GCM，
密钥由代码中的材料经 PBKDF2 派生，密文格式 ``enc:v1:<base64>``。
"""

from __future__ import annotations

import base64
import hashlib
import os

_PREFIX = "enc:v1:"
_SALT = b"elbp.mes.config.v1"
_PARTS = ("Desay", "ELBP", "MES25", "2026", "box-pic")
_ITERATIONS = 120_000


def _key() -> bytes:
    material = "|".join(_PARTS)
    return hashlib.pbkdf2_hmac("sha256", material.encode("utf-8"), _SALT, _ITERATIONS, dklen=32)


def encrypt(plain: str) -> str:
    if not plain:
        return ""
    from Crypto.Cipher import AES

    key = _key()
    cipher = AES.new(key, AES.MODE_GCM, nonce=os.urandom(12))
    data, tag = cipher.encrypt_and_digest(plain.encode("utf-8"))
    blob = cipher.nonce + tag + data
    return _PREFIX + base64.b64encode(blob).decode("ascii")


def decrypt(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if not text.startswith(_PREFIX):
        # 兼容明文（不推荐），方便现场临时排查
        return text
    from Crypto.Cipher import AES

    blob = base64.b64decode(text[len(_PREFIX):])
    nonce, tag, data = blob[:12], blob[12:28], blob[28:]
    cipher = AES.new(_key(), AES.MODE_GCM, nonce=nonce)
    return cipher.decrypt_and_verify(data, tag).decode("utf-8")
