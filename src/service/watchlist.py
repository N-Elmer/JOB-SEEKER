"""The company watchlist (D2): the user adds a company, the app finds its feed (an ATS board, or its
own careers page) and reads it on request. Suggestions (D3): the suggest role proposes employers
for the user's searches; the app opens each website (robots.txt, its pace) and finds its feed
before the user sees it, drops what it cannot open, and adds only what the user picks. A careers page without marked-up postings goes to the
discover role with its text and links; the code keeps only postings whose address is one of the
page's own links, so a page cannot steer the app anywhere (contract 4: read-only, robots.txt, a
polite pace). Every read's postings go to the job intake (D4); the last read's summary is kept in
memory."""

from __future__ import annotations

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

from src.agent.harness.harness import Harness
from src.agent.tools.sources.careers import MAX_LINKS, MAX_TEXT, CareersFinder, read_page
from src.agent.tools.sources.fetcher import FetchError
from src.agent.tools.sources.job_source import JobSource, Posting
from src.database.company_repository import CompanyRepository
from src.database.profile_repository import ProfileRepository
from src.database.settings_repository import SettingsRepository
from src.database.source_repository import SourceRepository
from src.service.intake import JobIntake
from src.model.company import Company
from src.model.profile import now
from src.model.run import Run

BOARD = re.compile(r"^[\w.:/-]{1,100}$")  # "/": an Oracle board is <host>/<site>
MIN_TEXT = 200  # ponytail: less text than this and the page is built by scripts; tune on real pages
SUGGESTIONS = "suggestions"  # settings: {"run", "error", "note", "items", "dropped", "dismissed"}
# a public name only: no address or local name the model could point the app at
WEBSITE = re.compile(r"^https?://(?:[a-z0-9-]+\.)+[a-z]{2,}(?:[/?#]\S*)?$", re.I)


class WatchlistError(ValueError):
    """The request cannot be done (a name already watched, no feed known, a source switched off)."""


def _web(url) -> str | None:
    return url if isinstance(url, str) and url.startswith(("http://", "https://")) else None


