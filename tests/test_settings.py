"""F5: Settings (API and page), autostart, the tray menu and one running copy. Invented data in a
temporary folder; the autostart entry is written there, never to the real ~/.config."""

import configparser
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from gi.repository import Gio, GLib

from src.database.paths import Paths
from src.job_seeker import TOKEN_HEADER, JobSeeker
from src.service.autostart import Autostart
from src.service.tray import Tray, claim_name
from tests.test_harness import FAKE

URL = "http://127.0.0.1:8765"


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "claude").write_text(FAKE)
        (d / "claude").chmod(0o755)
        (d / "events.jsonl").write_text("")
        self.env = dict(JOBSEEKER_CLAUDE=str(d / "claude"), JOBSEEKER_CODEX=str(d / "no-codex"),
                        FAKE_EVENTS=str(d / "events.jsonl"), FAKE_ARGV=str(d / "argv.json"))
        os.environ.update(self.env)
        self.autostart = Autostart(d / "autostart", ["/opt/odd dir/py$thon", "/opt/a \"quoted\" 100% \\app.py", "--minimized"])
        self.seeker = JobSeeker(Paths(d / "data"), port=8765, autostart=self.autostart)
        self.client = self.seeker.app.test_client()
        self.changes = 0  # tray refreshes
        self.seeker._tray = SimpleNamespace(refresh=lambda: setattr(self, "changes", self.changes + 1))

    def tearDown(self):
        for k in self.env:
            os.environ.pop(k, None)
        self.tmp.cleanup()

    def post(self, path, body):
        return self.client.post(path, base_url=URL, json=body, headers={TOKEN_HEADER: self.seeker.token})

    def get(self, path):
        return self.client.get(path, base_url=URL)

    def test_defaults_then_a_valid_change(self):
        s = self.get("/api/settings").json
        self.assertEqual(s["preferences"], {"search_every_hours": 6, "quiet_hours": None, "paused": False,
                                            "daily_run_budget": 40, "console_view": "readable", "private_terms": [],
                                            "decision_model": "laya", "judge_model": "gemma4:e4b",
                                            "embedding_model": "embeddinggemma", "local_ai_device": "auto"})
        self.assertEqual((s["autostart"], s["budget_left"], s["held"]), (False, 40, None))
        self.assertEqual([e["name"] for e in s["engines"]], ["claude", "codex"])
        ok = self.post("/api/settings", {"paused": True, "quiet_hours": {"from": "22:00", "to": "07:00"},
                                         "console_view": "raw"})
        self.assertEqual(ok.status_code, 200)
        p = self.get("/api/settings").json
        self.assertEqual((p["preferences"]["paused"], p["preferences"]["quiet_hours"]["to"], p["held"]),
                         (True, "07:00", "background work is paused"))
        self.assertEqual(self.changes, 1)
        self.assertIn("checked", self.get("/console").get_data(as_text=True).split('id="raw"')[1][:20])

    def test_bad_values_are_refused_and_nothing_is_saved(self):
        for body in ({"daily_run_budget": -1}, {"quiet_hours": {"from": "25:00", "to": "07:00"}},
                     {"paused": "yes"}, {"install_token": "x"}, {"paused": True, "console_view": "fancy"},
                     [], None):
            res = self.post("/api/settings", body)
            self.assertEqual(res.status_code, 400, body)
            self.assertIn("error", res.json)
        self.assertFalse(self.seeker.settings.preference("paused"))
        self.assertEqual(self.changes, 0)
        self.assertEqual(self.client.post("/api/settings", base_url=URL, json={"paused": True}).status_code, 403)

    def test_engine_choice(self):
        self.assertEqual(self.post("/api/settings/engine", {"engine": "other"}).status_code, 400)
        self.assertEqual(self.post("/api/settings/engine", {"engine": ["claude"]}).status_code, 400)
        self.assertEqual(self.post("/api/settings/engine", {"engine": "claude", "model": "opus"}).status_code, 200)
        self.assertEqual(self.get("/api/settings").json["engine"], {"engine": "claude", "model": "opus", "effort": None})

    def test_autostart_entry_quotes_every_path(self):
        self.assertEqual(self.post("/api/settings", {"autostart": True}).status_code, 200)
        self.assertTrue(self.autostart.file.exists())
        entry = self.autostart.file.read_text()
        exec_line = configparser.ConfigParser(interpolation=None)
        exec_line.read_string(entry)
        self.assertEqual(exec_line["Desktop Entry"]["Exec"],
                         r'"/opt/odd dir/py\\$thon" "/opt/a \\"quoted\\" 100%% \\\\app.py" "--minimized"')
        if shutil.which("desktop-file-validate"):
            check = subprocess.run(["desktop-file-validate", str(self.autostart.file)], capture_output=True, text=True)
            self.assertEqual(check.stdout + check.stderr, "")
        self.post("/api/settings", {"autostart": False})
        self.assertFalse(self.autostart.file.exists())

    def test_settings_page(self):
        page = self.get("/settings").get_data(as_text=True)
        self.assertIn(f'content="{self.seeker.token}"', page)
        self.assertIn('href="/settings" aria-current="page"', page)
        with self.get("/static/JS/settings.js") as js, self.get("/static/icons/job-seeker.svg") as icon:
            self.assertEqual((js.status_code, icon.status_code), (200, 200))

    def test_tray_menu_follows_pause(self):
        self.seeker._tray = Tray(None, self.seeker._menu, Path("job-seeker.svg"))
        refreshed = []
        self.seeker._tray.refresh = lambda: refreshed.append(1)
        labels = [label for _, label, _ in self.seeker._tray.entries()]
        self.assertEqual(labels[:3], ["Open Job Seeker", "Search for jobs now", "Pause background work"])
        self.assertEqual(labels[-1], "Quit")
        self.seeker._tray.click(3)
        self.assertTrue(self.seeker.settings.preference("paused"))
        self.assertEqual(self.seeker._tray.entries()[2][1], "Resume background work")
        self.seeker.scheduler.status["running"] = True  # a round is running: no second one from the tray
        self.assertEqual(self.seeker._tray.entries()[1][1:], ("Searching for jobs…", None))
        self.assertEqual(refreshed, [1])


class OneCopy(unittest.TestCase):
    def test_a_second_copy_cannot_claim_the_name(self):
        try:
            address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            self.skipTest("no session bus")
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        first, second = (Gio.DBusConnection.new_for_address_sync(address, flags, None, None) for _ in range(2))
        name = f"local.JobSeekerTest.p{os.getpid()}"
        try:
            self.assertTrue(claim_name(first, name))
            self.assertTrue(claim_name(first, name))  # already ours
            self.assertFalse(claim_name(second, name))
        finally:
            first.close_sync(None)
            second.close_sync(None)


if __name__ == "__main__":
    unittest.main()
