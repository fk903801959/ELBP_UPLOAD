"""图片处理：文件名→随附单据类别映射、超限压缩。

云端下载下来的文件名形如：

    ASKXVE1G43500342_label.jpg     -> A1 标签面
    ASKXVE1G43500342_sn.jpg        -> A2 SN 面
    ASKXVE1G43500342_topclose.jpg  -> A3 封口顶部
    ASKXVE1G43500342_topopen.jpg   -> A4 开口顶部
    ASKXVE1G43500342_un.jpg        -> B1 UN 面

映射规则写在 config.json 的 images.categories[].keywords 里，可自行调整。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Sequence

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"}
_CHINESE = re.compile(r"[\u4e00-\u9fff]")


# --------------------------------------------------------------------------- #
def is_image(path: Path | str) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTS


def _tokens(stem: str) -> list[str]:
    return [t for t in re.split(r"[^0-9a-zA-Z\u4e00-\u9fff]+", stem.lower()) if t]


def _keyword_hit(stem: str, keyword: str) -> bool:
    kw = (keyword or "").strip().lower()
    if not kw:
        return False
    if _CHINESE.search(kw):
        return kw in stem.lower()
    toks = _tokens(stem)
    if kw in toks:
        return True
    # topclose / topopen 这类复合词，允许连在一起出现
    return len(kw) >= 5 and kw in re.sub(r"[^0-9a-z]", "", stem.lower())


def map_categories(
    files: Iterable[Path], categories: Sequence[dict]
) -> tuple[dict[str, Path], bool]:
    """按“实际图片张数”决定上传几个类别。

    5 张 → A1~B1；7 张 → A1~B3（类别顺序取自 config.json）。
    先按文件名关键字匹配，剩余文件按文件名顺序补位，并标记为“猜测”。
    """
    pool = sorted([Path(f) for f in files if is_image(f)], key=lambda p: p.name.lower())
    cats = [c for c in categories if c.get("code")]
    if not pool or not cats:
        return {}, False

    wanted = cats[: len(pool)]
    result: dict[str, Path] = {}
    used: set[Path] = set()

    for cat in wanted:
        keywords = [k for k in (cat.get("keywords") or []) if k]
        for path in pool:
            if path in used:
                continue
            stem = path.stem
            if any(_keyword_hit(stem, kw) for kw in keywords):
                result[cat["code"]] = path
                used.add(path)
                break

    leftover_files = [p for p in pool if p not in used]
    leftover_cats = [c for c in wanted if c["code"] not in result]
    guessed = bool(leftover_cats)
    for cat, path in zip(leftover_cats, leftover_files):
        result[cat["code"]] = path

    return result, guessed


# --------------------------------------------------------------------------- #
def prepare_for_upload(path: Path, cfg: dict, work_dir: Path) -> tuple[Path, str]:
    """超过大小限制时压缩，返回 (可用于上传的文件, 说明)。

    海关提示：单个文件不能超过 4M。这里默认 3.5M 以上就压，压到 3.9M 以下。
    """
    path = Path(path)
    max_mb = float(cfg.get("max_file_mb", 3.9))
    when_mb = float(cfg.get("compress_when_mb", 3.5))
    try:
        size_mb = path.stat().st_size / 1048576
    except OSError:
        return path, "文件不存在"
    if size_mb <= when_mb:
        return path, ""

    try:
        from PIL import Image
    except Exception:
        return path, f"体积 {size_mb:.1f}MB 超限，但未安装 Pillow，无法压缩"

    work_dir.mkdir(parents=True, exist_ok=True)
    target = work_dir / (path.stem + "_c.jpg")
    try:
        with Image.open(path) as img:
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            max_dim = int(cfg.get("max_dimension", 2600) or 2600)
            quality = int(cfg.get("jpeg_quality", 88) or 88)
            for attempt in range(6):
                frame = img.copy()
                width, height = frame.size
                longest = max(width, height)
                limit = max_dim // (2 ** min(attempt, 2))
                if longest > limit:
                    ratio = limit / float(longest)
                    frame = frame.resize((max(1, int(width * ratio)), max(1, int(height * ratio))))
                frame.save(target, "JPEG", quality=max(55, quality - attempt * 8), optimize=True)
                if target.stat().st_size / 1048576 <= max_mb:
                    return target, f"已压缩：{size_mb:.1f}MB → {target.stat().st_size / 1048576:.1f}MB"
    except Exception as exc:
        return path, f"压缩失败（{exc}），按原文件上传"
    return target, f"压缩后仍超过 {max_mb}MB"


def safe_name(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip().strip(".")
    return cleaned or "image"
