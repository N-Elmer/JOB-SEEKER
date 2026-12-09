"""Where jobs come from (contract 4). Each source is one subclass: its terms (URL, the date they were
checked, the attribution they ask for), how a careers page URL names its board, and how to fetch a
board's postings. Only sources whose terms and robots.txt do not forbid automated access and that
need no key are here;
the register (`SourceRepository`) mirrors them into the database, where the user can switch each off.

An ATS source fetches one company's board (the board token comes from the company's careers page);
a job board source fetches its whole public feed (board "")."""

from __future__ import annotations

import html
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from html.parser import HTMLParser

from src.agent.tools.sources.fetcher import Fetcher

BLOCKS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article"}


@dataclass
class Posting:
    """One job as a source gives it, before the app normalises and deduplicates it (D4)."""
    source: str
    board: str
    external_id: str
    url: str  # the original posting, kept with the job (contract 4)
    title: str
    company: str | None = None
    location: str | None = None
    remote: bool | None = None  # None: the source does not say
    posted_at: str | None = None  # ISO 8601 when the source gives it
    description: str = ""  # plain text


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in BLOCKS:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in BLOCKS:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(markup: str | None) -> str:
    """Readable plain text from a posting's HTML (some sources escape it once more: unescaped first)."""
    if not markup:
        return ""
    if "&lt;" in markup and "<" not in markup:
        markup = html.unescape(markup)
    parser = _Text()
    parser.feed(markup)
    lines = (re.sub(r"[ \t\xa0]+", " ", line).strip() for line in "".join(parser.out).splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


class JobSource(ABC):
    name: str  # stable id in the register and on every job
    label: str
    kind: str  # "ats" (one company's board) or "api" (a job board's whole feed)
    terms_url: str
    terms_checked_on: str  # ISO date the terms were last read
    attribution: str | None = None  # what the terms ask the app to show, if anything
    robots: bool = True  # whether its API host's robots.txt applies
    takes_query: bool = False  # a job board searched with a job title instead of read whole
    min_hours: float = 6  # ponytail: the least time between two reads; the scheduler keeps it (D6)
    patterns: tuple[str, ...] = ()  # careers page URLs that name a board: one group, the board
    guessable: bool = True  # an ATS whose board can be guessed from a company's name (D2's probe)

    def __init__(self, fetcher: Fetcher):
        self.fetcher = fetcher

    @classmethod
    def board_from_url(cls, url: str) -> str | None:
        for pattern in cls.patterns:
            m = re.match(pattern, url.strip(), re.I)
            if m:
                return m.group(1)
        return None

    @classmethod
    def board_in_page(cls, markup: str, url: str) -> str | None:
        """The board a careers page is, known by its markup (for vendors no URL names; Phenom)."""
        return None

    def describe(self, posting: Posting) -> Posting:
        """The posting with what its list leaves out (the description, the employer), for sources whose
        list is short; called once per new job, by the intake. Most sources give it all at once."""
        return posting

    @abstractmethod
    def fetch(self, board: str = "") -> list[Posting]:
        """Every open posting on the company's `board` (ATS), or the job board's recent feed (its
        search for the job title in `board`, when it takes a query)."""
