"""D6: a search round (boards, intake, match batches), catch-up, each source's least time between
reads, the budget, notifications and the Inbox's API, with invented boards and a fake CLI."""

import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.agent.tools.sources.fetcher import FetchError
from src.agent.tools.sources.job_source import JobSource, Posting
from src.database.paths import Paths
from src.job_seeker import TOKEN_HEADER, JobSeeker
from src.model.profile import Search
from src.service.autostart import Autostart
from src.service.scheduler import LAST
from tests.test_harness import C_INIT, FAKE

URL = "http://127.0.0.1:8765"


def posting(source, title, url):
    return Posting(source, "", url, url, title, "Example Corp", "Example City", None, "2026-12-01", f"{title}: Python services.")


class Board(JobSource):
    name, label, kind = "exampleboard", "Example Board", "api"
    terms_url, terms_checked_on, attribution = "https://board.example.com/terms", "2026-12-05", "Credit Example Board"

    def fetch(self, query=""):
        return [posting(self.name, "Backend developer", "https://board.example.com/1")]


class QueryBoard(JobSource):
    name, label, kind, takes_query = "examplesearch", "Example Search", "api", True
    terms_url, terms_checked_on = "https://search.example.com/terms", "2026-12-05"
    queries: list = []

    def fetch(self, query=""):
        self.queries.append(query)
        return [posting(self.name, "Python engineer", "https://search.example.com/1")]


class Broken(JobSource):
    name, label, kind = "examplebroken", "Example Broken", "api"
    terms_url, terms_checked_on = "https://broken.example.com/terms", "2026-12-05"

    def fetch(self, query=""):
        raise FetchError("HTTP 500")


class SchedulerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "claude").write_text(FAKE)
        (d / "claude").chmod(0o755)
        self.events = d / "events.jsonl"
        self.env = dict(JOBSEEKER_CLAUDE=str(d / "claude"), JOBSEEKER_CODEX=str(d / "no-codex"), FAKE_EVENTS=str(self.events),
                        FAKE_ARGV=str(d / "argv.json"), JOBSEEKER_OLLAMA="http://127.0.0.1:9")
        os.environ.update(self.env)
        self.seeker = s = JobSeeker(Paths(d / "data"), port=8765, autostart=Autostart(d / "autostart"))
        QueryBoard.queries = []
        fakes = [cls(s.fetcher) for cls in (Board, QueryBoard, Broken)]
        s.sources.clear()  # the scheduler reads the same dict: invented boards only
        s.sources.update({f.name: f for f in fakes})
        s.source_register.sync(fakes)
        self.told = []
        s.scheduler.notify = lambda title, body, **_: self.told.append(title)
        self.client = s.app.test_client()

    def tearDown(self):
        for k in self.env:
            os.environ.pop(k, None)
        self.tmp.cleanup()

    def round(self, background=False):
        sch = self.seeker.scheduler
        self.assertTrue(sch._lock.acquire(blocking=False))
        sch._round(background)
        return sch.status

    def profile(self):
        p = self.seeker.profiles
        p.save_cv("cv.docx", None, [{"id": "b0", "text": "Backend developer, Example Corp: Python services."}])
        p.replace_searches([Search(["Backend developer"], ["Python"], ["Example City"], min_score=60),
                            Search(["backend developer "], [], ["Example City"])])
        self.events.write_text("".join(json.dumps(e) + "\n" for e in (C_INIT, {
            "type": "result", "subtype": "success", "is_error": False, "structured_output": {"matches": [
                {"job": 1, "score": 80, "reasons": ["Python services"], "gaps": [], "flags": []},
                {"job": 2, "score": 40, "reasons": [], "gaps": ["Seniority"], "flags": []}]}})))

    def test_a_round_reads_matches_and_tells(self):
        self.assertEqual(self.round()["note"], "no active job search: add one on the Profile page")
        self.assertEqual(self.told, [])  # nothing to tell before onboarding
        self.profile()
        s = self.round()
        reads = {r["what"]: r for r in s["reads"]}
        self.assertEqual(set(reads), {"Example Board", "Example Search: backend developer", "Example Broken"})
        self.assertEqual(QueryBoard.queries, ["backend developer"])  # one query per distinct title
        self.assertEqual(reads["Example Broken"]["error"], "HTTP 500")  # one broken board, the others read
        self.assertEqual((reads["Example Board"]["new"], reads["Example Board"]["kept"]), (1, 1))
        self.assertEqual(s["matched"] | {"stopped": None}, {"batches": 1, "scored": 1, "archived": 1, "stopped": None,
                                                            "held": False, "failed": False})
        self.assertEqual(self.told, ["1 new job match"])
        self.assertFalse(self.seeker.scheduler.due())  # the next round in search_every_hours
        again = self.round()  # Search now right after: every board keeps its least time between reads
        self.assertTrue(all("skipped" in r for r in again["reads"]), again["reads"])
        self.assertEqual(QueryBoard.queries, ["backend developer"])

        jobs = self.client.get("/api/jobs?state=scored", base_url=URL).json["jobs"]
        self.assertEqual(jobs[0]["source"], {"name": "exampleboard", "label": "Example Board",
                                             "attribution": "Credit Example Board", "terms_url": "https://board.example.com/terms"})
        self.assertEqual(self.client.get("/", base_url=URL).headers["Location"], "/inbox")
        self.assertEqual(self.client.get("/inbox", base_url=URL).status_code, 200)
        state = self.client.get("/api/search", base_url=URL).json
        self.assertEqual((state["running"], state["held"]), (False, None))

    def test_catch_up_and_holds(self):
        sch, settings = self.seeker.scheduler, self.seeker.settings
        self.assertTrue(sch.due())  # never searched: at once
        settings.set(LAST, (datetime.now(timezone.utc) - timedelta(hours=7)).isoformat())
        self.assertTrue(sch.due())  # missed while the computer was off: caught up
        settings.set(LAST, (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat())
        self.assertFalse(sch.due())
        settings.set("paused", True)
        self.assertEqual(sch.state()["held"], "background work is paused")
        settings.set("paused", False)
        settings.set("daily_run_budget", 0)  # boards are read, no match run starts
        self.profile()
        s = self.round(background=True)
        self.assertEqual(sum(r.get("kept", 0) for r in s["reads"]), 2)
        self.assertTrue(s["matched"]["held"])
        self.assertEqual(self.told, ["Matching paused for today"])
        self.assertEqual(self.seeker.jobs.counts().get("discovered"), 2)

    def test_search_now_through_the_api(self):
        post = lambda: self.client.post("/api/search", base_url=URL, headers={TOKEN_HEADER: self.seeker.token})  # noqa: E731
        self.assertEqual(post().status_code, 202)
        for _ in range(100):
            if self.seeker.scheduler.status["finished"]:
                break
            time.sleep(0.05)
        self.assertIsNotNone(self.client.get("/api/search", base_url=URL).json["finished"])
        self.assertEqual(self.client.post("/api/search", base_url=URL).status_code, 403)  # no token


if __name__ == "__main__":
    unittest.main()
