"""运行日志：每次运行一个 .jsonl + 一个 .log + 一个 .csv（上传明细）。

- jsonl：给界面和后续程序读取，字段完整；
- log  ：给人看，一行一条；
- csv  ：只记上传结果，方便用 Excel 汇总。
"""

from __future__ import annotations

import csv
import json
import threading
import time
from pathlib import Path
from typing import Any, Optional

LEVELS = {"info": "信息", "ok": "成功", "warn": "警告", "error": "失败", "step": "步骤"}


class RunLogger:
    def __init__(self, log_dir: Path, keep_memory: int = 3000) -> None:
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.keep_memory = keep_memory
        self.run_id = ""
        self._jsonl = None
        self._text = None
        self._csv = None
        self._lock = threading.RLock()
        self._seq = 0
        self._memory: list[dict] = []
        self._csv_keys = ["时间", "阶段", "通知编号", "生产批次号", "序号", "箱号", "类别", "文件名", "结果", "说明"]

    # ------------------------------------------------------------------ #
    @property
    def memory(self) -> list[dict]:
        with self._lock:
            return list(self._memory)

    def since(self, after: int) -> list[dict]:
        with self._lock:
            return [r for r in self._memory if r["id"] > after]

    # ------------------------------------------------------------------ #
    def new_run(self, prefix: str = "run") -> str:
        with self._lock:
            self.close()
            self.run_id = time.strftime(f"{prefix}-%Y%m%d-%H%M%S")
            self._seq = 0
            self._memory.clear()
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            self._jsonl = open(self.log_dir / f"{self.run_id}.jsonl", "a", encoding="utf-8")
            self._text = open(self.log_dir / f"{self.run_id}.log", "a", encoding="utf-8")
            self._csv = open(self.log_dir / f"{self.run_id}.csv", "a", encoding="utf-8-sig", newline="")
            self._text.write(f"===== {self.run_id} 开始于 {stamp} =====\n")
            self._text.flush()
            writer = csv.DictWriter(self._csv, fieldnames=self._csv_keys)
            writer.writeheader()
            self._csv.flush()
            return self.run_id

    def close(self) -> None:
        with self._lock:
            for fh in (self._jsonl, self._text, self._csv):
                try:
                    if fh:
                        fh.flush()
                        fh.close()
                except Exception:
                    pass
            self._jsonl = self._text = self._csv = None

    # ------------------------------------------------------------------ #
    def event(self, level: str, stage: str, message: str, **fields: Any) -> dict:
        level = level if level in LEVELS else "info"
        with self._lock:
            self._seq += 1
            rec = {
                "id": self._seq,
                "ts": time.strftime("%H:%M:%S"),
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "level": level,
                "stage": stage,
                "message": message,
            }
            for key, value in fields.items():
                if value is not None and value != "":
                    rec[key] = value
            self._memory.append(rec)
            if len(self._memory) > self.keep_memory:
                self._memory = self._memory[-self.keep_memory :]

            try:
                if self._jsonl:
                    self._jsonl.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    self._jsonl.flush()
            except Exception:
                pass

            try:
                if self._text:
                    extra = " ".join(f"{k}={v}" for k, v in rec.items() if k not in ("id", "ts", "time", "level", "stage", "message"))
                    self._text.write(
                        f"[{rec['time']}] [{LEVELS[level]}] [{stage}] {message}"
                        + (f"  <{extra}>" if extra else "")
                        + "\n"
                    )
                    self._text.flush()
            except Exception:
                pass

            return rec

    # ------------------------------------------------------------------ #
    def info(self, stage: str, message: str, **fields: Any) -> dict:
        return self.event("info", stage, message, **fields)

    def step(self, stage: str, message: str, **fields: Any) -> dict:
        return self.event("step", stage, message, **fields)

    def ok(self, stage: str, message: str, **fields: Any) -> dict:
        return self.event("ok", stage, message, **fields)

    def warn(self, stage: str, message: str, **fields: Any) -> dict:
        return self.event("warn", stage, message, **fields)

    def error(self, stage: str, message: str, **fields: Any) -> dict:
        return self.event("error", stage, message, **fields)

    # ------------------------------------------------------------------ #
    def upload_row(
        self,
        *,
        stage: str,
        notice: str,
        batch: str,
        seq: str,
        box: str,
        code: str,
        filename: str,
        result: str,
        remark: str = "",
    ) -> None:
        """写一行上传明细到 csv（同时不影响主日志）。"""
        with self._lock:
            try:
                if self._csv:
                    writer = csv.DictWriter(self._csv, fieldnames=self._csv_keys)
                    writer.writerow(
                        {
                            "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "阶段": stage,
                            "通知编号": notice,
                            "生产批次号": batch,
                            "序号": seq,
                            "箱号": box,
                            "类别": code,
                            "文件名": filename,
                            "结果": result,
                            "说明": remark,
                        }
                    )
                    self._csv.flush()
            except Exception:
                pass

    # ------------------------------------------------------------------ #
    def list_runs(self, limit: int = 50) -> list[dict]:
        out: list[dict] = []
        for path in sorted(self.log_dir.glob("run-*.jsonl"), reverse=True)[:limit]:
            info = {"run_id": path.stem, "created": "", "events": 0, "errors": 0, "uploads": 0}
            try:
                info["created"] = time.strftime(
                    "%Y-%m-%d %H:%M:%S", time.localtime(path.stat().st_mtime)
                )
                with open(path, "r", encoding="utf-8") as fh:
                    for line in fh:
                        try:
                            rec = json.loads(line)
                        except Exception:
                            continue
                        info["events"] += 1
                        if rec.get("level") == "error":
                            info["errors"] += 1
                        if rec.get("stage") == "上传":
                            info["uploads"] += 1
            except Exception:
                pass
            out.append(info)
        return out

    def read_run(self, run_id: str, limit: int = 5000) -> Optional[list[dict]]:
        path = self.log_dir / f"{safe_run_id(run_id)}.jsonl"
        if not path.exists():
            return None
        out: list[dict] = []
        try:
            with open(path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        out.append(json.loads(line))
                    except Exception:
                        continue
        except Exception:
            return out
        return out[-limit:]


def safe_run_id(value: str) -> str:
    return "".join(ch for ch in (value or "") if ch.isalnum() or ch in "-_")[:80]
