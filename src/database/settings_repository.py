"""Settings: small values the user or the app sets, stored as JSON by key. Credentials never live here
(contract 6: they go to the system keyring)."""

from __future__ import annotations

import json
import secrets

from src.database.database import Database
from src.model.preferences import PREFERENCES


class SettingsRepository:
    def __init__(self, db: Database):
        self.db = db

    def get(self, key: str, default=None):
        with self.db.connect() as con:
            row = con.execute("SELECT value_json FROM setting WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key: str, value) -> None:
        with self.db.connect() as con:
            con.execute("INSERT INTO setting (key, value_json) VALUES (?, ?) "
                        "ON CONFLICT (key) DO UPDATE SET value_json = excluded.value_json", (key, json.dumps(value)))

    def preference(self, key: str):
        """A Settings preference, or its default when none is saved."""
        return self.get(key, PREFERENCES[key][0])

    def install_token(self) -> str:
        """The per-install secret every state-changing request must carry (contract 7), made once."""
        with self.db.connect() as con:
            con.execute("INSERT OR IGNORE INTO setting (key, value_json) VALUES ('install_token', ?)",
                        (json.dumps(secrets.token_urlsafe(32)),))
        return self.get("install_token")
