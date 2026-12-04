"""Agent runs in the `run` table."""

from __future__ import annotations

from dataclasses import asdict, fields

from src.database.database import Database
from src.model.run import Run

COLUMNS = [f.name for f in fields(Run) if f.name != "id"]


class RunRepository:
    def __init__(self, db: Database):
        self.db = db

    def add(self, run: Run) -> Run:
        row = asdict(run)
        with self.db.connect() as con:
            cur = con.execute(f"INSERT INTO run ({', '.join(COLUMNS)}) VALUES ({', '.join('?' for _ in COLUMNS)})",
                              [row[c] for c in COLUMNS])
        run.id = cur.lastrowid
        return run

    def save(self, run: Run) -> None:
        row = asdict(run)
        with self.db.connect() as con:
            con.execute(f"UPDATE run SET {', '.join(f'{c} = ?' for c in COLUMNS)} WHERE id = ?",
                        [row[c] for c in COLUMNS] + [run.id])

    def get(self, run_id: int) -> Run | None:
        with self.db.connect() as con:
            row = con.execute("SELECT * FROM run WHERE id = ?", (run_id,)).fetchone()
        return Run(**dict(row)) if row else None

    def background_since(self, since_iso: str) -> int:
        with self.db.connect() as con:
            return con.execute("SELECT COUNT(*) FROM run WHERE trigger = 'background' AND started >= ?",
                               (since_iso,)).fetchone()[0]

    def recent(self, limit: int = 50) -> list[Run]:
        with self.db.connect() as con:
            rows = con.execute("SELECT * FROM run ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [Run(**dict(r)) for r in rows]
