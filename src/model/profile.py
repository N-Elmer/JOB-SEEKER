"""The user's profile, target searches and approved answers vault (contract 3)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

# contract 3: these come only from the vault, never from a CV or a guess
SENSITIVE = ("work_authorisation", "visa_sponsorship", "salary_expectation", "notice_period", "relocation",
             "criminal_record", "disability", "gender", "ethnicity", "veteran_status")


# job title words too common to say what a job is about
COMMON = {"senior", "junior", "lead", "head", "principal", "staff", "intern", "the", "and", "for", "with", "remote"}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Profile:
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    links: list[str] = field(default_factory=list)
    summary: str | None = None

    def personal(self, text: str) -> bool:
        """Does a CV paragraph hold the user's name, an email, their phone or one of their links? Such
        paragraphs never go to a cloud role (they need none of it) and are never edited."""
        t, phone = text.casefold(), re.sub(r"\D", "", self.phone or "")
        return bool(EMAIL.search(text)) or any(x.strip().casefold() in t for x in (self.name, self.email, *self.links)
                                               if x and x.strip()) \
            or (len(phone) >= 7 and phone in re.sub(r"\D", "", text))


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

    def fits_place(self, location: str | None, remote: bool | None) -> bool:
        """The job is where this search looks: no location given, a part of one of its locations in
        the job's (a city or a country), or remote when the search takes remote work. ponytail:
        names as written, so "München" misses "Munich"; add aliases if good jobs are filtered."""
        place = (location or "").casefold()
        if not place.strip() or not self.locations:
            return True
        if self.remote and (remote or any(w in place for w in ("remote", "anywhere", "worldwide"))):
            return True
        parts = {p.strip().casefold() for loc in self.locations for p in loc.split(",") if p.strip()}
        return any(re.search(rf"\b{re.escape(p)}\b", place) for p in parts)

    def fits_words(self, title: str, text: str) -> bool:
        """A word of its job titles in the job's title, or one of its keywords anywhere in the job."""
        words = {w for t in self.titles for w in re.findall(r"\w{3,}", t.casefold())} - COMMON
        have = set(re.findall(r"\w{3,}", title.casefold()))
        body = f"{title}\n{text}".casefold()
        return bool(words & have) or any(re.search(rf"\b{re.escape(k.casefold())}\b", body) for k in self.keywords if k.strip())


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
