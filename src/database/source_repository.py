"""The source register (contract 4): each source in the code, with its terms URL, the date its terms
were checked and its attribution, mirrored into the `source` table at every start; the user's
on or off survives."""

from __future__ import annotations

from src.database.database import Database


class SourceRepository:
    def __init__(self, db: Database):
        self.db = db

    def sync(self, sources) -> None:
        """Insert new sources and refresh the terms of known ones; `enabled` is the user's and stays."""
        with self.db.connect() as con:
            con.executemany(
                "INSERT INTO source (name, label, kind, terms_url, terms_checked_on, attribution) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (name) DO UPDATE SET label = excluded.label, kind = excluded.kind, terms_url = excluded.terms_url, "
                "terms_checked_on = excluded.terms_checked_on, attribution = excluded.attribution",
                [(s.name, s.label, s.kind, s.terms_url, s.terms_checked_on, s.attribution) for s in sources])

    def all(self) -> list[dict]:
        with self.db.connect() as con:
            return [dict(r, enabled=bool(r["enabled"])) for r in con.execute("SELECT * FROM source ORDER BY name")]

    def set_enabled(self, name: str, on: bool) -> bool:
        with self.db.connect() as con:
            return con.execute("UPDATE source SET enabled = ? WHERE name = ?", (int(on), name)).rowcount == 1

    def id_of(self, name: str) -> int | None:
        with self.db.connect() as con:
            row = con.execute("SELECT id FROM source WHERE name = ?", (name,)).fetchone()
        return row[0] if row else None
