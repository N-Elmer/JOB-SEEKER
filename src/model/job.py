"""A job, from the moment a source gives it (D4). It owns how a posting is normalised, the fingerprint
that finds the same job again (company, title and location as written by any source), and its states
(stateMachine.puml); the transitions join with the tasks that need them."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from src.agent.tools.sources.job_source import Posting
from src.model.profile import now

# ponytail: legal forms and tracking parameters seen so far; add more when duplicates slip through
LEGAL = r"\b(inc|incorporated|ltd|limited|llc|llp|plc|gmbh|ag|ab|as|oy|bv|nv|sa|sas|sarl|srl|spa|pty|co|corp|corporation|company|fze|fzco|fz llc)\b"
TRACKING = re.compile(r"^(utm_\w+|ref|refid|source|src|gh_src|lever-source|lever-origin|trk|fbclid|gclid)$", re.I)
GENDER = re.compile(r"\((?:[mwfdxhai*]\s*/\s*)+[mwfdxhai*]\)|\b[mwf]/[mwf](?:/[dx])?\b", re.I)  # (m/w/d), (f/m/x)


def _plain(text: str | None) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", (text or "").casefold()).split())


def norm_company(name: str | None) -> str:
    return " ".join(re.sub(LEGAL, " ", _plain(name)).split())


def norm_title(title: str | None) -> str:
    return _plain(GENDER.sub(" ", title or ""))


def norm_place(location: str | None) -> str:
    """The first part of a location ("Example City" of "Example City, Exampleland")."""
    return _plain((location or "").split(",")[0])


def canonical_url(url: str) -> str:
    """The posting's address without tracking parameters, fragment or trailing slash."""
    p = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)])
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/") or "/", query, ""))


FLAGS = ("ghost", "scam", "location")  # an old or fake-looking posting, a scam, a place the user cannot work from


@dataclass
class Match:
    """The match role's verdict on one job (D5)."""
    job_id: int
    score: int  # 0 to 100
    reasons: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)  # what the job asks that the CV does not show
    flags: list[dict] = field(default_factory=list)  # [{"kind": one of FLAGS, "why": text}]
    run_id: int | None = None


@dataclass
class Tailoring:
    """One round of the tailor role for one job (T2): suggestions the user accepts or not, questions
    for the user, and, once the user has chosen, the files made from the accepted suggestions only
    (cv.docx, cv.pdf, letter.docx, letter.pdf in `folder`). `content_hash` covers both Word files,
    so an approval (T4) is void once either changes. A suggestion the honesty check flagged blocks
    approval until the user confirms it is true (`confirmed`, T3) or makes the files without it."""
    job_id: int
    folder: str
    # [{"n", "doc": "cv" | "letter", "id", "before", "after", "why", "flags": [{"term", "kind"}]}]
    suggestions: list[dict] = field(default_factory=list)
    questions: list[dict] = field(default_factory=list)  # [{"question", "why"}] for the user
    answers: list[dict] = field(default_factory=list)  # [{"question", "answer"}] this round was given
    accepted: list[int] | None = None  # the suggestions the files were made with; None before
    refused: list[str] = field(default_factory=list)  # suggestions the code dropped, and why
    fit: list[str] = field(default_factory=list)  # what no longer fits its page
    note: str = ""
    content_hash: str = ""
    run_id: int | None = None
    created_at: str = field(default_factory=lambda: now())
    confirmed: list[int] = field(default_factory=list)  # flagged suggestions the user says are true
    id: int | None = None

    def unconfirmed(self) -> list[int]:
        """The accepted suggestions with honesty flags the user has not confirmed yet."""
        return [s["n"] for s in self.suggestions if s["n"] in (self.accepted or []) and s["flags"]
                and s["n"] not in self.confirmed]


