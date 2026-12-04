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
    """The tailor role's work for one job (T2) and what the code found in it. The files (cv.docx,
    cv.pdf, letter.docx, letter.pdf) are in `folder`; `content_hash` covers both Word files, so an
    approval (T4) is void once either changes."""
    job_id: int
    folder: str
    edits: list[dict] = field(default_factory=list)  # [{"id", "before", "after", "why"}]
    order: list[list[str]] = field(default_factory=list)  # bullets put in a new order
    letter: list[str] = field(default_factory=list)  # the letter's paragraphs as written
    flags: list[dict] = field(default_factory=list)  # honesty: [{"id", "term", "kind"}]; block approval
    fit: list[str] = field(default_factory=list)  # what no longer fits its page
    skipped: list[str] = field(default_factory=list)  # edits the code refused, and why
    note: str = ""
    content_hash: str = ""
    run_id: int | None = None
    created_at: str = field(default_factory=lambda: now())
    id: int | None = None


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
        """The tailor role has answered; the code's checks (fit, honesty) are still to come."""
        if self.state != "scored":
            raise ValueError(f"a {self.state} job cannot be tailored")
        self.state = "tailored"

    def ready_for_review(self) -> None:
        if self.state != "tailored":
            raise ValueError(f"a {self.state} job is not tailored")
        self.state = "ready_for_review"

    def filter_out(self, reason: str, duplicate_of: int | None = None) -> None:
        if self.state != "discovered":
            raise ValueError(f"a {self.state} job cannot be filtered out")
        self.state, self.filter_reason, self.duplicate_of = "filtered_out", reason, duplicate_of
