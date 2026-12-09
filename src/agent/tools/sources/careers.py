"""Company careers pages (D2). `CareersFinder` turns what the user typed (a company name, its website
or its careers page) into the feed to watch: a known ATS board when the page links to one, else the
careers page itself. `CareersPageSource` reads a careers page the polite way (robots.txt, the
fetcher's pace): the postings it marks up for search engines (schema.org JobPosting), and its text
and links for the discover role when it marks up none."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from src.agent.tools.sources.fetcher import FetchError, Fetcher
from src.agent.tools.sources.job_source import JobSource, Posting, html_to_text

CHECKED = "2026-12-05"
URL = re.compile(r"https?://[^\s\"'<>\\)]+", re.I)
# ponytail: link words in a few languages (here and OPENINGS); add the user's languages when a site is missed
CAREERS = re.compile(r"career|jobs?\b|join[-_ ]?us|work[-_ ]with[-_ ]us|vacanc|karriere|stellen|emploi|carri[eè]re"
                     r"|empleo|vagas|vacatures|opportunit", re.I)
# the careers page's link to its full list of openings
OPENINGS = re.compile(r"open[-_ ](?:positions|roles|jobs|vacancies)|job[-_ ]?(?:listings|openings|search)"
                      r"|all[-_ ](?:jobs|openings|positions|roles)|(?:see|view|browse|search)(?: all| our| the)? "
                      r"(?:jobs|openings|positions|roles|vacancies)|current (?:openings|vacancies)|vacancies"
                      r"|listings|stellenangebote|offene stellen|offres d.emploi", re.I)
MAX_TEXT, MAX_LINKS = 20_000, 300  # what the discover role is given of one page


class _Page(HTMLParser):
    """Every link on a page with its text, made absolute."""

    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base, self.links, self._href, self._text = base, {}, None, []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href, self._text = dict(attrs).get("href"), []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href:
            url = urljoin(self.base, self._href.strip()).split("#")[0]
            if url.startswith(("http://", "https://")) and url not in self.links:
                self.links[url] = " ".join("".join(self._text).split())[:200]
        if tag == "a":
            self._href = None


def read_page(markup: str, base: str) -> tuple[str, dict[str, str]]:
    """A page's readable text and its links ({absolute URL: link text})."""
    parser = _Page(base)
    parser.feed(markup)
    return html_to_text(markup), parser.links


