from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Generic, Optional, TypeVar


T = TypeVar("T")


@dataclass
class BufferStats:
    pushed: int = 0
    dropped: int = 0
    taken: int = 0


class LatestFrameBuffer(Generic[T]):
    """Single-slot latest-only buffer.

    A new item overwrites any older unsent item, keeping queue depth fixed at 1.
    """

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._latest: Optional[T] = None
        self._closed = False
        self._stats = BufferStats()

    def put(self, item: T) -> None:
        with self._condition:
            if self._closed:
                return
            if self._latest is not None:
                self._stats.dropped += 1
            self._latest = item
            self._stats.pushed += 1
            self._condition.notify_all()

    def get(self, timeout: Optional[float] = None) -> Optional[T]:
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._condition:
            while self._latest is None and not self._closed:
                if deadline is None:
                    self._condition.wait()
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._condition.wait(remaining)
            if self._latest is None:
                return None
            item = self._latest
            self._latest = None
            self._stats.taken += 1
            return item

    def close(self) -> None:
        with self._condition:
            self._closed = True
            self._condition.notify_all()

    def stats(self) -> BufferStats:
        with self._condition:
            return BufferStats(
                pushed=self._stats.pushed,
                dropped=self._stats.dropped,
                taken=self._stats.taken,
            )

