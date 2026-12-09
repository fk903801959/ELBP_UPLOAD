"""云端质检台：图片合格性校验 + 图片列表获取 + 下载（纯 HTTP，效率最高）。

业务规则（2026-11 调整后）：
1. 校验接口 ``GET {judgment_api}?sn=<箱号>``，Header ``X-Api-Key``；
   返回 ``status`` 里**所有键都是 pass** 才算 OK，否则 NG，不允许上传。

2. 图片列表 ``GET {image_base_url}<箱号>/`` 目录页；
   文件名 = ``<箱号>_<位置代码>_<序列号>.jpg``；
   同一「箱号+位置」有多个版本时，只取**序列号最大**的那一张。

3. 图片直链形如 ``{image_base_url}<箱号>/<文件名>（当前 10.3.5.83:9090）``。

这样每个箱号只需要 2 次轻量请求 + 5 张图并发下载，不再走网页搜索/点击下载。
"""

from __future__ import annotations

import json
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import cancel, images
from .util import norm

# 位置代码（用于排序和日志），与 config.json 的 images.categories 关键字对应
IMAGE_KEYS = ["label", "sn", "topclose", "topopen", "un"]

_IMAGE_EXT = r"(?:jpg|jpeg|png|bmp)"


class SciError(RuntimeError):
    """接口不可用 / 鉴权失败等致命错误，消息可直接展示给用户。"""


@dataclass(frozen=True)
class ImageRef:
    position: str
    serial: int
    name: str
    url: str


@dataclass
class Judgment:
    sn: str
    found: bool = False
    ok: bool = False
    status: dict = field(default_factory=dict)
    message: str = ""
    pi_no: str = ""
    judged_at: str = ""


DEFAULT_IMAGE_BASE = "http://10.3.5.83:8080/images/customs-check/"
DEFAULT_IMAGE_FALLBACK = "http://10.3.5.83:9090/customs-check/"


def _norm_base(url: str) -> str:
    return (url or "").strip().rstrip("/") + "/" if (url or "").strip() else ""