class Watchlist:
    def __init__(self, companies: CompanyRepository, finder: CareersFinder, sources: dict[str, JobSource],
                 register: SourceRepository, harness: Harness, profiles: ProfileRepository,
                 settings: SettingsRepository, intake: JobIntake):
        self.companies, self.finder, self.sources, self.register, self.harness = (
            companies, finder, sources, register, harness)
        self.profiles, self.settings, self.intake = profiles, settings, intake
        self._checking: int | None = None  # the suggest run whose websites are being opened (after the run ends)
        self.checks: dict[int, dict] = {}  # company id: its last read's summary (the jobs are stored)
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

    def check(self, company_id: int, background: bool = False) -> dict:
        """Read the company's feed now. An ATS board or marked-up postings answer at once; otherwise
        the discover role starts and the check carries its run id until it ends. `background`: the
        scheduler's read, held like every background run (the role may then raise `Held`)."""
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
                return self._done(c, self.sources[feed].fetch(c.ats_board), self.sources[feed].label)
            page = self.sources["careers"]
            markup = page.page(c.careers_url)
            if postings := page.postings(markup, c.careers_url):
                return self._done(c, postings, "the page's job data")
            text, links = read_page(markup, c.careers_url)
            if len(text) < MIN_TEXT and len(links) < 5:
                raise WatchlistError("this page builds its content with scripts, which Job Seeker cannot read yet. "
                                     "If the company's jobs are on a job board such as Greenhouse, Lever, Workday or Phenom, add that link")
            numbered = list(links.items())[:MAX_LINKS]
            task = (f"Company: {c.name}\nPage: {c.careers_url}\n\nPage text:\n{text[:MAX_TEXT]}\n\nLinks:\n"
                    + "\n".join(f"[{i}] {u} | {t}" for i, (u, t) in enumerate(numbered, 1)))
            run_id = self.harness.start("discover", task, on_done=lambda run, out: self._discovered(c, numbered, run, out),
                                        background=background)
            self.checks[c.id] = {**self.checks[c.id], "run": run_id}
            return self.checks[c.id]
        except (FetchError, WatchlistError) as e:
            self.checks[c.id] = {"live": False, "error": str(e), "at": now()}
            raise WatchlistError(str(e)) from e
        except Exception:
            self.checks.pop(c.id, None)
            raise

    def _done(self, c: Company, postings: list[Posting], via: str, **extra) -> dict:
        self.checks[c.id] = {
            "live": False, "at": now(), "via": via, "count": len(postings), **extra, "intake": self.intake.ingest(postings, c),
            "postings": [{"title": p.title, "url": _web(p.url), "location": p.location} for p in postings[:100]]}
        return self.checks[c.id]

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
        self._done(c, postings, "the discover role", run=run.id, note=out["note"],
                   dropped=len(out["postings"]) - len(kept),
                   suggest={"ats": board[0], "board": board[1]} if board else {"careers_url": more[0]} if more else None)

    # D3: suggestions

    def suggestions(self) -> dict:
        s = self.settings.get(SUGGESTIONS) or {"run": None, "error": None, "note": "", "items": [], "dropped": 0,
                                               "dismissed": []}
        return {**s, "live": s["run"] is not None and (s["run"] in self.harness.active() or s["run"] == self._checking)}

    def _leave_out(self, state: dict) -> list[str]:
        return [c.name for c in self.companies.all()] + state["dismissed"] + [i["name"] for i in state["items"]]

    def suggest(self) -> int:
        """Start the suggest role on the user's active searches; returns the run id."""
        searches = [s for s in self.profiles.searches() if s.active]
        if not searches:
            raise WatchlistError("save at least one job search on the Profile page first")
        with self._lock:
            state = self.suggestions()
            if state.pop("live"):
                raise WatchlistError("the agent is making suggestions already")
            task = ("The user's job searches:\n" + "\n".join(
                        f"- titles: {', '.join(s.titles)}; keywords: {', '.join(s.keywords) or '(none)'}; "
                        f"locations: {', '.join(s.locations) or '(none)'}; remote: {'yes' if s.remote else 'no'}"
                        for s in searches)
                    + f"\n\nSummary: {self.profiles.profile().summary or '(none)'}"
                    + f"\n\nLeave out: {', '.join(self._leave_out(state)) or '(none)'}")
            state.update(run=self.harness.start("suggest", task, on_done=self._suggested), error=None)
            self.settings.set(SUGGESTIONS, state)
            return state["run"]

    def _suggested(self, run: Run, out) -> None:
        """Keep the proposals whose website opens, each with the feed the finder found there. The
        suggestions stay live until this is done (the run itself has ended by now)."""
        self._checking, new, error = run.id, [], None if out is not None else (run.error or run.status)
        try:
            if out is not None:
                with self._lock:
                    known = {n.casefold() for n in self._leave_out(self.suggestions())}
                proposed = list({c["name"].strip().casefold(): c for c in out["companies"]
                                 if c["name"].strip() and c["name"].strip().casefold() not in known
                                 and WEBSITE.match(c["website"].strip())}.values())
                with ThreadPoolExecutor(5) as pool:  # each on its own host; the fetcher keeps each host's pace
                    found = list(pool.map(lambda c: self.finder.find(c["name"].strip(), c["website"].strip()), proposed))
                new = [{"name": c["name"].strip(), "website": c["website"].strip(), "why": c["why"],
                        "careers_url": f.careers_url, "ats": f.ats, "board": f.board}
                       for c, f in zip(proposed, found) if f.readable]
        except Exception as e:  # noqa: BLE001  a page the parsers choke on must not leave suggestions running
            error = f"the websites could not be checked: {type(e).__name__}"
        finally:
            with self._lock:
                state = self.suggestions()
                state.pop("live")
                if error:
                    state["error"] = error
                else:
                    state.update(items=state["items"] + new, dropped=len(out["companies"]) - len(new), note=out["note"])
                self.settings.set(SUGGESTIONS, state)
                self._checking = None

    def _take(self, name: str) -> tuple[dict, dict]:
        state = self.suggestions()
        state.pop("live")
        item = next((i for i in state["items"] if i["name"] == name), None)
        if not item:
            raise WatchlistError(f"no suggestion {name!r}")
        state["items"].remove(item)
        return state, item

    def add_suggestion(self, name: str) -> Company:
        with self._lock:
            state, i = self._take(name)
            if self.companies.named(name):
                raise WatchlistError(f"{name} is already on the list")
            c = self.companies.save(Company(name, website=i["website"], careers_url=i["careers_url"], ats=i["ats"],
                                            ats_board=i["board"], suggested_by_agent=True))
            self.settings.set(SUGGESTIONS, state)
            return c

    def dismiss_suggestion(self, name: str) -> None:
        """Turned down: never proposed again."""
        with self._lock:
            state, _ = self._take(name)
            state["dismissed"] = (state["dismissed"] + [name])[-500:]  # ponytail: the last 500 names
            self.settings.set(SUGGESTIONS, state)
