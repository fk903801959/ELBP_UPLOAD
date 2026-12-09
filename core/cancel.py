"""全局“停止”信号。

用户点「停止」后要立刻中断所有等待：所有 sleep / 轮询都会在这里检查，
一旦收到停止指令就抛 :class:`StopRequested`。

``StopRequested`` 故意继承 ``BaseException``：业务代码里大量 ``except Exception``
是给“页面没找到元素”兜底的，停止信号不能被它们吞掉。
"""

from __future__ import annotations

import threading
import time


class StopRequested(BaseException):
    """用户点了停止（立即中断）。"""


class CancelToken:
    """线程间共享的停止标记。"""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._suspended = 0
        self._requested_at = 0.0

    # ------------------------------------------------------------------ #
    def reset(self) -> None:
        with self._lock:
            self._event.clear()
            self._suspended = 0
            self._requested_at = 0.0

    def request(self) -> None:
        with self._lock:
            if not self._event.is_set():
                self._requested_at = time.monotonic()
            self._event.set()

    def is_set(self) -> bool:
        return self._event.is_set()

    def requested_at(self) -> float:
        return self._requested_at

    def elapsed(self) -> float:
        """距离点“停止”过了多少秒（没点过则为 0）。"""
        started = self._requested_at
        return (time.monotonic() - started) if started else 0.0

    # ------------------------------------------------------------------ #
    def suspend(self) -> None:
        """收尾阶段暂时屏蔽停止信号，避免清理逻辑被反复打断。"""
        with self._lock:
            self._suspended += 1

    def restore(self) -> None:
        with self._lock:
            self._suspended = max(0, self._suspended - 1)

    def check(self) -> None:
        with self._lock:
            if self._suspended:
                return
        if self._event.is_set():
            raise StopRequested("用户已停止任务")

    # ------------------------------------------------------------------ #
    def sleep(self, seconds: float) -> None:
        """可中断的 sleep：最多 100ms 检查一次停止信号。"""
        deadline = time.monotonic() + max(0.0, float(seconds))
        while True:
            self.check()
            left = deadline - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(0.1, left))


TOKEN = CancelToken()


def token() -> CancelToken:
    return TOKEN


def check() -> None:
    TOKEN.check()


def sleep(seconds: float) -> None:
    TOKEN.sleep(seconds)


def request() -> None:
    TOKEN.request()


def reset() -> None:
    TOKEN.reset()
