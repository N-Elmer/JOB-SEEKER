"""One agent run: a headless CLI session for one role. It starts running and ends once, in one of the
final states; the class refuses anything else."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

FINAL = ("ok", "failed", "stopped", "timeout", "cancelled")  # stopped: the watchdog ended it


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Run:
    role: str
    engine: str
    model: str | None
    effort: str | None
    trigger: str  # user or background (contract 8: the budget caps background runs only)
    job_id: int | None = None
    id: int | None = None
    started: str = ""
    ended: str | None = None
    status: str = "running"
    log_path: str = ""
    error: str | None = None

    def __post_init__(self):
        if self.trigger not in ("user", "background"):
            raise ValueError(f"unknown trigger {self.trigger!r}")
        self.started = self.started or now()

    def finish(self, status: str, error: str | None = None) -> None:
        if self.status != "running":
            raise ValueError(f"run {self.id} already ended as {self.status}")
        if status not in FINAL:
            raise ValueError(f"unknown final status {status!r}")
        self.status, self.error, self.ended = status, error, now()