@dataclass
class Job:
    url: str
    title: str
    fingerprint: str
    first_seen: str
    source_id: int | None = None
    company_id: int | None = None
    company: str | None = None
    location: str | None = None
    remote: bool | None = None
    posted_at: str | None = None
    description_text: str = ""
    snapshot_dir: str | None = None
    state: str = "discovered"
    prefilter_score: float | None = None
    filter_reason: str | None = None
    duplicate_of: int | None = None
    snooze_until: str | None = None  # a snoozed job comes back for review then (T3)
    id: int | None = None

    @classmethod
    def from_posting(cls, p: Posting, source_id: int | None = None, company_id: int | None = None,
                     company: str | None = None) -> Job:
        """`company`: the watched company's name, for sources that do not name it (Lever, Ashby)."""
        name = p.company or company
        url = canonical_url(p.url)
        key = f"{norm_company(name) or urlsplit(url).netloc}|{norm_title(p.title)}|{norm_place(p.location)}"
        return cls(url, " ".join(p.title.split()), hashlib.sha256(key.encode()).hexdigest()[:32], now(), source_id,
                   company_id, name, p.location, p.remote, p.posted_at, p.description)

    def text(self) -> str:
        """What its embedding is made of: the parts every source gives, the description cut short."""
        return "\n".join(x for x in (self.title, self.company, self.location, self.description_text[:1500]) if x)

    def score(self, match: Match, min_score: int) -> None:
        """Scored; archived when below the user's bar (it stays findable, it is just not put forward)."""
        if self.state != "discovered":
            raise ValueError(f"a {self.state} job cannot be scored")
        self.state = "scored" if match.score >= min_score else "archived"

    def tailoring(self) -> None:
        """Suggestions are waiting for the user (again, after they answered the role's questions)."""
        if self.state not in ("scored", "tailored", "ready_for_review", "ready_to_fill"):
            raise ValueError(f"a {self.state} job cannot be tailored")
        self.state = "tailored"

    def ready_for_review(self) -> None:
        """The user chose their suggestions and the files are made (again: an approval no longer holds)."""
        if self.state not in ("tailored", "ready_for_review", "ready_to_fill"):
            raise ValueError(f"a {self.state} job is not tailored")
        self.state = "ready_for_review"

    def reject(self) -> None:
        """The user does not want it (the reason goes with the decision); it is never put forward again."""
        if self.state not in ("scored", "tailored", "ready_for_review", "snoozed", "ready_to_fill"):
            raise ValueError(f"a {self.state.replace('_', ' ')} job cannot be rejected")
        self.state, self.snooze_until = "rejected", None

    def snooze(self, until: str) -> None:
        if self.state != "ready_for_review":
            raise ValueError(f"only a job ready for review is snoozed; this one is {self.state.replace('_', ' ')}")
        self.state, self.snooze_until = "snoozed", until

    def wake(self) -> None:
        if self.state != "snoozed":
            raise ValueError(f"a {self.state} job is not snoozed")
        self.state, self.snooze_until = "ready_for_review", None

    def approve(self) -> None:
        """The user approved its files and answers (T4): the form may be filled (A1)."""
        if self.state != "ready_for_review":
            raise ValueError(f"only a job ready for review is approved; this one is {self.state.replace('_', ' ')}")
        self.state = "ready_to_fill"

    def void(self) -> None:
        """Its approval no longer holds (files, confirmations or answers changed)."""
        if self.state != "ready_to_fill":
            raise ValueError(f"a {self.state} job has no approval to void")
        self.state = "ready_for_review"

    def filter_back(self) -> None:
        """Filtered out for its place, and the user's searches now take it (remote turned on, a city added)."""
        if self.state != "filtered_out":
            raise ValueError(f"a {self.state} job was not filtered out")
        self.state, self.filter_reason = "discovered", None

    def filter_out(self, reason: str, duplicate_of: int | None = None) -> None:
        if self.state != "discovered":
            raise ValueError(f"a {self.state} job cannot be filtered out")
        self.state, self.filter_reason, self.duplicate_of = "filtered_out", reason, duplicate_of
