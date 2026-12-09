"""Approvals (T4): the user approves a job ready for review once its files are made and every
flagged change is confirmed; the job is then ready to fill. An approval no longer valid for the
job's files, confirmations and approved answers is voided and its job goes back to ready for
review. Reject and snooze, the user's other two answers to a job, live here too, so the app and
Telegram (T5) share them. ponytail: the check runs whenever approvals are read (the review page, the Inbox, a fill's
start), so no edit path has to remember to void; a notification on voiding if users miss it."""

from __future__ import annotations

import hmac
from datetime import datetime, timedelta, timezone

from src.database.job_repository import JobRepository
from src.database.profile_repository import ProfileRepository
from src.model.approval import Approval, answers_hash
from src.model.job import Job


class ApprovalError(ValueError):
    """The job cannot be approved now; the message says why."""


class Approvals:
    def __init__(self, jobs: JobRepository, profiles: ProfileRepository):
        self.jobs, self.profiles = jobs, profiles

    def approve(self, job_id: int, channel: str = "app") -> Approval:
        self.sweep()
        job = next(iter(self.jobs.get([job_id])), None)
        t = self.jobs.tailorings([job_id]).get(job_id)
        if job is None or job.state != "ready_for_review":
            raise ApprovalError(f"only a job ready for review is approved; this one is "
                                f"{job.state.replace('_', ' ') if job else 'not there'}")
        if left := t.unconfirmed():
            raise ApprovalError(f"{len(left)} change{'s say' if len(left) != 1 else ' says'} something your CV does not: "
                                "confirm or remove each first")
        a = Approval(job.id, t.id, t.content_hash, answers_hash(self.profiles.answers()), channel)
        job.approve()
        return self.jobs.save_approval(job, a)

    def reject(self, job_id: int, reason: str | None = None) -> Job:
        """Not for the user; the reason is kept for learning (T6)."""
        job = self._job(job_id)
        job.reject()
        self.jobs.decide(job, "reject", (reason or "").strip() or None)
        return job

    def snooze(self, job_id: int, days: int) -> Job:
        """Back for review after some days (the scheduler wakes it and says so)."""
        job = self._job(job_id)
        job.snooze((datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds"))
        self.jobs.decide(job, "snooze", f"{days} days")
        return job

    def _job(self, job_id: int) -> Job:
        job = next(iter(self.jobs.get([job_id])), None)
        if job is None:
            raise ApprovalError("that job is not there any more")
        return job

    def current(self, job_id: int) -> Approval | None:
        """The job's approval, if it is still valid."""
        self.sweep()
        return next((a for a in self.jobs.open_approvals() if a.job_id == job_id), None)

    def valid(self, job_id: int, token: str) -> Approval | None:
        """For the fill (A1, contract 2 layer 5): the job's valid approval, only with its own token."""
        a = self.current(job_id)
        return a if a and hmac.compare_digest(a.token.encode(), (token or "").encode()) else None

    def sweep(self) -> None:
        """Void every approval that no longer holds; a job ready to fill goes back to ready for review."""
        open_ = self.jobs.open_approvals()
        if not open_:
            return
        answers = self.profiles.answers()
        jobs = {j.id: j for j in self.jobs.get([a.job_id for a in open_])}
        tailorings = self.jobs.tailorings(list(jobs))
        for a in open_:
            job = jobs[a.job_id]
            # ponytail: only ready to fill keeps an approval; Phase 4's fill states join it with A1
            if job.state == "ready_to_fill" and a.is_valid_for(tailorings.get(job.id), answers):
                continue
            if job.state == "ready_to_fill":
                job.void()
            self.jobs.void_approval(a, job)
