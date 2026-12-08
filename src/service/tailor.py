"""Tailoring (T2): for one scored job, the tailor role suggests small changes to the user's CV and to
their own cover letter, and asks the user what it is not sure of. It changes nothing: the user
reads each suggestion and accepts it or not, and only then are the files made, from the accepted
suggestions only (decided with the user 2026-12-05: nothing may take them by surprise).

The role gets the CV and the letter without the paragraphs holding the user's name or contact
details (in the letter, everything above its date line: the user's letterhead), the match's reasons and gaps, the job, and the answers to its earlier questions. The code
drops, with the reason shown, a suggestion for a paragraph that does not exist, for the user's name
or contact lines, a second one for a paragraph, and one that would change more than details
(`shape_problem`: a date or number added or removed, tabs, line breaks, a label, a link, a much
longer paragraph). The letter's date line is the app's own suggestion: today, written as the user
writes dates. Each suggestion carries the honesty check's flags (contract 3): new numbers, titles,
names and terms, and in the CV words of the job the CV never used.

Answering the questions starts a new round with every answer so far. When the user has chosen,
both files are made in the round's folder (data/tailoring/<job>/<run>/), rendered by LibreOffice,
and fit-checked against the master and the letter as they render here. On the review page (T3) the
user may reword an accepted suggestion: their wording is used as written (it is theirs, so the
structure guard does not apply) and honesty-checked again; a flagged change waits until the user
confirms it is true."""

from __future__ import annotations

import hashlib
import logging
import threading
from datetime import date
from pathlib import Path

from src.agent.harness.harness import Harness
from src.agent.tools.office import LibreOffice, pdf_pages
from src.database.job_repository import JobRepository
from src.database.paths import Paths
from src.database.profile_repository import ProfileRepository
from src.model.cv_document import CvDocument, dated_like, shape_problem
from src.model.honesty_check import HonestyCheck
from src.model.job import Job, Tailoring
from src.model.profile import now
from src.model.run import Run

DESCRIPTION = 6000  # characters of the job's description in the prompt
LETTER_WORDS = "Dear Hiring Team Manager Recruiter Recruitment Sir Madam Kind regards Best wishes Yours sincerely faithfully"
log = logging.getLogger("job_seeker.tailor")


class TailorError(ValueError):
    """Nothing to tailor (no CV, a job in another state, no suggestions) or a round is running already."""


