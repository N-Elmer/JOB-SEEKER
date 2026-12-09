"""The scheduler (D6): every `search_every_hours` a search round reads the job boards and the watched
companies, puts what they give through the intake (D4), then lets the match role (D5) score the kept
jobs a batch at a time, and the tailor role (T2) suggest changes to the CV and letter for the best
new matches (suggestions only: the user accepts each before a file is made). The last round's start
is kept in the database, so a round missed while the computer was off runs as soon as the app is
back (catch-up).

Background rounds wait while work is paused or in quiet hours; their match runs count against the
daily budget and stop when it is used. "Search now" (tray, Inbox) runs at once even then: the user
started it. Every source keeps its least time between reads (`JobSource.min_hours`, from its terms),
whoever starts the round."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable

from src.agent.harness.harness import Harness, Held
from src.agent.tools.sources.job_source import JobSource
from src.database.job_repository import JobRepository
from src.database.profile_repository import ProfileRepository
from src.database.settings_repository import SettingsRepository
from src.database.source_repository import SourceRepository
from src.model.profile import now
from src.service.intake import JobIntake
from src.service.matcher import Matcher, MatchError
from src.service.notify import NotificationCenter, ago
from src.service.tailor import Tailor, TailorError
from src.service.watchlist import Watchlist

EVERY = 60  # seconds between two looks at the clock
QUERIES = 5  # ponytail: search titles a query board is searched for per round; more if users keep many searches
BATCHES = 5  # ponytail: match batches per round (40 jobs), to spare quota; the rest wait for the next round
TAILORS = 2  # ponytail: jobs given suggestions per round (the strongest model's quota), best match first; the rest wait
GRACE = 30  # seconds a batch's result may lag its run's end before the round stops waiting
LAST, READS = "search_last", "source_reads"  # settings keys: the last round's start; each source's last read
log = logging.getLogger("job_seeker.scheduler")


class Scheduler:
    def __init__(self, sources: dict[str, JobSource], register: SourceRepository, watchlist: Watchlist,
                 intake: JobIntake, jobs: JobRepository, matcher: Matcher, tailor: Tailor, harness: Harness,
                 profiles: ProfileRepository,
                 settings: SettingsRepository, notices: NotificationCenter, on_change: Callable[[], None] = lambda: None):
        """`notices` tell the user (desktop, Telegram, email; T5); `on_change` hears a round start and end
        (the tray's label)."""
        self.sources, self.register, self.watchlist, self.intake, self.jobs = sources, register, watchlist, intake, jobs
        self.matcher, self.tailor, self.harness, self.profiles, self.settings = matcher, tailor, harness, profiles, settings
        self.notices, self.notify, self.on_change = notices, notices.notify, on_change
        self.status: dict = {"running": False, "started": None, "finished": None, "background": None,
                             "reads": [], "matched": None, "tailored": None, "note": None, "error": None}
        self._lock = threading.Lock()  # one round at a time
        self._stop = threading.Event()

    def state(self) -> dict:
        return {**self.status, "next": self.next_at(), "held": self.harness.held(budget=False)}

    def next_at(self) -> str:
        last = self.settings.get(LAST)
        if not last:
            return now()
        every = timedelta(hours=self.settings.preference("search_every_hours"))
        return (datetime.fromisoformat(last) + every).isoformat(timespec="seconds")

    def due(self) -> bool:
        return datetime.fromisoformat(self.next_at()) <= datetime.now(timezone.utc)

    def start(self) -> None:
        """The clock, in a thread (from `JobSeeker.run`, so tests build the app without it)."""
        threading.Thread(target=self._loop, daemon=True, name="scheduler").start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while True:
            self.wake()
            self.notices.tick()
            if self.due() and not self.harness.held(budget=False) and self._lock.acquire(blocking=False):
                self._round(background=True)
            if self._stop.wait(EVERY):
                return

    def wake(self) -> None:
        """Snoozed jobs whose time has come are back for review (T3), with a notification."""
        jobs = self.jobs.snoozed_until(now())
        for job in jobs:
            job.wake()
        if jobs:
            self.jobs.save(jobs)
            self.notify(f"{len(jobs)} snoozed job{'s are' if len(jobs) != 1 else ' is'} back for review",
                        "Open the Inbox to review them.", kind="snoozed", jobs=jobs)

    def search_now(self) -> bool:
        """A round the user asked for, in a thread; False when one is running already."""
        if not self._lock.acquire(blocking=False):
            return False
        threading.Thread(target=self._round, args=(False,), daemon=True, name="search").start()
        return True

    def _round(self, background: bool) -> None:
        """One round; the caller holds the lock, released here."""
        self.status = {"running": True, "started": now(), "finished": None, "background": background,
                       "reads": [], "matched": None, "tailored": None, "note": None, "error": None}
        self.on_change()
        try:
            searches = [s for s in self.profiles.searches() if s.active]
            if searches:
                self.status["rechecked"] = self.intake.recheck_places()  # the searches may have changed since
                self._read_boards(searches)
                self._read_companies(background)
                self.status["matched"] = self._match(background)
                self.status["tailored"] = self._tailor(background)
            else:
                self.status["note"] = "no active job search: add one on the Profile page"
        except Exception as e:  # noqa: BLE001  a round that breaks is reported; the next one runs as usual
            log.exception("search round failed")
            self.status["error"] = f"{type(e).__name__}: {e}"
        finally:
            self.settings.set(LAST, self.status["started"])
            self.status.update(running=False, finished=now())
            self._lock.release()
            self.on_change()
        self._tell()

    def _read(self, key: str, what: str, hours: float, work: Callable[[], dict]) -> None:
        """One read, unless this source was read less than `hours` ago; a broken source ends only its own read."""
        reads = self.settings.get(READS, {})
        if ago(reads.get(key)) < timedelta(hours=hours):
            self.status["reads"].append({"what": what, "skipped": f"read less than {hours:g} hours ago"})
            return
        try:
            entry = {"what": what, **work()}
        except Held as e:
            self.status["reads"].append({"what": what, "skipped": str(e)})
            return  # nothing was read: it stays due
        except Exception as e:  # noqa: BLE001  the real web: a feed that changed shape must not end the round
            log.warning("reading %s failed: %s", what, e)
            entry = {"what": what, "error": str(e) or type(e).__name__}
        self.settings.set(READS, self.settings.get(READS, {}) | {key: now()})  # failed reads count too (the terms)
        self.status["reads"].append(entry)

    def _read_boards(self, searches) -> None:
        enabled = {r["name"] for r in self.register.all() if r["enabled"]}
        titles = list(dict.fromkeys(t.strip().casefold() for s in searches for t in s.titles if t.strip()))[:QUERIES]
        for s in self.sources.values():
            if s.kind != "api" or s.name not in enabled:
                continue
            for q in titles if s.takes_query else [""]:
                self._read(f"{s.name}:{q}" if q else s.name, f"{s.label}: {q}" if q else s.label, s.min_hours,
                           lambda s=s, q=q: self.intake.ingest(s.fetch(q)))

    def _read_companies(self, background: bool) -> None:
        enabled = {r["name"] for r in self.register.all() if r["enabled"]}
        for c in self.watchlist.all():
            if c["feed"] in enabled:
                self._read(f"company:{c['id']}", c["name"], self.sources[c["feed"]].min_hours,
                           lambda c=c: self._company(c["id"], background))

    def _company(self, company_id: int, background: bool) -> dict:
        check = self.watchlist.check(company_id, background)
        # ponytail: a careers page the discover role reads ends after the round; its jobs are scored next round
        return check["intake"] if "intake" in check else {"run": check.get("run")}

    def _match(self, background: bool) -> dict:
        total = {"batches": 0, "scored": 0, "archived": 0, "stopped": None, "held": False, "failed": False}
        for _ in range(BATCHES):
            try:
                run = self.matcher.start(background)
            except (Held, MatchError) as e:
                total.update(stopped=str(e), held=isinstance(e, Held))
                break
            last = self._wait(run)
            if last is None:
                total.update(stopped="the app is closing" if self._stop.is_set() else "a batch ended without a result",
                             failed=not self._stop.is_set())
                break
            total.update(batches=total["batches"] + 1, scored=total["scored"] + last["scored"],
                         archived=total["archived"] + last["archived"])
            if last["error"]:
                total.update(stopped=last["error"], failed=True)
                break
        return total

    def _tailor(self, background: bool) -> dict:
        """The best new matches get suggestions for the CV and letter (T2), one at a time; nothing is applied."""
        total = {"done": 0, "stopped": None, "held": False, "failed": False, "jobs": []}
        for job in self.tailor.waiting(TAILORS):
            try:
                self.tailor.start(job.id, background)
            except (Held, TailorError) as e:
                total.update(stopped=str(e), held=isinstance(e, Held))
                break
            while self.tailor.busy and not self._stop.wait(1):
                pass
            last = self.tailor.last
            if self._stop.is_set() or not last or last["error"]:
                total.update(stopped=last["error"] if last else "the app is closing", failed=bool(last and last["error"]))
                break
            total["done"] += 1
            total["jobs"].append(job.id)
            t = self.jobs.tailorings([job.id]).get(job.id)
            if background and t and t.questions:  # the user started the others, on the Review page
                self.notify(f"{len(t.questions)} question{'s' if len(t.questions) != 1 else ''} about {job.title}",
                            "Your answers make better suggestions.", kind="question",
                            jobs=self.jobs.get([job.id]), questions=[q["question"] for q in t.questions])
        return total

    def _wait(self, run: int) -> dict | None:
        """The batch's result: the matcher keeps it before the run's end is announced."""
        grace = GRACE
        while grace and not self._stop.wait(1):
            last = self.matcher.last
            if last and last["run"] == run:
                return last
            if run not in self.harness.active():
                grace -= 1
        return None

    def _tell(self) -> None:
        """Notifications: new matches and CV suggestions (one per round), a failed round, batch or
        tailoring, the budget used up."""
        s, m, t = self.status, self.status["matched"] or {}, self.status["tailored"] or {}
        news = ([f"{m['scored']} new job match{'es' if m['scored'] != 1 else ''}"] if m.get("scored") else []) + \
            ([f"suggestions for {t['done']} CV{'s' if t['done'] != 1 else ''} to review"] if t.get("done") else [])
        if news:
            self.notify("; ".join(news), "Open the Inbox to review them.", kind="matches",
                        jobs=self.jobs.get(t.get("jobs", [])))
        if s["error"] or m.get("failed") or t.get("failed"):
            self.notify("The job search failed", s["error"] or (f"Scoring jobs failed: {m['stopped']}" if m.get("failed")
                                                                else f"Tailoring a CV failed: {t['stopped']}"), kind="failed")
        elif m.get("held") and s["background"]:
            self.notify("Matching paused for today", f"{m['stopped']}. Jobs found wait for the next round, "
                        "or use Search now.", kind="failed")
