"""MES2.5：ED 开头的海关箱号 → 真实条码（取图用）。

有些箱号在海关系统里是 ``ED26B001523`` 这种形式，但图片目录用的是 MES 里
记录的完整条码，例如 ``[)>06SED26B0015231P82041006``。取图前需要先查
MES2.5 的 ``MES.T_CUSTOMS_CHECK_BOX_PIC`` 表。

条码里的 ``>`` 在图片 URL 里要写成 ``gt``（例如 ``[)gt06SED...``）。
"""

from __future__ import annotations

import os
import threading
from typing import Optional

from . import secret


class MesError(Exception):
    pass


def is_ed_box(box: str) -> bool:
    return (box or "").strip().upper().startswith("ED")


def to_image_sn(real_sn: str) -> str:
    """把 MES 里的真实条码转成图片目录使用的形式（> → gt）。"""
    return (real_sn or "").strip().replace(">", "gt")


class MesResolver:
    def __init__(self, cfg: dict, log=None) -> None:
        mes = (cfg or {}).get("mes") or {}
        self.log = log
        self.enabled = bool(mes.get("enabled", True))
        self.host = str(mes.get("host") or "").strip()
        self.port = int(mes.get("port") or 1521)
        self.service_name = str(mes.get("service_name") or "").strip()
        self.user = str(mes.get("user") or "").strip()
        self._password_enc = str(mes.get("password_enc") or "")
        self.connect_timeout = float(mes.get("connect_timeout_s") or 8)
        self.query_timeout = float(mes.get("query_timeout_s") or 10)
        self._conn = None
        self._lock = threading.Lock()
        self._cache: dict[str, str] = {}

    # ------------------------------------------------------------------ #
    def _password(self) -> str:
        env = os.environ.get("ELBP_MES_PASSWORD", "").strip()
        if env:
            return env
        if not self._password_enc:
            raise MesError("config.json 里没有配置 mes.password_enc")
        try:
            return secret.decrypt(self._password_enc)
        except Exception as exc:
            raise MesError(f"MES 数据库密码解密失败：{exc}") from exc

    def _dsn(self) -> str:
        if not self.host or not self.service_name:
            raise MesError("config.json 里 mes.host / mes.service_name 不完整")
        return f"{self.host}:{self.port}/{self.service_name}"

    def _connect(self):
        try:
            import oracledb
        except Exception as exc:
            raise MesError(
                "缺少 oracledb 组件，无法查询 MES（请使用完整发布包，不要只替换部分文件）"
            ) from exc
        try:
            conn = oracledb.connect(
                user=self.user,
                password=self._password(),
                dsn=self._dsn(),
                tcp_connect_timeout=self.connect_timeout,
            )
            try:
                conn.call_timeout = int(self.query_timeout * 1000)
            except Exception:
                pass
            return conn
        except MesError:
            raise
        except Exception as exc:
            raise MesError(
                f"连接 MES2.5 失败（{self.host}:{self.port}/{self.service_name}）：{exc}"
            ) from exc

    def close(self) -> None:
        try:
            if self._conn is not None:
                self._conn.close()
        except Exception:
            pass
        self._conn = None

    # ------------------------------------------------------------------ #
    def resolve(self, box: str) -> str:
        """返回 MES 里的真实条码（原始形式，未做 > → gt 转换）。"""
        box = (box or "").strip()
        if not box:
            raise MesError("箱号为空")
        if not self.enabled:
            raise MesError("config.json 里 mes.enabled=false，已关闭 MES 查询")
        with self._lock:
            if box in self._cache:
                return self._cache[box]

        sql = (
            "select SN from MES.T_CUSTOMS_CHECK_BOX_PIC "
            "where ROWNUM=1 AND sn like :pat"
        )
        pattern = f"%{box}%"
        last_error = ""
        for attempt in range(2):
            try:
                if self._conn is None:
                    self._conn = self._connect()
                cur = self._conn.cursor()
                try:
                    cur.execute(sql, pat=pattern)
                    row = cur.fetchone()
                finally:
                    try:
                        cur.close()
                    except Exception:
                        pass
                if not row or not str(row[0] or "").strip():
                    raise MesError(f"MES 中查不到箱号 {box} 对应的真实条码")
                real = str(row[0]).strip()
                with self._lock:
                    self._cache[box] = real
                if self.log is not None:
                    try:
                        self.log.info("箱号映射", f"{box} → {real}（MES2.5）")
                    except Exception:
                        pass
                return real
            except MesError:
                raise
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                self.close()
                if attempt == 0:
                    continue
        raise MesError(f"查询 MES2.5 失败（{self._dsn()}）：{last_error}")