class Tailor:
    def __init__(self, harness: Harness, jobs: JobRepository, profiles: ProfileRepository, office: LibreOffice,
                 paths: Paths):
        self.harness, self.jobs, self.profiles, self.office, self.paths = harness, jobs, profiles, office, paths
        self.job: int | None = None  # the job whose round is running
        self.last: dict | None = None  # {"job", "run", "at", "error", "suggestions", "questions"}
        self._lock = threading.Lock()

    @property
    def busy(self) -> bool:
        return self.job is not None

    def state(self) -> dict:
        return {"job": self.job, "last": self.last}

    def waiting(self, limit: int) -> list[Job]:
        """Scored jobs not tailored yet, the best match first."""
        return self.jobs.to_tailor(limit)

    def _docs(self) -> dict[str, CvDocument]:
        master = self.profiles.cv()["docx"]
        if not master or not Path(master).exists():
            raise TailorError("upload your CV first")
        docs = {"cv": CvDocument(master)}
        if self.paths.letter_sample.exists():
            docs["letter"] = CvDocument(self.paths.letter_sample)
        return docs

    def start(self, job_id: int, background: bool = False, answers: list[dict] | None = None) -> int:
        """A round of suggestions and questions for a job; `answers` ([{question, answer}]) to the last
        round's questions start the next one. Returns the run id."""
        with self._lock:
            if self.busy:
                raise TailorError("a CV is being tailored already")
            job = next(iter(self.jobs.get([job_id])), None)
            if job is None:
                raise TailorError(f"no job {job_id}")
            if job.state not in (("tailored", "ready_for_review", "ready_to_fill") if answers else ("scored",)):
                raise TailorError(f"{'answers are for a job with suggestions' if answers else 'only a scored job is tailored'}; "
                                  f"this one is {job.state.replace('_', ' ')}")
            before = self.jobs.tailorings([job.id]).get(job.id)
            known = (before.answers if before else []) + [a for a in answers or [] if a["answer"].strip()]
            docs = self._docs()
            task = self._task(job, docs, known)
            self.job = job.id
            try:
                return self.harness.start("tailor", task, background=background, job_id=job.id,
                                          on_done=lambda run, out: self._done(job, docs, known, run, out))
            except Exception:
                self.job = None
                raise

    def _private(self, docs: dict[str, CvDocument]) -> set[tuple[str, str]]:
        """(doc, id) of the paragraphs the role never sees and never changes: the user's name and
        contact lines, and the letter's sender block. ponytail: the sender block is what stands above
        the letter's date line; a letter dated at its foot shows its address lines to the role."""
        profile = self.profiles.profile()
        out = {(name, p["id"]) for name, doc in docs.items() for p in doc.paragraphs() if profile.personal(p["text"])}
        lines = docs["letter"].paragraphs() if "letter" in docs else []
        top = next((i for i, p in enumerate(lines) if dated_like(p["text"], date.today())), 0)
        return out | {("letter", p["id"]) for p in lines[:top]}

    def _task(self, job: Job, docs: dict[str, CvDocument], answers: list[dict]) -> str:
        private = self._private(docs)
        shown = lambda name: "\n".join(f"[{p['id']}] {p['text']}" for p in docs[name].paragraphs()  # noqa: E731
                                       if (name, p["id"]) not in private)
        letter = shown("letter") if "letter" in docs else "(none: suggest CV changes only)"
        m = self.jobs.matches([job.id]).get(job.id)
        match = (f"score {m.score}\nReasons: {'; '.join(m.reasons) or '(none)'}\nGaps: {'; '.join(m.gaps) or '(none)'}"
                 if m else "(not scored)")
        qa = "\n".join(f"Q: {a['question']}\nA: {a['answer']}" for a in answers) or "(none yet)"
        return (f"Today: {date.today().isoformat()}\n\nCV:\n{shown('cv')}\n\nThe user's cover letter:\n{letter}\n\n"
                f"Match: {match}\n\nJob:\nTitle: {job.title}\nCompany: {job.company or 'not given'}\n"
                f"Location: {job.location or 'not given'}\nDescription:\n{job.description_text[:DESCRIPTION]}\n\n"
                f"Questions asked before, and the user's answers:\n{qa}")

    def _done(self, job: Job, docs: dict[str, CvDocument], answers: list[dict], run: Run, out) -> None:
        try:
            if out is None:
                self._finish(job, run, error=run.error or run.status)
                return
            t = self.suggest(job, docs, out, run.id, answers)
            job.tailoring()
            self.jobs.save_tailoring(job, t)
            self._finish(job, run, tailoring=t)
        except Exception as e:  # noqa: BLE001  a broken answer is reported; the job stays as it was
            log.exception("tailoring job %s failed", job.id)
            self._finish(job, run, error=f"{type(e).__name__}: {e}")
        finally:
            self.job = None

    def _finish(self, job: Job, run: Run, tailoring: Tailoring | None = None, error: str | None = None) -> None:
        self.last = {"job": job.id, "run": run.id, "at": now(), "error": error,
                     "suggestions": len(tailoring.suggestions) if tailoring else 0,
                     "questions": len(tailoring.questions) if tailoring else 0}

    def suggest(self, job: Job, docs: dict[str, CvDocument], out: dict, run_id: int, answers: list[dict]) -> Tailoring:
        """The role's suggestions, each checked, with its honesty flags; nothing is applied."""
        private = self._private(docs)
        texts = {name: {p["id"]: p["text"] for p in doc.paragraphs()} for name, doc in docs.items()}
        honesty = self._honesty(job, texts, answers)
        dates = {pid: d for pid, text in texts.get("letter", {}).items() if (d := dated_like(text, date.today()))}
        suggestions, refused, seen = [], [], set()
        for s in out["suggestions"]:
            doc, pid, text = s["doc"], s["id"], s["text"].strip()
            old = texts.get(doc, {}).get(pid)
            where = f"{'CV' if doc == 'cv' else 'letter'} {pid}"
            problem = ("there is no such paragraph" if old is None else
                       "your name and contact details are never changed" if (doc, pid) in private else
                       "the app sets the date" if doc == "letter" and pid in dates else
                       "a second suggestion for it" if (doc, pid) in seen else
                       shape_problem(old, text, docs[doc].links(pid)))
            if problem:
                refused.append(f"{where}: {problem}")
            elif text != old:
                seen.add((doc, pid))
                flags = [{"term": f["term"], "kind": f["kind"]} for f in honesty[doc].flags(pid, text)]
                suggestions.append({"doc": doc, "id": pid, "before": old, "after": text, "why": s["why"], "flags": flags})
        suggestions += [{"doc": "letter", "id": pid, "before": texts["letter"][pid], "after": d,
                         "why": "today's date, written as in your letter", "flags": []}
                        for pid, d in dates.items() if d != texts["letter"][pid]]
        for n, s in enumerate(suggestions):
            s["n"] = n
        folder = self.paths.tailoring / str(job.id) / str(run_id)
        return Tailoring(job.id, str(folder), suggestions, out["questions"], answers, None, refused, [], out["note"],
                         run_id=run_id)

    @staticmethod
    def _honesty(job: Job, texts: dict[str, dict[str, str]], answers: list[dict]) -> dict[str, HonestyCheck]:
        """The honesty check for each document: what the CV (and the user's answers) say; a letter may
        also name the job, its employer and place, and the usual letter words."""
        cv_words = list(texts["cv"].values()) + [a["answer"] for a in answers]
        return {"cv": HonestyCheck(cv_words, job.description_text),
                "letter": HonestyCheck(cv_words + list(texts.get("letter", {}).values())
                                       + [job.title, job.company or "", job.location or "", LETTER_WORDS])}

    def build(self, job_id: int, accepted: list[int], wording: dict[int, str] | None = None) -> Tailoring:
        """The CV and the letter made with the suggestions the user accepted, and nothing else;
        `wording` ({n: text}) is the user's own text for some of them."""
        job = next(iter(self.jobs.get([job_id])), None)
        t = self.jobs.tailorings([job_id]).get(job_id)
        if job is None or t is None or job.state not in ("tailored", "ready_for_review", "ready_to_fill"):
            raise TailorError("this job has no suggestions waiting")
        chosen = [s for s in t.suggestions if s["n"] in set(accepted)]
        docs, folder = self._docs(), Path(t.folder)
        reworded = {n: text.strip() for n, text in (wording or {}).items()}  # tabs and line breaks as typed
        if any(not any(c.isalnum() for c in text) for text in reworded.values()):
            raise TailorError("a reworded change may not be empty")
        texts = {name: {p["id"]: p["text"] for p in doc.paragraphs()} for name, doc in docs.items()}
        honesty = self._honesty(job, texts, t.answers)
        for s in chosen:
            if s["n"] in reworded and reworded[s["n"]] != s["after"]:
                s.update(after=reworded[s["n"]], edited=True,
                         flags=[{"term": f["term"], "kind": f["kind"]} for f in honesty[s["doc"]].flags(s["id"], reworded[s["n"]])])
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        fit = []
        for name, doc in docs.items():
            for s in chosen:
                if s["doc"] == name:
                    doc.edit(s["id"], s["after"])
            pages = pdf_pages(self.office.convert(doc.save(folder / f"{name}.docx"), "pdf", folder / f"{name}.pdf"))
            fit += [f"{'CV' if name == 'cv' else 'letter'}: {p}" for p in doc.fit(self._rendered(doc.path), pages)]
        t.accepted, t.fit, t.confirmed = sorted(s["n"] for s in chosen), fit, []  # new files: confirm again
        t.content_hash = hashlib.sha256(b"".join((folder / f"{n}.docx").read_bytes() for n in docs)).hexdigest()
        job.ready_for_review()
        self.jobs.save_tailoring(job, t)
        if k := sum(bool(s.get("edited")) for s in chosen):
            self.jobs.decide(job, "edit", f"{k} change{'s' if k != 1 else ''} in the user's own words")
        return t

    def confirm(self, job_id: int, ns: list[int]) -> Tailoring:
        """The flagged changes the user says are true (the rest stay unconfirmed and block approval)."""
        job = next(iter(self.jobs.get([job_id])), None)
        t = self.jobs.tailorings([job_id]).get(job_id)
        if job is None or t is None or job.state not in ("ready_for_review", "ready_to_fill"):
            raise TailorError("only a job ready for review has changes to confirm")
        flagged = {s["n"] for s in t.suggestions if s["flags"] and s["n"] in (t.accepted or [])}
        t.confirmed = sorted(flagged & set(ns))
        return self.jobs.save_tailoring(job, t)

    def _rendered(self, original: Path) -> list[str]:
        """A user's file as it renders here (tracked changes accepted), made once per upload."""
        pdf = original.with_name(f"{original.stem}-rendered.pdf")
        if not pdf.exists() or pdf.stat().st_mtime < original.stat().st_mtime:
            docx = CvDocument(original).save(original.with_name(f"{original.stem}-accepted.docx"))
            self.office.convert(docx, "pdf", pdf)
        return pdf_pages(pdf)
