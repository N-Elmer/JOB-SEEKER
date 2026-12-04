"""Matching (D5): the match role scores the kept jobs a few at a time, the prefilter's best first. It
gets the CV without the paragraphs that hold the user's name or contact details (it does not need
them), the searches, and each job with its age; the code accepts verdicts only for the jobs it sent.
A job scored under the user's bar is archived, the rest are `scored` and wait for tailoring (T2).
One batch runs at a time; the scheduler (D6) starts the next."""

from __future__ import annotations

import re
import threading
from datetime import date

from src.agent.harness.harness import Harness
from src.database.job_repository import JobRepository
from src.database.profile_repository import ProfileRepository
from src.model.job import FLAGS, Job, Match
from src.model.profile import now
from src.model.run import Run

BATCH = 8  # ponytail: jobs per run, to spare quota; fewer if a CLI's answers get thin
DESCRIPTION = 2500  # characters of each job's description in the prompt
MIN_SCORE = 60  # the bar when no search sets one
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


class MatchError(ValueError):
    """Nothing to do (no CV, no jobs waiting) or a batch is running already."""


class Matcher:
    def __init__(self, harness: Harness, jobs: JobRepository, profiles: ProfileRepository):
        self.harness, self.jobs, self.profiles = harness, jobs, profiles
        self.run: int | None = None
        self.last: dict | None = None  # the last batch: {"run", "at", "scored", "archived", "skipped", "error"}
        self._lock = threading.Lock()

    def state(self) -> dict:
        return {"run": self.run, "live": self.run in self.harness.active(), "last": self.last}

    def min_score(self) -> int:
        bars = [s.min_score for s in self.profiles.searches() if s.active and s.min_score is not None]
        return min(bars) if bars else MIN_SCORE

    def cv(self) -> str:
        """The CV's paragraphs, without the ones that hold the user's name, email, phone or links."""
        p = self.profiles.profile()
        phone = re.sub(r"\D", "", p.phone or "")
        private = [x.casefold() for x in (p.name, p.email, *p.links) if x and x.strip()]

        def personal(text: str) -> bool:
            t = text.casefold()
            return bool(EMAIL.search(text)) or any(x in t for x in private) or (len(phone) >= 7 and phone in re.sub(r"\D", "", text))

        return "\n".join(f"[{x['id']}] {x['text']}" for x in self.profiles.cv()["paragraphs"] if not personal(x["text"]))

    def start(self, background: bool = False) -> int:
        """Score the next batch; returns the run id."""
        with self._lock:
            if self.run in self.harness.active():
                raise MatchError("a batch is being scored already")
            cv = self.cv()
            if not cv:
                raise MatchError("upload your CV first")
            batch = self.jobs.to_match(BATCH)
            if not batch:
                raise MatchError("no new jobs to score")
            searches = "\n".join(f"- titles: {', '.join(s.titles)}; keywords: {', '.join(s.keywords) or '(none)'}; "
                                 f"locations: {', '.join(s.locations) or '(none)'}; remote: {'yes' if s.remote else 'no'}"
                                 for s in self.profiles.searches() if s.active) or "(none)"
            task = (f"Today: {date.today().isoformat()}\n\nCV:\n{cv}\n\nSearches:\n{searches}\n\nJobs:\n\n"
                    + "\n\n".join(self._job(j) for j in batch))
            self.run = self.harness.start("match", task, on_done=lambda run, out: self._done(batch, run, out),
                                          background=background)
            return self.run

    @staticmethod
    def _job(j: Job) -> str:
        try:
            age = f"{(date.today() - date.fromisoformat(j.posted_at[:10])).days} days"
        except (TypeError, ValueError):
            age = "unknown"
        remote = {True: "yes", False: "no", None: "not said"}[j.remote]
        return (f"### Job {j.id}\nTitle: {j.title}\nCompany: {j.company or 'not given'}\nLocation: {j.location or 'not given'}\n"
                f"Remote (as the source says): {remote}\nAge: {age}\nDescription:\n{j.description_text[:DESCRIPTION]}")

    def _done(self, batch: list[Job], run: Run, out) -> None:
        if out is None:
            self.last = {"run": run.id, "at": now(), "scored": 0, "archived": 0, "skipped": len(batch),
                         "error": run.error or run.status}
            return  # the jobs stay discovered and come round again
        waiting, bar, done = {j.id: j for j in batch}, self.min_score(), []
        for m in out["matches"]:
            job = waiting.pop(m["job"], None)  # only the jobs sent, each once
            if job is None:
                continue
            match = Match(job.id, m["score"], m["reasons"], m["gaps"],
                          [f for f in m["flags"] if f["kind"] in FLAGS], run.id)
            job.score(match, bar)
            self.jobs.save_match(job, match)
            done.append(job)
        self.last = {"run": run.id, "at": now(), "scored": sum(j.state == "scored" for j in done),
                     "archived": sum(j.state == "archived" for j in done), "skipped": len(waiting), "error": None}
