"""Thunderbird process handling (plan S5b). Run from the project root:

    python -m unittest discover -v -s tests -t .
    JOBSEEKER_LIVE=1 python -m unittest -v tests.test_thunderbird   # also the live test (opens Thunderbird briefly)
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from src.agent.tools.mail.thunderbird import MARIONETTE_PORT, Thunderbird, _Marionette, _port_open

ROOT = Path(__file__).resolve().parent.parent
# the snap can only reach non-hidden folders in the home directory: data/ is git-ignored
LIVE_PROFILE = ROOT / "data" / "tests" / "thunderbird-profile"

HOLD_LOCK = """
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT)
fcntl.lockf(fd, fcntl.LOCK_EX)
print("locked", flush=True)
time.sleep(30)
"""


class RunningCheck(unittest.TestCase):
    """No Thunderbird needed: a child process holds the profile lock the way Thunderbird does."""

    def test_lock_holder_is_seen_and_the_lock_is_never_taken(self):
        with tempfile.TemporaryDirectory() as d:
            profile = Path(d)
            tb = Thunderbird(profile)
            self.assertIsNone(tb.running_pid(), "no .parentlock yet")
            os.symlink("somehost:+99999", profile / "lock")  # the stale symlink a clean exit leaves behind
            (profile / ".parentlock").touch()
            self.assertFalse(tb.is_running(), "a stale lock symlink must not count")
            holder = subprocess.Popen([sys.executable, "-c", HOLD_LOCK, str(profile / ".parentlock")],
                                      stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(holder.stdout.readline().strip(), "locked")
                self.assertEqual(tb.running_pid(), holder.pid)
                self.assertTrue(tb.is_running())
                self.assertEqual(tb.running_pid(), holder.pid, "querying must not take the lock")
                self.assertFalse(tb.started_by_us())
                self.assertFalse(tb.quit_own(), "never quit a Thunderbird the app did not start")
                self.assertIsNone(holder.poll(), "the other process is untouched")
            finally:
                holder.kill()
                holder.wait()
                holder.stdout.close()
            self.assertFalse(tb.is_running())


@unittest.skipUnless(os.environ.get("JOBSEEKER_LIVE") == "1" and shutil.which("thunderbird"),
                     "live Thunderbird test: set JOBSEEKER_LIVE=1")
class LiveCycle(unittest.TestCase):
    """A throwaway profile, never the user's. The user-facing launch also gets --marionette here,
    only so the test can close the window it opens."""

    def setUp(self):
        if _port_open(MARIONETTE_PORT):
            self.skipTest(f"port {MARIONETTE_PORT} busy")
        shutil.rmtree(LIVE_PROFILE, ignore_errors=True)
        LIVE_PROFILE.mkdir(parents=True)
        self.tb = Thunderbird(LIVE_PROFILE, command=("thunderbird", "--marionette"), min_wait=1, quiet=1, max_wait=15)

    def clean_shutdown(self):
        cp = json.loads((LIVE_PROFILE / "sessionCheckpoints.json").read_text())
        return cp.get("profile-before-change") is True

    def test_mail_check_runs_headless_and_quits_cleanly(self):
        events = []
        self.assertFalse(self.tb.is_running())
        with self.tb.mail_check(on_checking=events.append):
            self.assertTrue(self.tb.started_by_us())
        self.assertEqual(events, [True, False])
        self.assertFalse(self.tb.is_running())
        self.assertTrue(self.clean_shutdown())
        self.assertFalse(_port_open(MARIONETTE_PORT), "the control port is closed after the check")

    def test_open_for_user_stops_the_check_first_and_leaves_the_window_alone(self):
        with self.tb.mail_check():
            headless = self.tb.running_pid()
            self.tb.open_for_user()
            deadline = time.time() + 60
            while time.time() < deadline and self.tb.running_pid() in (None, headless):
                time.sleep(0.5)
            window = self.tb.running_pid()
            self.assertNotIn(window, (None, headless), "the user's window replaced the headless check")
            self.assertFalse(self.tb.started_by_us())
        self.assertEqual(self.tb.running_pid(), window, "leaving the check must not close the user's window")
        deadline = time.time() + 60  # the window opens its control port a moment after taking the profile
        while time.time() < deadline and not _port_open(MARIONETTE_PORT):
            time.sleep(0.5)
        _Marionette(MARIONETTE_PORT).quit()  # the test closes the window it opened
        deadline = time.time() + 60
        while time.time() < deadline and self.tb.is_running():
            time.sleep(0.5)
        self.assertFalse(self.tb.is_running())


if __name__ == "__main__":
    unittest.main(verbosity=2)
