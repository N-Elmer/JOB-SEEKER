"""The user's profile, target searches and approved answers vault (contract 3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

# contract 3: these come only from the vault, never from a CV or a guess
SENSITIVE = ("work_authorisation", "visa_sponsorship", "salary_expectation", "notice_period", "relocation",
             "criminal_record", "disability", "gender", "ethnicity", "veteran_status")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Profile:
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    links: list[str] = field(default_factory=list)
    summary: str | None = None


@dataclass
class Search:
    titles: list[str]
    keywords: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    remote: bool = False
    salary_min: int | None = None
    min_score: int | None = None
    active: bool = True
    id: int | None = None


@dataclass
class Answer:
    """One answer for application forms. Usable only once the user approved this exact text."""
    key: str
    question: str
    answer: str
    approved_at: str | None = None
    updated_at: str = field(default_factory=now)

    @property
    def sensitive(self) -> bool:
        return self.key in SENSITIVE

    @property
    def usable(self) -> bool:
        return self.approved_at is not None

    def edit(self, question: str, answer: str) -> None:
        """New wording voids the approval: the user approves what is used, word for word."""
        if (question, answer) != (self.question, self.answer):
            self.question, self.answer, self.updated_at, self.approved_at = question, answer, now(), None

    def approve(self, yes: bool = True) -> None:
        if not yes:
            self.approved_at = None
        elif self.approved_at is None:
            self.approved_at = now()
