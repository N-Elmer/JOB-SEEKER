"""Jobs (D4): stored once each, found again by fingerprint or by the posting's own address."""

from __future__ import annotations

from dataclasses import astuple, fields

from src.database.database import Database
from src.model.job import Job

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
        """What the prefilter decided."""
        with self.db.connect() as con:
            con.executemany("UPDATE job SET state = ?, prefilter_score = ?, filter_reason = ?, duplicate_of = ? WHERE id = ?",
                            [(j.state, j.prefilter_score, j.filter_reason, j.duplicate_of, j.id) for j in jobs])

    def get(self, ids: list[int]) -> list[Job]:
        with self.db.connect() as con:
            return [self._job(r) for r in con.execute(
                f"SELECT * FROM job WHERE id IN ({', '.join('?' * len(ids))})", ids)] if ids else []

    def recent(self, state: str | None = None, limit: int = 200) -> list[Job]:
        """Newest first; the prefilter's best first among jobs found together."""
        with self.db.connect() as con:
            return [self._job(r) for r in con.execute(
                "SELECT * FROM job WHERE ? IS NULL OR state = ? ORDER BY first_seen DESC, prefilter_score DESC LIMIT ?",
                (state, state, limit))]

    def counts(self) -> dict[str, int]:
        with self.db.connect() as con:
            return dict(con.execute("SELECT state, count(*) FROM job GROUP BY state").fetchall())
