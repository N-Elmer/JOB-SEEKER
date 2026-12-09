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
# ponytail: the place tables, tuned on real postings; add a country's rows when its users lose jobs
# to the way boards write places. Other names a country goes by:
COUNTRY_NAMES = {"united arab emirates": ("uae", "u.a.e.", "u.a.e", "emirates"),
                 "united kingdom": ("uk", "great britain", "england", "scotland", "wales"),
                 "united states": ("usa", "u.s.", "us")}
# its cities, so a search for the country keeps a job that names only the city
CITIES = {"united arab emirates": ("dubai", "abu dhabi", "sharjah", "ajman", "ras al khaimah", "fujairah",
                                   "umm al quwain", "al ain")}
# the regions a remote job may be open to that include the country
REGIONS = {"united arab emirates": ("middle east", "mena", "gcc", "gulf", "emea")}
OPEN = ("anywhere", "worldwide", "world wide", "global")  # a remote job open to everyone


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
        """The job is where this search looks: no location given, or one of its places (a city, a
        country by any of its names, a city of a country it names) in the job's location. With
        remote work wanted, also a remote job open to the whole world ("Remote", "Worldwide") or to
        a region of a country it names ("Middle East"); a remote job tied to another place ("US
        only") is not. ponytail: names as written, so "München" misses "Munich"; tables above."""
        place = (location or "").casefold()
        if not place.strip() or not self.locations:
            return True
        parts = {p.strip().casefold() for loc in self.locations for p in loc.split(",") if p.strip()}
        countries = {c for c in COUNTRY_NAMES.keys() | CITIES.keys() | REGIONS.keys()
                     if c in parts or parts & set(COUNTRY_NAMES.get(c, ()))}
        words = parts | {w for c in countries for w in (c, *COUNTRY_NAMES.get(c, ()), *CITIES.get(c, ()))}
        if any(_names(w, place) for w in words):
            return True
        if not (self.remote and (remote or "remote" in place or any(w in place for w in OPEN))):
            return False
        rest = re.sub(r"\b(remote|fully|100%|only|work from home)\b|[^\w%]", "", place)
        return not rest or any(w in place for w in OPEN) or any(_names(r, place) for c in countries for r in REGIONS.get(c, ()))

    def fits_words(self, title: str, text: str) -> bool:
        """A word of its job titles in the job's title, or one of its keywords anywhere in the job."""
        words = {w for t in self.titles for w in re.findall(r"\w{3,}", t.casefold())} - COMMON
        have = set(re.findall(r"\w{3,}", title.casefold()))
        body = f"{title}\n{text}".casefold()
        return bool(words & have) or any(re.search(rf"\b{re.escape(k.casefold())}\b", body) for k in self.keywords if k.strip())


def _names(word: str, place: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", place) is not None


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