def _postings_ld(markup: str, page_url: str) -> list[Posting]:
    """schema.org JobPosting items in the page's JSON-LD, wherever they sit (a list, @graph, an ItemList)."""
    found: list[dict] = []

    def walk(node):
        if isinstance(node, list):
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            kind = node.get("@type")
            if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                found.append(node)
            else:
                for x in node.values():
                    walk(x)

    for block in re.findall(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", markup, re.S | re.I):
        try:
            walk(json.loads(block.strip()))
        except ValueError:
            continue  # a page's broken JSON-LD is its own problem
    out = []
    for j in found:
        url = urljoin(page_url, str(j.get("url") or page_url))
        if not url.startswith(("http://", "https://")) or not j.get("title"):
            continue
        org = j.get("hiringOrganization")
        places = j.get("jobLocation") or []
        places = places if isinstance(places, list) else [places]
        where = ", ".join(dict.fromkeys(
            x for p in places if isinstance(p, dict) for a in [p.get("address")] if isinstance(a, dict)
            for x in (a.get("addressLocality"), a.get("addressCountry") if isinstance(a.get("addressCountry"), str) else None) if x))
        ident = j.get("identifier")
        ident = ident.get("value") if isinstance(ident, dict) else ident
        out.append(Posting("careers", page_url, str(ident or url), url, html_to_text(str(j["title"])),
                           org.get("name") if isinstance(org, dict) else org if isinstance(org, str) else None,
                           where or None, True if j.get("jobLocationType") == "TELECOMMUTE" else None,
                           j.get("datePosted"), html_to_text(j.get("description"))))
    return out


class CareersPageSource(JobSource):
    """One company's own careers page (the board is its URL). Each company's site sets its own rules
    in its robots.txt, read before every page."""
    name, label, kind = "careers", "Company careers pages", "careers"
    terms_url, terms_checked_on = "https://www.rfc-editor.org/rfc/rfc9309", CHECKED  # robots.txt, per site
    min_hours = 24  # ponytail: a company's own site, read once a day; the scheduler keeps it (D6)

    def page(self, url: str) -> str:
        return self.fetcher.get(url).decode("utf-8", "replace")

    def fetch(self, board: str = "") -> list[Posting]:
        return _postings_ld(self.page(board), board)

    postings = staticmethod(_postings_ld)


@dataclass
class Finding:
    careers_url: str | None = None
    ats: str | None = None
    board: str | None = None
    candidates: list[dict] = field(default_factory=list)  # boards guessed from the name: the user confirms one
    note: str = ""
    readable: bool = True  # False: the page given could not be read (gone, refused, or robots.txt says no)


class CareersFinder:
    """`sources` are the ATS sources by name; their URL patterns spot a board in a page."""

    def __init__(self, fetcher: Fetcher, sources: dict[str, JobSource]):
        self.fetcher = fetcher
        self.ats = {n: s for n, s in sources.items() if s.kind == "ats"}

    def board_in(self, urls) -> tuple[str, str] | None:
        """The ATS board the URLs point at most often."""
        hits = Counter((n, b) for u in urls for n, s in self.ats.items() if (b := s.board_from_url(unescape(u))))
        return hits.most_common(1)[0][0] if hits else None

    def page_board(self, markup: str, url: str) -> tuple[str, str] | None:
        return next(((n, b) for n, s in self.ats.items() if (b := s.board_in_page(markup, url))), None)

    def find(self, name: str, url: str | None = None) -> Finding:
        if not url:
            found = self.probe(name)
            return Finding(candidates=found, note="" if found else
                           "No board found under that name. Add the company's website or careers page.")
        if hit := self.board_in([url]):
            return Finding(url, *hit)
        try:
            markup = self.fetcher.get(url).decode("utf-8", "replace")
        except FetchError as e:
            return Finding(url, note=f"Could not read the page: {e}", readable=False)
        here = urlparse(url)
        # homepage -> its careers page -> that page's list of openings, scanning each for a board
        steps = ([] if CAREERS.search(here.netloc + here.path) else [CAREERS]) + [OPENINGS]
        page = url
        while True:
            if hit := self.board_in([page, *URL.findall(markup)]) or self.page_board(markup, page):
                return Finding(page, *hit)
            if not steps or not (nxt := self._link(markup, page, steps.pop(0))):
                return Finding(page)
            try:
                markup = self.fetcher.get(nxt).decode("utf-8", "replace")
            except FetchError as e:
                return Finding(page, note=f"Found {nxt} but could not read it: {e}")
            page = nxt

    @staticmethod
    def _link(markup: str, base: str, words: re.Pattern) -> str | None:
        """The page's first link whose text has the words, else whose address has them."""
        links = {u: t for u, t in read_page(markup, base)[1].items() if u.rstrip("/") != base.rstrip("/")}
        return (next((u for u, text in links.items() if words.search(text)), None)
                or next((u for u in links if words.search(urlparse(u).netloc + urlparse(u).path)), None))

    def probe(self, name: str) -> list[dict]:
        """Boards on each ATS named like the company. ponytail: two spellings and the main hosts only
        (no Lever EU); a name another company also uses can match, so the user confirms."""
        words = re.findall(r"[a-z0-9]+", name.lower())
        found = []
        for slug in dict.fromkeys(s for s in ("".join(words), "-".join(words)) if s):
            for n, source in self.ats.items():
                if not source.guessable:
                    continue
                try:
                    postings = source.fetch(slug)
                except FetchError:
                    continue  # no such board
                if postings:  # an empty board cannot be told apart from a stranger's
                    found.append({"ats": n, "board": slug, "jobs": len(postings), "company": postings[0].company,
                                  "titles": [p.title for p in postings[:3]]})
        return found