class SciClient:
    def __init__(self, cfg: dict, log, ctl=None) -> None:
        self.cfg = cfg
        self.log = log
        self.ctl = ctl
        sci = cfg["sci"]
        self.judgment_api = str(sci.get("judgment_api") or "").strip()
        self.api_key = str(sci.get("api_key") or "").strip()
        self.base_url = _norm_base(str(sci.get("image_base_url") or ""))
        self.fallback_url = _norm_base(str(sci.get("image_base_url_fallback") or ""))
        # 兼容旧配置：V1.5.8 曾把 9090 写成主地址。9090 只能是备选，
        # 否则旧 config.json 配新 exe 时会一直查 9090 而“没有图片”。
        if self.base_url and self.base_url == _norm_base(DEFAULT_IMAGE_FALLBACK):
            self.base_url = DEFAULT_IMAGE_BASE
            self.fallback_url = DEFAULT_IMAGE_FALLBACK
            self._migrated = True
        elif self.base_url == _norm_base(DEFAULT_IMAGE_BASE) and not self.fallback_url:
            self.fallback_url = DEFAULT_IMAGE_FALLBACK
            self._migrated = False
        else:
            self._migrated = False
        self.timeout = float(sci.get("request_timeout_s") or 20)
        self.workers = max(1, int(sci.get("download_workers") or 4))
        # 内网常见自签/MITM 证书，这里不校验主机名（与浏览器信任策略一致）
        self._ssl = ssl.create_default_context()
        self._ssl.check_hostname = False
        self._ssl.verify_mode = ssl.CERT_NONE
        self._lock = threading.Lock()
        self._fallback_noted = False
        self._primary_errors = 0
        self._skip_primary = False
        self._bases_logged = False

    # ================================================================== #
    # 一、合格性校验
    # ================================================================== #
    def judge(self, sn: str) -> Judgment:
        sn = norm(sn)
        if not sn:
            return Judgment(sn=sn, message="箱号为空")
        if not self.judgment_api:
            raise SciError("config.json 里没有配置 sci.judgment_api")

        url = f"{self.judgment_api}?sn={urllib.parse.quote(sn.upper())}"
        last_error = ""
        for attempt in range(2):
            cancel.check()
            try:
                raw = self._get(url, headers={"X-Api-Key": self.api_key})
                payload = json.loads(raw.decode("utf-8", errors="replace") or "{}")
                return self._parse_judgment(sn, payload)
            except urllib.error.HTTPError as exc:
                detail = _read_error(exc)
                if exc.code in (401, 403):
                    raise SciError(
                        f"校验接口鉴权失败（HTTP {exc.code}）：{detail}\n"
                        "请检查 config.json 里的 sci.api_key 是否正确/是否已过期。"
                    ) from exc
                last_error = f"HTTP {exc.code} {detail}".strip()
            except SciError:
                raise
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            if attempt == 0:
                cancel.sleep(1.0)

        raise SciError(
            f"无法访问校验接口：{last_error}\n地址：{self.judgment_api}\n"
            "请确认已连接内网/VPN。"
        )

    def preflight(self, timeout: float = 8.0) -> None:
        """开跑前确认校验接口可达；不可达立即中止，避免上百个箱号逐个超时。"""
        if not self.judgment_api:
            raise SciError("config.json 里没有配置 sci.judgment_api")
        url = f"{self.judgment_api}?sn=__preflight__"
        try:
            self._get(url, headers={"X-Api-Key": self.api_key}, timeout=timeout)
            return
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise SciError(
                    f"校验接口鉴权失败（HTTP {exc.code}）：请检查 config.json 里的 sci.api_key。"
                ) from exc
            self.log.warn("云端校验", f"预检返回 HTTP {exc.code}，服务可达，继续")
            return
        except Exception as exc:
            raise SciError(
                f"云端校验接口无法访问：{exc}\n"
                f"地址：{self.judgment_api}\n"
                "请检查内网/VPN 是否已连接（在浏览器里打开 https://sci.desaybattery.com/ 确认能访问）。"
            ) from exc

    def judge_many(self, sn_list: list[str]) -> dict[str, Judgment]:
        """批量校验（分批并发）：一旦出现系统性失败，立即停止剩余请求。"""
        targets = [norm(sn) for sn in sn_list if norm(sn)]
        if not targets:
            return {}

        result: dict[str, Judgment] = {}
        workers = min(max(1, self.workers * 2), len(targets))
        chunk_size = max(workers * 2, 8)
        for start in range(0, len(targets), chunk_size):
            cancel.check()
            part = targets[start : start + chunk_size]
            pool = ThreadPoolExecutor(max_workers=workers)
            try:
                futures = {pool.submit(self.judge, sn): sn for sn in part}
                pending = set(futures)
                while pending:
                    cancel.check()
                    done, pending = wait(pending, timeout=0.3)
                    for future in done:
                        result[futures[future]] = future.result()
            finally:
                # 停止时不再等正在跑的网络请求
                pool.shutdown(wait=False, cancel_futures=True)
            self.log.info("云端校验", f"已校验 {len(result)}/{len(targets)} 个箱号")
        return result

    def _parse_judgment(self, sn: str, payload: dict) -> Judgment:
        found = bool(payload.get("found"))
        status = payload.get("status") or {}
        if not found:
            return Judgment(sn=sn, found=False, status=status, message="质检台没有该箱号的记录")

        bad = {
            key: val
            for key, val in status.items()
            if str(val).strip().lower() != "pass"
        }
        ok = bool(status) and not bad
        message = ""
        if not status:
            message = "接口没有返回 status，无法判定"
        elif bad:
            message = "总判不通过：" + "，".join(f"{k}={v}" for k, v in bad.items())
        return Judgment(
            sn=sn,
            found=True,
            ok=ok,
            status=status,
            message=message,
            pi_no=str(payload.get("piNo") or ""),
            judged_at=str(payload.get("judgedAt") or ""),
        )

    # ================================================================== #
    # 二、图片列表
    # ================================================================== #
    def list_images(self, sn: str) -> list[ImageRef]:
        sn = norm(sn)
        if not sn:
            return []
        if not self.base_url and not self.fallback_url:
            raise SciError("config.json 里没有配置 sci.image_base_url")

        bases: list[str] = []
        for base in (self.base_url, self.fallback_url):
            base = (base or "").strip()
            if base and base not in bases:
                bases.append(base)
        if self._skip_primary and len(bases) > 1:
            bases = [b for b in bases if b != self.base_url]
        if not self._bases_logged:
            self._bases_logged = True
            self.log.info(
                "图片目录",
                f"主地址：{self.base_url or '（未配置）'}；备选：{self.fallback_url or '（无）'}",
            )
            if self._migrated:
                self.log.warn(
                    "图片目录",
                    "检测到旧配置把 9090 当成了主地址，已自动改为 8080 主 / 9090 备"
                    "（config.json 不需要手工改）。",
                )

        notes: list[str] = []
        errors: list[str] = []
        reached = False
        for index, base in enumerate(bases):
            cancel.check()
            url = urllib.parse.urljoin(base, urllib.parse.quote(sn, safe="") + "/")
            try:
                raw = self._get(url)
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    reached = True
                    notes.append(f"{base} HTTP 404")
                    continue
                errors.append(f"HTTP {exc.code}：{url}")
                notes.append(f"{base} HTTP {exc.code}")
                continue
            except SciError:
                raise
            except Exception as exc:
                if base == self.base_url and len(bases) > 1:
                    self._primary_errors += 1
                    if self._primary_errors >= 2 and not self._skip_primary:
                        self._skip_primary = True
                        self.log.warn(
                            "图片目录",
                            "主地址连续连接失败，本次运行后续箱号直接使用备选地址。",
                        )
                errors.append(f"{type(exc).__name__}: {exc}（{url}）")
                notes.append(f"{base} {type(exc).__name__}")
                continue

            reached = True
            html = raw.decode("utf-8", errors="replace")
            refs = self._parse_listing(sn, url, html)
            if refs:
                if index > 0 and not self._fallback_noted:
                    self._fallback_noted = True
                    reason = errors[0] if errors else "主地址目录里没有图片"
                    self.log.warn(
                        "图片目录",
                        f"{sn}：主地址没取到图片（{reason}），已改用备选地址 {base}"
                        "（本次运行只提示一次；后续箱号仍先试主地址，取不到再走备选）。",
                    )
                return refs
            notes.append(f"{base} 目录里 0 张")

        if notes:
            self.log.info("图片目录", f"{sn}：都没有取到图片（{'；'.join(notes)}）")
        if not reached and errors:
            raise SciError("无法访问图片目录：" + "；".join(errors[:2]))
        return []

    def _parse_listing(self, sn: str, dir_url: str, html: str) -> list[ImageRef]:
        hrefs = re.findall(r'href="([^"]+)"', html) + re.findall(r"href='([^']+)'", html)
        with_serial = re.compile(
            rf"^{re.escape(sn)}_(?P<pos>[A-Za-z0-9]+)_(?P<serial>\d+)\.{_IMAGE_EXT}$", re.I
        )
        plain = re.compile(rf"^{re.escape(sn)}_(?P<pos>[A-Za-z0-9]+)\.{_IMAGE_EXT}$", re.I)

        best: dict[str, ImageRef] = {}
        versions = 0
        for href in hrefs:
            name = urllib.parse.unquote(href.rsplit("/", 1)[-1])
            if not name or name.startswith("."):
                continue
            match = with_serial.match(name)
            serial = 0
            if match:
                serial = int(match.group("serial"))
            else:
                match = plain.match(name)
                if not match:
                    continue
            position = match.group("pos").lower()
            versions += 1
            current = best.get(position)
            if current is None or serial > current.serial:
                best[position] = ImageRef(
                    position=position,
                    serial=serial,
                    name=name,
                    url=urllib.parse.urljoin(dir_url, urllib.parse.quote(name)),
                )

        if versions > len(best):
            self.log.info(
                "图片列表",
                f"{sn}：目录里 {versions} 个文件，按“同位置取序列号最大”保留 {len(best)} 张",
            )
        return sorted(best.values(), key=_sort_key)

    # ================================================================== #
    # 三、下载
    # ================================================================== #
    def download(self, sn: str, dest_dir: Path, refs: Optional[list[ImageRef]] = None) -> list[Path]:
        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        if refs is None:
            refs = self.list_images(sn)
        if not refs:
            return []

        results: dict[str, Path] = {}
        failures: list[str] = []
        todo: list[ImageRef] = []
        for ref in refs:
            target = dest_dir / images.safe_name(ref.name)
            if target.exists() and target.stat().st_size > 0:
                results[ref.name] = target
            else:
                todo.append(ref)

        if todo:
            cancel.check()
            pool = ThreadPoolExecutor(max_workers=min(self.workers, len(todo)))
            try:
                futures = {pool.submit(self._download_one, ref, dest_dir): ref for ref in todo}
                pending = set(futures)
                while pending:
                    cancel.check()
                    done, pending = wait(pending, timeout=0.3)
                    for future in done:
                        ref = futures[future]
                        try:
                            results[ref.name] = future.result()
                        except Exception as exc:
                            failures.append(f"{ref.name}: {exc}")
            finally:
                pool.shutdown(wait=False, cancel_futures=True)

        if failures:
            self.log.warn("下载图片", f"{sn}：{len(failures)} 张下载失败 -> {failures[:2]}")

        return [results[ref.name] for ref in refs if ref.name in results]

    def _download_one(self, ref: ImageRef, dest_dir: Path) -> Path:
        target = dest_dir / images.safe_name(ref.name)
        last = ""
        for attempt in range(2):
            try:
                data = self._get(ref.url, timeout=max(self.timeout, 30))
                if not data:
                    raise RuntimeError("空文件")
                tmp = target.with_name(target.name + ".part")
                tmp.write_bytes(data)
                tmp.replace(target)
                return target
            except Exception as exc:
                last = f"{type(exc).__name__}: {exc}"
                if attempt == 0:
                    time.sleep(0.6)
        raise RuntimeError(last)

    # ================================================================== #
    # HTTP
    # ================================================================== #
    def _get(self, url: str, headers: Optional[dict] = None, timeout: Optional[float] = None) -> bytes:
        request = urllib.request.Request(
            _encode_url(url),
            headers={
                "User-Agent": "ELBP-Image-Uploader/1.1 (+Windows)",
                "Accept": "*/*",
                **(headers or {}),
            },
        )
        with urllib.request.urlopen(
            request, timeout=timeout or self.timeout, context=self._ssl
        ) as resp:
            return resp.read()


def _sort_key(ref: ImageRef):
    position = ref.position.lower()
    order = IMAGE_KEYS.index(position) if position in IMAGE_KEYS else len(IMAGE_KEYS)
    return (order, position)


def _read_error(exc: urllib.error.HTTPError, limit: int = 200) -> str:
    try:
        body = exc.read().decode("utf-8", errors="replace")
        return body[:limit]
    except Exception:
        return ""


def _encode_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    path = urllib.parse.quote(urllib.parse.unquote(parts.path), safe="/:@")
    query = urllib.parse.quote(urllib.parse.unquote(parts.query), safe="=&?/:@+%")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, query, parts.fragment))
