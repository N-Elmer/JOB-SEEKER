"""The company watchlist (D2): the user adds a company, the app finds its feed (an ATS board, or its
own careers page) and reads it on request. A careers page without marked-up postings goes to the
discover role with its text and links; the code keeps only postings whose address is one of the
page's own links, so a page cannot steer the app anywhere (contract 4: read-only, robots.txt, a
polite pace). Until D4 stores jobs, a check's result is a preview kept in memory."""

from __future__ import annotations

import re
import threading
from dataclasses import asdict

from src.agent.harness.harness import Harness
from src.agent.tools.sources.careers import MAX_LINKS, MAX_TEXT, CareersFinder, read_page
from src.agent.tools.sources.fetcher import FetchError
from src.agent.tools.sources.job_source import JobSource, Posting
from src.database.company_repository import CompanyRepository
from src.database.source_repository import SourceRepository
from src.model.company import Company
from src.model.profile import now
from src.model.run import Run

BOARD = re.compile(r"^[\w.:-]{1,100}$")
MIN_TEXT = 200  # ponytail: less text than this and the page is built by scripts; tune on real pages


class WatchlistError(ValueError):
    """The request cannot be done (a name already watched, no feed known, a source switched off)."""


def _web(url) -> str | None:
    return url if isinstance(url, str) and url.startswith(("http://", "https://")) else None


class Watchlist:
    def __init__(self, companies: CompanyRepository, finder: CareersFinder, sources: dict[str, JobSource],
                 register: SourceRepository, harness: Harness):
        self.companies, self.finder, self.sources, self.register, self.harness = (
            companies, finder, sources, register, harness)
        self.checks: dict[int, dict] = {}  # ponytail: company id: last check, in memory until D4 stores jobs
        self._lock = threading.Lock()

    def all(self) -> list[dict]:
        return [dict(asdict(c), feed=c.feed, check=self.checks.get(c.id)) for c in self.companies.all() if c.watch]

    def _company(self, company_id: int) -> Company:
        c = self.companies.get(company_id)
        if not c:
            raise WatchlistError(f"no company {company_id}")
        return c

    def add(self, name: str, url: str | None) -> dict:
        """Find the company's feed and watch it. Boards guessed from the name alone come back as
        candidates and are used only once the user picks one."""
        name = " ".join(name.split())
        if not name:
            raise WatchlistError("give the company's name")
        if self.companies.named(name):
            raise WatchlistError(f"{name} is already on the list")
        url = url.strip() if url else None
        if url and not url.startswith(("http://", "https://")):
            url = "https://" + url
        found = self.finder.find(name, url)
        c = self.companies.save(Company(name, website=url, careers_url=found.careers_url, ats=found.ats,
                                        ats_board=found.board))
        return {"company": dict(asdict(c), feed=c.feed), "candidates": found.candidates, "note": found.note}

    def use(self, company_id: int, ats: str | None = None, board: str | None = None, careers_url: str | None = None) -> Company:
        """The feed the user picked: an ATS board (a candidate) or a careers page."""
        c = self._company(company_id)
        if ats is not None:
            if getattr(self.sources.get(ats), "kind", None) != "ats" or not BOARD.match(board or ""):
                raise WatchlistError("pick one of the boards found")
            c.ats, c.ats_board = ats, board
        elif _web(careers_url):
            c.careers_url, c.ats, c.ats_board = careers_url, None, None
        else:
            raise WatchlistError("give a board or a careers page address")
        self.checks.pop(c.id, None)
        return self.companies.save(c)

    def remove(self, company_id: int) -> bool:
        self.checks.pop(company_id, None)
        return self.companies.remove(company_id)

    def check(self, company_id: int) -> dict:
        """Read the company's feed now. An ATS board or marked-up postings answer at once; otherwise
        the discover role starts and the check carries its run id until it ends."""
        c = self._company(company_id)
        feed = c.feed
        if not feed:
            raise WatchlistError(f"no careers page or board is known for {c.name}: add its careers page")
        if not {r["name"]: r["enabled"] for r in self.register.all()}.get(feed):
            raise WatchlistError(f"the source {self.sources[feed].label} is switched off in Settings")
        with self._lock:
            if (self.checks.get(c.id) or {}).get("live"):
                raise WatchlistError(f"{c.name} is being read already")
            self.checks[c.id] = {"live": True}
        try:
            if feed != "careers":
                return self._done(c.id, self.sources[feed].fetch(c.ats_board), self.sources[feed].label)
            page = self.sources["careers"]
            markup = page.page(c.careers_url)
            if postings := page.postings(markup, c.careers_url):
                return self._done(c.id, postings, "the page's job data")
            text, links = read_page(markup, c.careers_url)
            if len(text) < MIN_TEXT and len(links) < 5:
                raise WatchlistError("this page builds its content with scripts, which Job Seeker cannot read yet. "
                                     "If the company's jobs are on Greenhouse, Lever, Ashby or Workable, add that link")
            numbered = list(links.items())[:MAX_LINKS]
            task = (f"Company: {c.name}\nPage: {c.careers_url}\n\nPage text:\n{text[:MAX_TEXT]}\n\nLinks:\n"
                    + "\n".join(f"[{i}] {u} | {t}" for i, (u, t) in enumerate(numbered, 1)))
            run_id = self.harness.start("discover", task, on_done=lambda run, out: self._discovered(c, numbered, run, out))
            self.checks[c.id] = {**self.checks[c.id], "run": run_id}
            return self.checks[c.id]
        except (FetchError, WatchlistError) as e:
            self.checks[c.id] = {"live": False, "error": str(e), "at": now()}
            raise WatchlistError(str(e)) from e
        except Exception:
            self.checks.pop(c.id, None)
            raise

    def _done(self, company_id: int, postings: list[Posting], via: str, **extra) -> dict:
        self.checks[company_id] = {
            "live": False, "at": now(), "via": via, "count": len(postings), **extra,
            "postings": [{"title": p.title, "url": _web(p.url), "location": p.location} for p in postings[:100]]}
        return self.checks[company_id]

    def _discovered(self, c: Company, links: list[tuple[str, str]], run: Run, out) -> None:
        """The discover role's answer: postings and further links only where they are the page's own."""
        if not out:
            self.checks[c.id] = {"live": False, "at": now(), "run": run.id, "error": run.error or "the role gave no answer"}
            return
        known = {u for u, _ in links}
        kept = [p for p in out["postings"] if p["url"] is None or p["url"] in known]
        postings = [Posting("careers", c.careers_url, p["url"] or f"{c.careers_url}#{p['title']}", p["url"] or c.careers_url,
                            p["title"], c.name, p["location"], None, None, p["description"]) for p in kept]
        more = [u for u in out["more"] if u in known and u != c.careers_url]
        board = self.finder.board_in(more)
        self._done(c.id, postings, "the discover role", run=run.id, note=out["note"],
                   dropped=len(out["postings"]) - len(kept),
                   suggest={"ats": board[0], "board": board[1]} if board else {"careers_url": more[0]} if more else None)
