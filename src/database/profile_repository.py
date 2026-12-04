"""The profile (one row), the master CV's paths and paragraphs, the target searches and the answers
vault. Lists are stored as JSON text."""

from __future__ import annotations

import json
from dataclasses import asdict

from src.database.database import Database
from src.model.profile import Answer, Profile, Search

PROFILE = ("name", "email", "phone", "summary")
SEARCH = ("titles", "keywords", "locations", "remote", "salary_min", "min_score", "active")
LISTS = ("links", "titles", "keywords", "locations")


def _out(row) -> dict:
    return {k: json.loads(v) if k in LISTS and v else ([] if k in LISTS else v) for k, v in dict(row).items()}


class ProfileRepository:
    def __init__(self, db: Database):
        self.db = db

    def _row(self):
        with self.db.connect() as con:
            con.execute("INSERT OR IGNORE INTO profile (id) VALUES (1)")
            return con.execute("SELECT * FROM profile WHERE id = 1").fetchone()

    def profile(self) -> Profile:
        row = _out(self._row())
        return Profile(**{k: row[k] for k in (*PROFILE, "links")})

    def save_profile(self, p: Profile) -> None:
        self._row()
        with self.db.connect() as con:
            con.execute("UPDATE profile SET name = ?, email = ?, phone = ?, summary = ?, links = ? WHERE id = 1",
                        (p.name, p.email, p.phone, p.summary, json.dumps(p.links)))

    def cv(self) -> dict:
        """{docx, pdf, paragraphs}: the master CV's files and its paragraphs (empty before an upload)."""
        row = self._row()
        return {"docx": row["master_cv_docx"], "pdf": row["master_cv_pdf"],
                "paragraphs": json.loads(row["cv_paragraphs_json"] or "[]")}

    def save_cv(self, docx: str, pdf: str | None, paragraphs: list[dict]) -> None:
        self._row()
        with self.db.connect() as con:
            con.execute("UPDATE profile SET master_cv_docx = ?, master_cv_pdf = ?, cv_paragraphs_json = ? WHERE id = 1",
                        (docx, pdf, json.dumps(paragraphs)))

    def searches(self) -> list[Search]:
        with self.db.connect() as con:
            rows = con.execute("SELECT * FROM search ORDER BY id").fetchall()
        return [Search(**{**r, "remote": bool(r["remote"]), "active": bool(r["active"])}) for r in map(_out, rows)]

    def replace_searches(self, searches: list[Search]) -> None:
        with self.db.connect() as con:
            con.execute("DELETE FROM search")
            for s in searches:
                row = asdict(s)
                con.execute(f"INSERT INTO search ({', '.join(SEARCH)}) VALUES ({', '.join('?' for _ in SEARCH)})",
                            [json.dumps(row[k]) if k in LISTS else row[k] for k in SEARCH])

    def answers(self) -> list[Answer]:
        with self.db.connect() as con:
            return [Answer(**dict(r)) for r in con.execute("SELECT * FROM answer ORDER BY key").fetchall()]

    def replace_answers(self, answers: list[Answer]) -> None:
        with self.db.connect() as con:
            con.execute("DELETE FROM answer")
            con.executemany("INSERT INTO answer (key, question, answer, approved_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                            [(a.key, a.question, a.answer, a.approved_at, a.updated_at) for a in answers])
