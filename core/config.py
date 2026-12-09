"""配置读写：config.json（不含敏感信息，可随程序分发）。"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path


def resource_dir() -> Path:
    """只读资源目录：源码运行=项目目录；PyInstaller 打包后=解包临时目录。"""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    """可写目录：config/日志/下载/浏览器配置都放在 exe 旁边（源码运行时是项目目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


BASE_DIR = app_dir()
RESOURCE_DIR = resource_dir()
CONFIG_PATH = BASE_DIR / "config.json"

DEFAULTS: dict = {
    "app": {"host": "127.0.0.1", "port": 8765, "open_browser": True},
    "browser": {
        "cdp_url": "http://127.0.0.1:9222",
        "user_data_dir": "./browser-profiles",
        "channel": "chrome",
        "slow_mo_ms": 120,
        "default_timeout_ms": 25000,
        "download_dir": "./downloads",
        "log_dir": "./logs",
        "snapshot_dir": "./logs/snapshots",
        "debug_keep_open": True,
        "auto_launch": True,
        "prefer_default_browser": True,
        "background_mode": True,
        "quiet_ms": 900,
        "mute_dialog": False,
        "clear_cache_on_finish": True,
    },
    "customs": {
        "url": "https://swapp.singlewindow.cn/deskserver/sw/deskIndex?menu_id=dec001",
        "menu_path": ["货物申报", "商品检验", "出口锂电包装", "信息补录"],
        "entry_url": (
            "https://swapp.singlewindow.cn/elbpwebserver/sw/elbp/view/reUploadQuery"
            "?ngBasePath=https%3A%2F%2Fswapp.singlewindow.cn%3A443%2Felbpwebserver%2F"
        ),
        "status_value": "暂存",
        "status_code": "1",
        "time_mode": "preset",
        "time_range": "三个月",
        "date_start": "",
        "date_end": "",
        "category_prefix": "包装外观各面图片",
        "strict_filter": True,
        "max_records": 0,
        "step_timeout_ms": 25000,
    },
    "sci": {
        "url": "https://sci.desaybattery.com/",
        "judgment_api": "https://sci.desaybattery.com/api/external/judgment",
        "api_key": "",
        "image_base_url": "http://10.3.5.83:8080/images/customs-check/",
        "image_base_url_fallback": "http://10.3.5.83:9090/customs-check/",
        "request_timeout_s": 20,
        "download_workers": 4,
    },
    "mes": {
        "enabled": True,
        "host": "10.3.4.4",
        "port": 1521,
        "service_name": "MESDG",
        "user": "mes",
        "password_enc": "",
        "connect_timeout_s": 8,
        "query_timeout_s": 10,
    },
    "images": {
        "max_file_mb": 3.9,
        "compress_when_mb": 3.5,
        "max_dimension": 2600,
        "jpeg_quality": 88,
        "categories": [
            {"code": "A1", "keywords": ["label", "标签"]},
            {"code": "A2", "keywords": ["sn", "序列号"]},
            {"code": "A3", "keywords": ["topclose", "封口"]},
            {"code": "A4", "keywords": ["topopen", "开口"]},
            {"code": "B1", "keywords": ["un"]},
            {"code": "B2", "keywords": ["b2"]},
            {"code": "B3", "keywords": ["b3"]},
            {"code": "B4", "keywords": ["b4"]},
            {"code": "C1", "keywords": ["c1"]},
        ],
    },
}


def _merge(base: dict, extra: dict) -> dict:
    """递归合并：extra 覆盖 base，缺失项用默认值补齐。"""
    out = copy.deepcopy(base)
    if not isinstance(extra, dict):
        return out
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: Path | str | None = None) -> dict:
    target = Path(path) if path else CONFIG_PATH
    if path is None:
        ensure_config_file()
    data: dict = {}
    if target.exists():
        try:
            data = json.loads(target.read_text(encoding="utf-8-sig"))
        except Exception:
            data = {}
    cfg = _merge(DEFAULTS, data)
    cfg["_base_dir"] = str(BASE_DIR)
    cfg["_config_path"] = str(target)
    return cfg


def ensure_config_file() -> Path:
    """第一次运行（尤其是 exe）时，把随包的默认配置复制到 exe 旁边。"""
    if CONFIG_PATH.exists():
        return CONFIG_PATH
    source = RESOURCE_DIR / "config.json"
    try:
        if source.exists() and source.resolve() != CONFIG_PATH.resolve():
            CONFIG_PATH.write_bytes(source.read_bytes())
        else:
            save_config(_merge(DEFAULTS, {}))
    except Exception:
        pass
    return CONFIG_PATH


def save_config(cfg: dict, path: Path | str | None = None) -> Path:
    target = Path(path) if path else CONFIG_PATH
    data = {k: v for k, v in cfg.items() if not k.startswith("_")}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return target


def resolve(cfg: dict, value: str) -> Path:
    """把配置里的相对路径解析成绝对路径（相对程序目录）。"""
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path(cfg["_base_dir"]) / path
    return path.resolve()


def ensure_dirs(cfg: dict) -> dict[str, Path]:
    dirs = {
        "download": resolve(cfg, cfg["browser"]["download_dir"]),
        "log": resolve(cfg, cfg["browser"]["log_dir"]),
        "snapshot": resolve(cfg, cfg["browser"]["snapshot_dir"]),
        "profile": resolve(cfg, cfg["browser"]["user_data_dir"]),
    }
    for path in dirs.values():
        path.mkdir(parents=True, exist_ok=True)
    return dirs


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))
