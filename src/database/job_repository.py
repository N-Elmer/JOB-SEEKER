"""Jobs (D4): stored once each, found again by fingerprint or by the posting's own address."""

from __future__ import annotations

import json
from dataclasses import astuple, fields
from pathlib import Path

from src.database.database import Database
from src.model.approval import Approval
from src.model.job import Job, Match, Tailoring
from src.model.profile import now

COLUMNS = tuple(f.name for f in fields(Job) if f.name != "id")


class JobRepository:
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def _job(row) -> Job:
        d = dict(row)
        return Job(**{k: d[k] for k in (*COLUMNS, "id")} | {"remote": None if d["remote"] is None else bool(d["remote"]),
                                                          "description_text": d["description_text"] or ""})

    def known(self, job: Job, own_url: bool) -> bool:
        """Stored already: the same fingerprint, or the same address when the posting has one of its own
        (postings read off one careers page without links all carry that page's address)."""
        with self.db.connect() as con:
            return con.execute("SELECT 1 FROM job WHERE fingerprint = ? OR (? AND url = ?)",
                               (job.fingerprint, own_url, job.url)).fetchone() is not None

    def add(self, job: Job) -> Job:
        with self.db.connect() as con:
            job.id = con.execute(f"INSERT INTO job ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
                                 astuple(job)[:-1]).lastrowid
        return job

    def save(self, jobs: list[Job]) -> None:
        """What the prefilter decided, and a snoozed job's state."""
        with self.db.connect() as con:
            con.executemany("UPDATE job SET state = ?, prefilter_score = ?, filter_reason = ?, duplicate_of = ?, "
                            "snooze_until = ? WHERE id = ?", [(j.state, j.prefilter_score, j.filter_reason, j.duplicate_of,
                                                               j.snooze_until, j.id) for j in jobs])

    def decide(self, job: Job, verdict: str, reason: str | None = None) -> None:
        """The user's decision (reject, snooze, edit) and the job's new state, together; T6 learns from them."""
        with self.db.connect() as con:
            con.execute("INSERT INTO decision (job_id, verdict, reason, at) VALUES (?, ?, ?, ?)",
                        (job.id, verdict, reason, now()))
            con.execute("UPDATE job SET state = ?, snooze_until = ? WHERE id = ?", (job.state, job.snooze_until, job.id))

    def decisions(self, job_id: int) -> list[dict]:
        with self.db.connect() as con:
            return [dict(r) for r in con.execute("SELECT verdict, reason, at FROM decision WHERE job_id = ? ORDER BY id",
                                                 (job_id,))]

    def snoozed_until(self, stamp: str) -> list[Job]:
        """Snoozed jobs whose time has come."""
        with self.db.connect() as con:
            return [self._job(r) for r in con.execute(
                "SELECT * FROM job WHERE state = 'snoozed' AND snooze_until <= ?", (stamp,))]

    def save_match(self, job: Job, match: Match) -> None:
        """The verdict and the job's new state, together."""
        with self.db.connect() as con:
            con.execute("INSERT OR REPLACE INTO match (job_id, score, reasons_json, gaps_json, flags_json, run_id) "
                        "VALUES (?, ?, ?, ?, ?, ?)", (match.job_id, match.score, json.dumps(match.reasons),
                                                      json.dumps(match.gaps), json.dumps(match.flags), match.run_id))
            con.execute("UPDATE job SET state = ? WHERE id = ?", (job.state, job.id))

    def matches(self, ids: list[int]) -> dict[int, Match]:
        with self.db.connect() as con:
            rows = con.execute(f"SELECT * FROM match WHERE job_id IN ({', '.join('?' * len(ids))})", ids).fetchall() if ids else []
        return {r["job_id"]: Match(r["job_id"], r["score"], json.loads(r["reasons_json"] or "[]"), json.loads(r["gaps_json"] or "[]"),
                                   json.loads(r["flags_json"] or "[]"), r["run_id"]) for r in rows}

    def to_match(self, limit: int) -> list[Job]:
        """Kept jobs not scored yet, the prefilter's best first (jobs without a score, Ollama off, last)."""
        with self.db.connect() as con:
            return [self._job(r) for r in con.execute(
                "SELECT * FROM job WHERE state = 'discovered' ORDER BY prefilter_score IS NULL, prefilter_score DESC, "
                "first_seen DESC LIMIT ?", (limit,))]

    def get(self, ids: list[int]) -> list[Job]:
        with self.db.connect() as con:
            return [self._job(r) for r in con.execute(
                f"SELECT * FROM job WHERE id IN ({', '.join('?' * len(ids))})", ids)] if ids else []

    def filtered_for(self, reason: str) -> list[Job]:
        with self.db.connect() as con:
            return [self._job(r) for r in con.execute(
                "SELECT * FROM job WHERE state = 'filtered_out' AND filter_reason = ?", (reason,))]

    def recent(self, state: str | None = None, limit: int = 200) -> list[Job]:
        """Newest first; the prefilter's best first among jobs found together."""
        with self.db.connect() as con:
            return [self._job(r) for r in con.execute(
                "SELECT * FROM job WHERE ? IS NULL OR state = ? ORDER BY first_seen DESC, prefilter_score DESC LIMIT ?",
                (state, state, limit))]

    def to_tailor(self, limit: int) -> list[Job]:
        """Scored jobs waiting for the tailor role, the best match first."""
        with self.db.connect() as con:
            return [self._job(r) for r in con.execute(
                "SELECT job.* FROM job JOIN match ON match.job_id = job.id WHERE job.state = 'scored' "
                "ORDER BY match.score DESC, job.first_seen DESC LIMIT ?", (limit,))]

    def save_tailoring(self, job: Job, t: Tailoring) -> Tailoring:
        """The tailoring (new, or with the user's choice and its files) and the job's new state, together."""
        f = Path(t.folder)
        row = (t.job_id, str(f / "cv.docx"), str(f / "cv.pdf"), str(f / "letter.docx"), str(f / "letter.pdf"),
               json.dumps({"suggestions": t.suggestions, "questions": t.questions, "answers": t.answers,
                           "accepted": t.accepted, "refused": t.refused, "confirmed": t.confirmed}),
               json.dumps([dict(f, id=s["id"], doc=s["doc"]) for s in t.suggestions for f in s["flags"]]),
               json.dumps(t.fit), t.note, t.content_hash, t.run_id, t.created_at)
        with self.db.connect() as con:
            if t.id is None:
                t.id = con.execute(
                    "INSERT INTO tailoring (job_id, cv_docx, cv_pdf, letter_docx, letter_pdf, diff_json, honesty_flags_json, "
                    "fit_json, note, content_hash, run_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", row).lastrowid
            else:
                con.execute("UPDATE tailoring SET job_id = ?, cv_docx = ?, cv_pdf = ?, letter_docx = ?, letter_pdf = ?, "
                            "diff_json = ?, honesty_flags_json = ?, fit_json = ?, note = ?, content_hash = ?, run_id = ?, "
                            "created_at = ? WHERE id = ?", (*row, t.id))
            con.execute("UPDATE job SET state = ? WHERE id = ?", (job.state, job.id))
        return t

    def tailorings(self, ids: list[int]) -> dict[int, Tailoring]:
        """Each job's latest tailoring."""
        with self.db.connect() as con:
            rows = con.execute(f"SELECT * FROM tailoring WHERE job_id IN ({', '.join('?' * len(ids))}) ORDER BY id",
                               ids).fetchall() if ids else []
        out = {}
        for r in rows:
            d = json.loads(r["diff_json"] or "{}")
            out[r["job_id"]] = Tailoring(r["job_id"], str(Path(r["cv_docx"]).parent), d.get("suggestions", []),
                                         d.get("questions", []), d.get("answers", []), d.get("accepted"),
                                         d.get("refused", []), json.loads(r["fit_json"] or "[]"), r["note"] or "",
                                         r["content_hash"], r["run_id"], r["created_at"], d.get("confirmed", []), r["id"])
        return out

    def save_approval(self, job: Job, a: Approval) -> Approval:
        """The approval and the job's new state (ready to fill), together."""
        with self.db.connect() as con:
            a.id = con.execute("INSERT INTO approval (job_id, tailoring_id, answers_hash, channel, approved_at, content_hash, "
                               "token) VALUES (?, ?, ?, ?, ?, ?, ?)", (a.job_id, a.tailoring_id, a.answers_hash, a.channel,
                                                                       a.approved_at, a.content_hash, a.token)).lastrowid
            con.execute("UPDATE job SET state = ? WHERE id = ?", (job.state, job.id))
        return a

    def open_approvals(self) -> list[Approval]:
        """Approvals not voided, the newest first."""
        with self.db.connect() as con:
            return [Approval(r["job_id"], r["tailoring_id"], r["content_hash"] or "", r["answers_hash"], r["channel"],
                             r["token"] or "", r["approved_at"], r["voided_at"], r["id"])
                    for r in con.execute("SELECT * FROM approval WHERE voided_at IS NULL ORDER BY id DESC")]

    def void_approval(self, a: Approval, job: Job) -> None:
        """The approval voided and its job's state (back to ready for review), together."""
        a.voided_at = now()
        with self.db.connect() as con:
            con.execute("UPDATE approval SET voided_at = ? WHERE id = ?", (a.voided_at, a.id))
            con.execute("UPDATE job SET state = ? WHERE id = ?", (job.state, job.id))

    def counts(self) -> dict[str, int]:
        with self.db.connect() as con:
            return dict(con.execute("SELECT state, count(*) FROM job GROUP BY state").fetchall())
