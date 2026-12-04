"""A company the user watches (D2), or one the agent suggests (D3). Its jobs come from one feed: its
ATS board when one is known, else its own careers page."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Company:
    name: str
    website: str | None = None
    careers_url: str | None = None
    ats: str | None = None  # a source name in the register (greenhouse, lever, ...)
    ats_board: str | None = None
    watch: bool = True
    suggested_by_agent: bool = False
    id: int | None = None

    @property
    def feed(self) -> str | None:
        """The source its jobs are read from: its ATS, "careers" (its own page), or None (not found yet)."""
        return self.ats if self.ats and self.ats_board else "careers" if self.careers_url else None
