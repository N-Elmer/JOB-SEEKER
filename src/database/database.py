"""The SQLite database: one file under data/, the schema applied at every start."""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")
# columns added to a table after it was first made: (table, column, declaration). CREATE TABLE IF NOT
# EXISTS leaves an older table as it was, so these are added to it at start.
ADDED = (("job", "company", "TEXT"), ("job", "remote", "INTEGER"), ("job", "prefilter_score", "REAL"),
         ("job", "filter_reason", "TEXT"), ("job", "duplicate_of", "INTEGER REFERENCES job(id)"),
         ("source", "label", "TEXT"), ("tailoring", "fit_json", "TEXT"), ("tailoring", "note", "TEXT"),
         ("tailoring", "created_at", "TEXT"), ("job", "snooze_until", "TEXT"),
         ("approval", "content_hash", "TEXT"), ("approval", "token", "TEXT"))


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)

    @contextlib.contextmanager
    def connect(self):
        """One short-lived connection per unit of work: commits on success, rolls back on error, always
        closes. ponytail: a connection per call, cheap for SQLite; pool them if a profile says so."""
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        try:
            with con:
                yield con
        finally:
            con.close()

    def migrate(self) -> Database:
        with self.connect() as con:
            con.execute("PRAGMA journal_mode = WAL")  # readers do not block the writer
            con.executescript(SCHEMA.read_text())
            for table, column, declaration in ADDED:
                if column not in {r[1] for r in con.execute(f"PRAGMA table_info({table})")}:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        Path(self.path).chmod(0o600)
        return self

    def tables(self) -> list[str]:
        with self.connect() as con:
            return [r[0] for r in con.execute("SELECT name FROM pragma_table_list WHERE schema = 'main' AND type IN "
                                              "('table', 'virtual') AND name NOT LIKE 'sqlite_%' ORDER BY name")]
