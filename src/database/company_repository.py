"""Companies: the watchlist (D2) and, later, the agent's suggestions (D3)."""

from __future__ import annotations

from dataclasses import astuple, fields

from src.database.database import Database
from src.model.company import Company

COLUMNS = tuple(f.name for f in fields(Company) if f.name != "id")


class CompanyRepository:
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def _company(row) -> Company:
        d = dict(row)
        return Company(**{**d, "watch": bool(d["watch"]), "suggested_by_agent": bool(d["suggested_by_agent"])})

    def all(self) -> list[Company]:
        with self.db.connect() as con:
            return [self._company(r) for r in con.execute("SELECT * FROM company ORDER BY name COLLATE NOCASE")]

    def get(self, company_id: int) -> Company | None:
        with self.db.connect() as con:
            row = con.execute("SELECT * FROM company WHERE id = ?", (company_id,)).fetchone()
        return self._company(row) if row else None

    def named(self, name: str) -> Company | None:
        with self.db.connect() as con:
            row = con.execute("SELECT * FROM company WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
        return self._company(row) if row else None

    def save(self, c: Company) -> Company:
        values = astuple(c)[:-1]
        with self.db.connect() as con:
            if c.id is None:
                c.id = con.execute(f"INSERT INTO company ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
                                   values).lastrowid
            else:
                con.execute(f"UPDATE company SET {', '.join(f'{k} = ?' for k in COLUMNS)} WHERE id = ?", (*values, c.id))
        return c

    def remove(self, company_id: int) -> bool:
        """ponytail: a plain delete while no job points at a company; D4 keeps a company with jobs (watch off)."""
        with self.db.connect() as con:
            return con.execute("DELETE FROM company WHERE id = ?", (company_id,)).rowcount == 1
