"""Live events for open pages: anything published reaches every subscriber's queue (the console's
SSE streams). In-process, nothing stored: the run logs are the record."""

from __future__ import annotations

import queue
import threading


class EventHub:
    def __init__(self, backlog: int = 1000):
        self.backlog = backlog
        self._subs: list[queue.Queue] = []
        self._lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        q = queue.Queue(self.backlog)
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def publish(self, item: dict) -> None:
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(item)
            except queue.Full:  # ponytail: a page that stopped reading misses events; it replays the log
                pass
