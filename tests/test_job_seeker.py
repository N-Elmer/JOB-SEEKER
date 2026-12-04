"""F1: the database, settings and the local web app's request guard (contract 7). Invented data only,
in a temporary folder."""

import re
import sqlite3
import stat
import tempfile
import unittest
from pathlib import Path

from src.database.paths import ROOT, Paths
from src.job_seeker import TOKEN_HEADER, JobSeeker


class Foundation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = Paths(Path(self.tmp.name) / "data")
        self.seeker = JobSeeker(self.paths, port=8765)
        self.seeker.app.add_url_rule("/test/change", "change", lambda: "changed", methods=["POST"])
        self.client = self.seeker.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_schema_matches_the_er_diagram(self):
        entities = set(re.findall(r"^entity (\w+)", (ROOT / "design/UML/code/E-R.puml").read_text(), re.M))
        self.assertEqual(entities, set(self.seeker.db.tables()))

    def test_data_is_private_and_foreign_keys_hold(self):
        self.assertEqual(stat.S_IMODE(self.paths.data.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.paths.db.stat().st_mode), 0o600)
        with self.assertRaises(sqlite3.IntegrityError), self.seeker.db.connect() as con:
            con.execute("INSERT INTO event (application_id, at, kind, source) VALUES (99, 'now', 'x', 'user')")

    def test_settings_and_a_token_that_survives_restarts(self):
        self.seeker.settings.set("schedule", {"every_minutes": 60})
        again = JobSeeker(self.paths, port=8765)  # a second start on the same data: schema re-applied
        self.assertEqual(again.settings.get("schedule"), {"every_minutes": 60})
        self.assertEqual(again.token, self.seeker.token)
        self.assertGreaterEqual(len(self.seeker.token), 32)

    def test_reads_need_no_token_but_the_right_host(self):
        self.assertEqual(self.client.get("/api/health", base_url="http://127.0.0.1:8765").status_code, 200)
        self.assertEqual(self.client.get("/api/health", base_url="http://localhost:8765").status_code, 200)
        self.assertEqual(self.client.get("/api/health", base_url="http://attacker.example:8765").status_code, 403)
        self.assertEqual(self.client.get("/api/health", base_url="http://127.0.0.1:9999").status_code, 403)

    def test_changes_need_the_install_token(self):
        url = "http://127.0.0.1:8765"
        self.assertEqual(self.client.post("/test/change", base_url=url).status_code, 403)
        self.assertEqual(self.client.post("/test/change", base_url=url, headers={TOKEN_HEADER: "guess"}).status_code, 403)
        ok = self.client.post("/test/change", base_url=url, headers={TOKEN_HEADER: self.seeker.token})
        self.assertEqual((ok.status_code, ok.data), (200, b"changed"))


if __name__ == "__main__":
    unittest.main()
