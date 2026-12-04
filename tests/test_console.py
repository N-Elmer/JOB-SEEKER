"""F4: the Console page and the run API. The fake CLI from the harness tests plays a scripted run, so
the page, the API, replay, the live stream and cancel are tested without a model. Invented data only."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from src.database.paths import Paths
from src.job_seeker import TOKEN_HEADER, JobSeeker
from tests.test_harness import C_INIT, C_RESULT, FAKE, say

URL = "http://127.0.0.1:8765"


class ConsoleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "claude").write_text(FAKE)
        (d / "claude").chmod(0o755)
        events = d / "events.jsonl"
        events.write_text("".join(json.dumps(e) + "\n" for e in (C_INIT, say("Checking in."), C_RESULT)))
        self.env = dict(JOBSEEKER_CLAUDE=str(d / "claude"), JOBSEEKER_CODEX=str(d / "no-codex"),
                        FAKE_EVENTS=str(events), FAKE_ARGV=str(d / "argv.json"), FAKE_CHILD=str(d / "child.pid"))
        os.environ.update(self.env)
        self.seeker = JobSeeker(Paths(d / "data"), port=8765)
        self.client = self.seeker.app.test_client()

    def tearDown(self):
        for k in (*self.env, "FAKE_SLEEP"):
            os.environ.pop(k, None)
        self.tmp.cleanup()

    def post(self, path, body=None, token=True):
        return self.client.post(path, base_url=URL, json=body or {},
                                headers={TOKEN_HEADER: self.seeker.token} if token else {})

    def get(self, path):
        return self.client.get(path, base_url=URL)

    def wait_done(self, run_id):
        for _ in range(100):
            if run_id not in self.seeker.harness.active():
                return
            time.sleep(0.05)
        self.fail(f"run {run_id} still active")

    def test_the_page_carries_the_token_and_its_files(self):
        self.assertEqual(self.get("/").headers["Location"], "/profile")  # onboarding first
        page = self.get("/console").get_data(as_text=True)
        self.assertIn(f'<meta name="job-seeker-token" content="{self.seeker.token}">', page)
        for f in ("CSS/common.css", "CSS/console.css", "JS/console.js", "JS/common.js"):
            with self.get(f"/static/{f}") as res:
                self.assertEqual(res.status_code, 200, f)

    def test_check_runs_and_replays(self):
        self.assertEqual(self.post("/api/runs/check", {"engine": "claude"}, token=False).status_code, 403)
        bad = self.post("/api/runs/check", {"engine": "other"})
        self.assertEqual((bad.status_code, bad.json), (400, {"error": "unknown engine"}))
        self.assertEqual(self.post("/api/runs/check", {"engine": "codex"}).status_code, 409)  # not installed

        started = self.post("/api/runs/check", {"engine": "claude"})
        self.assertEqual(started.status_code, 202)
        run_id = started.json["run"]
        self.wait_done(run_id)
        runs = self.get("/api/runs").json
        self.assertEqual([(r["id"], r["role"], r["status"], r["live"]) for r in runs], [(run_id, "check", "ok", False)])
        events = self.get(f"/api/runs/{run_id}/events").json
        self.assertEqual([e["kind"] for e in events][0], "start")
        self.assertIn("Checking in.", [e["text"] for e in events if e["kind"] == "message"])
        self.assertEqual(events[-1], {"run": run_id, "kind": "end", "status": "ok", "error": None})
        self.assertEqual(self.get("/api/runs/999/events").status_code, 404)

    def test_the_live_stream_numbers_events_as_the_replay_does(self):
        stream = self.get("/api/runs/stream")  # subscribed now; the body is read below
        run_id = self.post("/api/runs/check", {"engine": "claude"}).json["run"]
        live = []
        for chunk in stream.response:
            text = chunk.decode() if isinstance(chunk, bytes) else chunk
            if text.startswith("data: "):
                live.append(json.loads(text[6:]))
                if live[-1]["kind"] == "end":
                    break
        stream.close()
        replay = self.get(f"/api/runs/{run_id}/events").json
        self.assertEqual(live[0]["kind"], "start")
        self.assertEqual(live[1:], replay[1:])  # the start line differs only in what replay cannot know

    def test_cancel_a_live_run(self):
        os.environ["FAKE_SLEEP"] = "30"
        run_id = self.post("/api/runs/check", {"engine": "claude"}).json["run"]
        for _ in range(100):  # wait until the fake has printed its lines and sleeps
            if any(e["kind"] == "message" for e in self.get(f"/api/runs/{run_id}/events").json):
                break
            time.sleep(0.05)
        self.assertTrue(self.get("/api/runs").json[0]["live"])
        self.assertEqual(self.post(f"/api/runs/{run_id}/cancel").json, {"cancelled": True})
        self.wait_done(run_id)
        self.assertEqual(self.get("/api/runs").json[0]["status"], "cancelled")
        self.assertEqual(self.post(f"/api/runs/{run_id}/cancel").json, {"cancelled": False})


if __name__ == "__main__":
    unittest.main()
