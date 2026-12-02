"""Short-lived bot state for grouping receipts (F13): albums and "Add another receipt".

Kept in process memory on purpose: both only live for seconds or minutes.
After a restart a pending "Add another receipt" is simply forgotten.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

log = logging.getLogger(__name__)

ALBUM_WAIT_S = 2.0           # wait this long after the last photo of a media group
MANUAL_LINK_WINDOW_S = 600   # "the next photo within 10 minutes joins that purchase"


class AlbumCollector:
    """Collects the photos of one Telegram media group, then calls `on_complete` once."""

    def __init__(self, wait_s: float = ALBUM_WAIT_S) -> None:
        self.wait_s = wait_s
        self._items: dict[str, list[Any]] = {}
        self._last: dict[str, float] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    def add(self, key: str, item: Any, on_complete: Callable[[list[Any]], Awaitable[None]]) -> None:
        self._items.setdefault(key, []).append(item)
        self._last[key] = time.monotonic()
        if key not in self._tasks:
            self._tasks[key] = asyncio.create_task(self._flush_later(key, on_complete))

    async def _flush_later(self, key: str, on_complete: Callable[[list[Any]], Awaitable[None]]) -> None:
        try:
            while (remaining := self._last[key] + self.wait_s - time.monotonic()) > 0:
                await asyncio.sleep(remaining)
            items = self._items.pop(key)
            self._last.pop(key, None)
            self._tasks.pop(key, None)
            await on_complete(items)
        except Exception:
            log.exception("album processing failed")


class PendingLinks:
    """telegram_id -> receipt the next photo should be linked to."""

    def __init__(self, window_s: float = MANUAL_LINK_WINDOW_S) -> None:
        self.window_s = window_s
        self._pending: dict[int, tuple[int, float]] = {}

    def set(self, telegram_id: int, receipt_id: int) -> None:
        self._pending[telegram_id] = (receipt_id, time.monotonic() + self.window_s)

    def pop(self, telegram_id: int) -> int | None:
        entry = self._pending.pop(telegram_id, None)
        if entry is None or entry[1] < time.monotonic():
            return None
        return entry[0]

    def clear(self, telegram_id: int) -> None:
        self._pending.pop(telegram_id, None)


albums = AlbumCollector()
pending_links = PendingLinks()
