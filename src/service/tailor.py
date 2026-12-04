"""Tailoring (T2): the tailor role rewrites a few of the CV's paragraphs for one scored job, reorders
bullets and writes a cover letter; the code does the rest. It gets the CV without the paragraphs
holding the user's name or contact details (it needs none of them), the match's reasons and gaps,
and the job.

The answer is applied to a copy of the master (`CvDocument`): an edit of an unknown paragraph, of
the user's name or contact lines, or a reorder that is not one list's items side by side is
skipped, and the user sees why. The letter is made from another copy of the CV, so it has the CV's
letterhead and style; the app adds the date and the user's name. LibreOffice renders both, then:

- the fit check: a CV longer than the master, or text pushed to a later page, or a letter of more
  than one page, sends the answer back once for shorter edits; if it still does not fit, the
  problems go to the review with it;
- the honesty check (contract 3) flags every new number, title, name, term or word from the job
  (in the letter, which speaks of the job, not the plain words of the job), which blocks approval
  until the user accepts or removes it (T3, T4).

Each attempt has its own folder (data/tailoring/<job>/<run>/). One job is tailored at a time."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from datetime import date
from pathlib import Path

from src.agent.harness.harness import Harness
from src.agent.tools.office import LibreOffice, pdf_pages
from src.database.job_repository import JobRepository
from src.database.paths import Paths
from src.database.profile_repository import ProfileRepository
from src.model.cv_document import CvDocument
from src.model.honesty_check import HonestyCheck
from src.model.job import Job, Tailoring
from src.model.profile import now
from src.model.run import Run

DESCRIPTION = 6000  # characters of the job's description in the prompt
TRIES = 2  # the first answer, and one with shorter edits when it does not fit
LETTER_WORDS = "Dear Hiring Team Manager Recruiter Recruitment Kind regards Best wishes Yours sincerely faithfully"
log = logging.getLogger("job_seeker.tailor")


class TailorError(ValueError):
    """Nothing to tailor (no CV, a job that is not scored) or a tailoring is running already."""


class Tailor:
    def __init__(self, harness: Harness, jobs: JobRepository, profiles: ProfileRepository, office: LibreOffice,
                 paths: Paths):
        self.harness, self.jobs, self.profiles, self.office, self.paths = harness, jobs, profiles, office, paths
        self.job: int | None = None  # the job being tailored
        self.last: dict | None = None  # {"job", "run", "at", "error", "flags", "fit"}
        self._lock = threading.Lock()

    @property
    def busy(self) -> bool:
        return self.job is not None

    def state(self) -> dict:
        return {"job": self.job, "last": self.last}

    def waiting(self, limit: int) -> list[Job]:
        """Scored jobs not tailored yet, the best match first."""
        return self.jobs.to_tailor(limit)

    def start(self, job_id: int, background: bool = False) -> int:
        """Tailor the CV and write a letter for a scored job; returns the run id."""
        with self._lock:
            if self.busy:
                raise TailorError("a CV is being tailored already")
            job = next(iter(self.jobs.get([job_id])), None)
            if job is None:
                raise TailorError(f"no job {job_id}")
            if job.state != "scored":
                raise TailorError(f"only a scored job is tailored; this one is {job.state.replace('_', ' ')}")
            master = self.profiles.cv()["docx"]
            if not master or not Path(master).exists():
                raise TailorError("upload your CV first")
            task = self._task(job, CvDocument(master))
            self.job = job.id
            try:
                return self._start(job, task, background, 1, None)
            except Exception:
                self.job = None
                raise

    def _start(self, job: Job, task: str, background: bool, tries: int, previous: Tailoring | None) -> int:
        return self.harness.start("tailor", task, background=background, job_id=job.id,
                                  on_done=lambda run, out: self._done(job, task, background, tries, previous, run, out))

    def _task(self, job: Job, master: CvDocument) -> str:
        profile, items = self.profiles.profile(), master.list_items()
        cv = "\n".join(f"[{p['id']}] {'- ' if p['id'] in items else ''}{p['text']}"
                       for p in master.paragraphs() if not profile.personal(p["text"]))
        m = self.jobs.matches([job.id]).get(job.id)
        match = (f"score {m.score}\nReasons: {'; '.join(m.reasons) or '(none)'}\nGaps: {'; '.join(m.gaps) or '(none)'}"
                 if m else "(not scored)")
        return (f"Today: {date.today().isoformat()}\n\nCV:\n{cv}\n\nMatch: {match}\n\nJob:\nTitle: {job.title}\n"
                f"Company: {job.company or 'not given'}\nLocation: {job.location or 'not given'}\nDescription:\n"
                f"{job.description_text[:DESCRIPTION]}")

    def _done(self, job: Job, task: str, background: bool, tries: int, previous: Tailoring | None, run: Run, out) -> None:
        retrying = False
        try:
            if out is None:
                if previous:  # the shorter answer failed: the first one goes to review, with its fit problems
                    self._keep(job, previous, run)
                else:
                    self._finish(job, run, error=run.error or run.status)
                return
            if job.state == "scored":
                job.tailoring()
            t = self.make(job, out, run.id)
            if t.fit and tries < TRIES:
                again = f"{task}\n\nToo long\nYour earlier answer: {json.dumps(out)}\nWhat no longer fits: {'; '.join(t.fit)}"
                try:
                    self._start(job, again, background, tries + 1, t)
                    retrying = True
                    return
                except Exception as e:  # noqa: BLE001  held or no engine: this answer goes to review as it is
                    log.info("no shorter answer asked for job %s: %s", job.id, e)
            self._keep(job, t, run)
        except Exception as e:  # noqa: BLE001  a broken answer or file is reported; the job stays scored
            log.exception("tailoring job %s failed", job.id)
            self._finish(job, run, error=f"{type(e).__name__}: {e}")
        finally:
            if not retrying:
                self.job = None

    def _keep(self, job: Job, t: Tailoring, run: Run) -> None:
        job.ready_for_review()
        self.jobs.save_tailoring(job, t)
        self._finish(job, run, tailoring=t)

    def _finish(self, job: Job, run: Run, tailoring: Tailoring | None = None, error: str | None = None) -> None:
        self.last = {"job": job.id, "run": run.id, "at": now(), "error": error,
                     "flags": len(tailoring.flags) if tailoring else 0, "fit": tailoring.fit if tailoring else []}

    def make(self, job: Job, out: dict, run_id: int) -> Tailoring:
        """Apply the role's answer to copies of the master, render them, and check them."""
        profile, master = self.profiles.profile(), Path(self.profiles.cv()["docx"])
        folder = self.paths.tailoring / str(job.id) / str(run_id)
        folder.mkdir(parents=True, mode=0o700)
        cv = CvDocument(master)
        before = {p["id"]: p["text"] for p in cv.paragraphs()}
        edits, skipped = [], []
        for e in out["edits"]:
            pid, text = e["id"], e["text"].strip()
            if pid not in before:
                skipped.append(f"{pid}: the CV has no such paragraph")
            elif profile.personal(before[pid]):
                skipped.append(f"{pid}: your name and contact details are never edited")
            elif any(x["id"] == pid for x in edits):
                skipped.append(f"{pid}: edited twice; the first edit is kept")
            elif text != before[pid]:
                try:
                    cv.edit(pid, text)
                    edits.append({"id": pid, "before": before[pid], "after": text, "why": e["why"]})
                except ValueError as x:
                    skipped.append(f"{pid}: {x}")
        order = []
        for ids in out["order"]:
            try:
                cv.reorder(ids)
                order.append(ids)
            except ValueError as x:
                skipped.append(f"order {', '.join(ids)}: {x}")
        cv.save(folder / "cv.docx")
        fit = cv.fit(self._master_pages(master), pdf_pages(self.office.convert(folder / "cv.docx", "pdf", folder / "cv.pdf")))

        letter = [x.strip() for x in out["letter"] if x.strip()]
        today = date.today()
        lines = [f"{today.day} {today:%B %Y}", ""] + [y for x in letter[:-1] for y in (x, "")] + letter[-1:] \
            + ([profile.name] if profile.name else [])
        doc = CvDocument(master)
        doc.make_letter(lines, profile.personal)
        doc.save(folder / "letter.docx")
        pages = pdf_pages(self.office.convert(folder / "letter.docx", "pdf", folder / "letter.pdf"))
        if len(pages) > 1:
            fit.append(f"the letter runs to {len(pages)} pages")

        texts = list(before.values())
        flags = HonestyCheck(texts, job.description_text).check({e["id"]: e["after"] for e in edits})
        # a letter speaks of the job in its words: there, only numbers, titles, names and terms are flagged
        # (a skill the posting names, written with a capital, is a name or term)
        flags += HonestyCheck(texts + [job.title, job.company or "", job.location or "", LETTER_WORDS]).flags(
            "letter", "\n".join(letter))
        digest = hashlib.sha256((folder / "cv.docx").read_bytes() + (folder / "letter.docx").read_bytes()).hexdigest()
        return Tailoring(job.id, str(folder), edits, order, letter, flags, fit, skipped, out["note"], digest, run_id)

    def _master_pages(self, master: Path) -> list[str]:
        """The master's pages as the tailored copy sees them (tracked changes accepted), rendered once per upload."""
        pdf = master.with_name("master-rendered.pdf")
        if not pdf.exists() or pdf.stat().st_mtime < master.stat().st_mtime:
            docx = CvDocument(master).save(master.with_name("master-accepted.docx"))
            self.office.convert(docx, "pdf", pdf)
        return pdf_pages(pdf)
