"""D1: the polite fetcher, HTML to text, the source register and each source adapter, against a fake
server on a local port with invented postings; the live test reads real public boards named in
JOBSEEKER_LIVE_BOARDS (for example "greenhouse:<board>,lever:<board>,jobicy,himalayas:<job title>"), so no
company is named here and nothing is read that the run did not ask for."""

import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from src.agent.tools.sources.ats import ATS, AshbySource, GreenhouseSource, LeverSource, WorkableSource
from src.agent.tools.sources.boards import (BOARDS, ArbeitnowSource, HimalayasSource, JobicySource, JobTechSource,
                                            RemoteOkSource, RemotiveSource)
from src.agent.tools.sources.fetcher import Fetcher, FetchError
from src.agent.tools.sources.job_source import html_to_text
from src.database.database import Database
from src.database.paths import Paths
from src.database.source_repository import SourceRepository


class Fake(BaseHTTPRequestHandler):
    routes: dict = {}  # path: (status, body)
    hits: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        Fake.hits.append((time.monotonic(), self.path, self.headers.get("User-Agent")))
        status, body = Fake.routes.get(self.path, (404, "not found"))
        data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class FakeServer(unittest.TestCase):
    def setUp(self):
        Fake.routes, Fake.hits = {}, []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()


class FetcherTest(FakeServer):
    def test_pace_per_host_and_user_agent(self):
        Fake.routes = {"/a": (200, {"n": 1}), "/b": (200, {"n": 2})}
        f = Fetcher(interval=0.3)
        self.assertEqual([f.json(self.base + "/a", robots=False), f.json(self.base + "/b", robots=False)], [{"n": 1}, {"n": 2}])
        (t1, _, ua), (t2, _, _) = Fake.hits
        self.assertGreaterEqual(t2 - t1, 0.29)
        self.assertTrue(ua.startswith("JobSeeker/"))

    def test_robots_txt(self):
        Fake.routes = {"/robots.txt": (200, "User-agent: *\nDisallow: /private\n"), "/jobs": (200, {}), "/private/x": (200, {})}
        f = Fetcher(interval=0)
        self.assertEqual(f.json(self.base + "/jobs"), {})
        with self.assertRaisesRegex(FetchError, "robots.txt"):
            f.json(self.base + "/private/x")
        Fake.routes["/robots.txt"] = (403, "no")
        with self.assertRaisesRegex(FetchError, "robots.txt"):
            Fetcher(interval=0).json(self.base + "/jobs")  # 401 or 403 on robots.txt: nothing allowed
        Fake.routes["/robots.txt"] = (404, "none")
        self.assertEqual(Fetcher(interval=0).json(self.base + "/jobs"), {})

    def test_errors(self):
        Fake.routes = {"/html": (200, "<html>"), "/gone": (410, "")}
        f = Fetcher(interval=0)
        with self.assertRaisesRegex(FetchError, "not JSON"):
            f.json(self.base + "/html", robots=False)
        with self.assertRaises(FetchError) as e:
            f.json(self.base + "/gone", robots=False)
        self.assertEqual(e.exception.code, 410)
        with self.assertRaises(FetchError):
            f.json("http://127.0.0.1:9/x", robots=False)


class HtmlToText(unittest.TestCase):
    def test_readable_text(self):
        markup = ("<h2>About</h2><p>We build&nbsp;<b>invented</b> tools.</p><ul><li>Python</li><li>SQL</li></ul>"
                  "<script>track()</script><p>Apply   now</p>")
        self.assertEqual(html_to_text(markup), "About\n\nWe build invented tools.\n\n- Python\n\n- SQL\n\nApply now")
        self.assertEqual(html_to_text("&lt;p&gt;Escaped &amp;amp; once more&lt;/p&gt;"), "Escaped & once more")
        self.assertEqual(html_to_text(None), "")


DESC = "<p>Build invented &amp; tested services.</p>"
PAYLOADS = {  # each source's own shape, with invented content
    "/gh": {"jobs": [{"id": 11, "absolute_url": "https://careers.example.com/11", "title": "Backend developer",
                      "company_name": "Example Corp", "location": {"name": "Remote, Exampleland"},
                      "first_published": "2026-11-30T10:00:00-05:00", "content": "&lt;p&gt;Build invented &amp;amp; tested services.&lt;/p&gt;"}]},
    "/lv": [{"id": "lv-1", "text": "Data engineer", "hostedUrl": "https://jobs.lever.co/example/lv-1", "workplaceType": "hybrid",
             "categories": {"location": "Example City"}, "createdAt": 1796000000000, "descriptionPlain": "Build invented & tested services.",
             "lists": [{"text": "You have", "content": "<li>Python</li>"}]}],
    "/ab": {"jobs": [{"id": "ab-1", "title": "Platform engineer", "jobUrl": "https://jobs.ashbyhq.com/example/ab-1", "location": "Example City",
                      "isRemote": False, "isListed": True, "publishedAt": "2026-11-29T09:00:00+00:00", "descriptionPlain": "Build invented & tested services."},
                     {"id": "ab-2", "title": "Hidden", "jobUrl": "https://jobs.ashbyhq.com/example/ab-2", "isListed": False}]},
    "/wk": {"name": "Example Corp", "jobs": [{"shortcode": "WK1", "title": "QA engineer", "url": "https://apply.workable.com/example/j/WK1/",
                                              "city": "Example City", "country": "Exampleland", "telecommuting": True,
                                              "published_on": "2026-11-28", "description": DESC}]},
    "/rm": {"0-legal-notice": "invented", "jobs": [{"id": 5, "url": "https://remotive.com/remote-jobs/x-5", "title": "Support lead",
                                                   "company_name": "Example Corp ", "candidate_required_location": "Worldwide",
                                                   "publication_date": "2026-12-01T10:00:00", "description": DESC}]},
    "/an?page=1": {"data": [{"slug": "an-1", "url": "https://www.arbeitnow.com/jobs/an-1", "title": "Werkstudent", "company_name": "Example GmbH",
                             "location": "Example City", "remote": False, "created_at": 1796000000, "description": DESC}],
                   "links": {"next": None}},
    "/ro": [{"legal": "invented notice"}, {"id": "77", "url": "https://remoteok.com/remote-jobs/77", "position": "Designer", "company": "Example Corp",
                                           "location": "Anywhere", "date": "2026-12-02T00:00:00+00:00", "description": DESC}],
    "/hm?q=backend+developer&page=1": {"limit": 20, "jobs": [{"guid": "https://himalayas.app/companies/example/jobs/x", "title": "Backend developer",
                                                              "applicationLink": "https://himalayas.app/companies/example/jobs/x", "companyName": "Example Corp",
                                                              "locationRestrictions": ["Exampleland"], "pubDate": 1796000000, "description": DESC}]},
    "/jt?q=backend+developer&limit=100&sort=pubdate-desc": {"hits": [{
        "id": "31", "headline": "Backend developer", "webpage_url": "https://arbetsformedlingen.se/platsbanken/annonser/31",
        "employer": {"name": "Example AB", "email": "you@example.com"}, "workplace_model": {"label": "Distansarbete"},
        "workplace_address": {"city": None, "municipality": "Example City", "region": "Example County", "country": "Exampleland"},
        "publication_date": "2026-12-01T09:00:00", "description": {"text": "Build invented & tested services."}}]},
    "/jc": {"jobs": [{"id": 9, "url": "https://jobicy.com/jobs/9-x", "jobTitle": "SRE", "companyName": "Example Corp", "jobGeo": "Anywhere",
                      "pubDate": "2026-12-03T00:00:00+00:00", "jobDescription": DESC}]},
}


class AdapterTest(FakeServer):
    def source(self, cls, api):
        s = cls(Fetcher(interval=0))
        s.api = {"": self.base + api, "eu": self.base + api} if isinstance(cls.api, dict) else self.base + api
        return s

    def test_each_source_reads_its_shape(self):
        Fake.routes = {path: (200, body) for path, body in PAYLOADS.items()}
        cases = [(GreenhouseSource, "/gh", "example", ("11", "https://careers.example.com/11", "Backend developer", "Example Corp",
                                                       "Remote, Exampleland", True)),
                 (LeverSource, "/lv", "example", ("lv-1", "https://jobs.lever.co/example/lv-1", "Data engineer", None, "Example City", False)),
                 (AshbySource, "/ab", "example", ("ab-1", "https://jobs.ashbyhq.com/example/ab-1", "Platform engineer", None, "Example City", False)),
                 (WorkableSource, "/wk", "example", ("WK1", "https://apply.workable.com/example/j/WK1/", "QA engineer", "Example Corp",
                                                    "Example City, Exampleland", True)),
                 (RemotiveSource, "/rm", "", ("5", "https://remotive.com/remote-jobs/x-5", "Support lead", "Example Corp", "Worldwide", True)),
                 (ArbeitnowSource, "/an?page={page}", "", ("an-1", "https://www.arbeitnow.com/jobs/an-1", "Werkstudent", "Example GmbH",
                                                          "Example City", False)),
                 (RemoteOkSource, "/ro", "", ("77", "https://remoteok.com/remote-jobs/77", "Designer", "Example Corp", "Anywhere", True)),
                 (HimalayasSource, "/hm?", "backend developer", ("https://himalayas.app/companies/example/jobs/x",
                                                                 "https://himalayas.app/companies/example/jobs/x", "Backend developer",
                                                                 "Example Corp", "Exampleland", True)),
                 (JobicySource, "/jc", "", ("9", "https://jobicy.com/jobs/9-x", "SRE", "Example Corp", "Anywhere", True)),
                 (JobTechSource, "/jt?", "backend developer", ("31", "https://arbetsformedlingen.se/platsbanken/annonser/31",
                                                              "Backend developer", "Example AB", "Example City, Example County, Exampleland", True))]
        for cls, api, board, want in cases:
            with self.subTest(cls.name):
                postings = self.source(cls, api).fetch(board)
                self.assertEqual(len(postings), 1)  # Ashby's unlisted job and Remote OK's notice left out
                p = postings[0]
                self.assertEqual((p.external_id, p.url, p.title, p.company, p.location, p.remote), want)
                self.assertEqual(p.source, cls.name)
                self.assertTrue(p.posted_at.startswith("2026-"), p.posted_at)
                self.assertIn("Build invented & tested services.", p.description)
        self.assertEqual(self.source(HimalayasSource, "/hm?").fetch(""), [])  # no title, no search
        self.assertEqual(self.source(JobTechSource, "/jt?").fetch(""), [])

    def test_board_from_careers_url(self):
        cases = {GreenhouseSource: {"https://boards.greenhouse.io/example": "example",
                                    "https://job-boards.greenhouse.io/example/jobs/123": "example",
                                    "https://boards.greenhouse.io/embed/job_board?for=example": "example"},
                 LeverSource: {"https://jobs.lever.co/example/abc": "example", "https://jobs.eu.lever.co/example": "eu:example"},
                 AshbySource: {"https://jobs.ashbyhq.com/Example.co/uuid": "Example.co"},
                 WorkableSource: {"https://apply.workable.com/example/": "example", "https://example.workable.com/jobs/1": "example"}}
        for cls, urls in cases.items():
            for url, board in urls.items():
                self.assertEqual(cls.board_from_url(url), board, url)
            self.assertIsNone(cls.board_from_url("https://careers.example.com/jobs"))

    def test_register_keeps_the_users_switch(self):
        db = Database(Paths(Path(self.tmp.name) / "data").create().db).migrate()
        reg = SourceRepository(db)
        sources = [cls(Fetcher()) for cls in (*ATS, *BOARDS)]
        reg.sync(sources)
        rows = {r["name"]: r for r in reg.all()}
        self.assertEqual(set(rows), {"greenhouse", "lever", "ashby", "workable", "remotive", "arbeitnow", "remoteok", "himalayas", "jobicy",
                                     "jobtech"})
        self.assertTrue(all(r["terms_url"].startswith("https://") and r["terms_checked_on"] and r["enabled"] for r in rows.values()))
        self.assertTrue(all(rows[n]["attribution"] for n in ("remotive", "arbeitnow", "remoteok", "himalayas", "jobicy", "jobtech")))
        self.assertTrue(reg.set_enabled("remoteok", False))
        reg.sync(sources)  # a restart refreshes the terms, keeps the switch
        self.assertFalse({r["name"]: r for r in reg.all()}["remoteok"]["enabled"])
        self.assertFalse(reg.set_enabled("linkedin", True))


@unittest.skipUnless(os.environ.get("JOBSEEKER_LIVE"), "JOBSEEKER_LIVE=1 reads real public feeds")
class LiveSources(unittest.TestCase):
    """The sources named in JOBSEEKER_LIVE_BOARDS ("<source>" or "<source>:<board or job title>"). Prints
    counts only."""

    def test_live(self):
        fetcher = Fetcher()
        sources = {cls.name: cls(fetcher) for cls in (*ATS, *BOARDS)}
        runs = [(b.partition(":")[0], b.partition(":")[2]) for b in os.environ.get("JOBSEEKER_LIVE_BOARDS", "").split(",") if b]
        for name, board in runs:
            with self.subTest(name):
                t0 = time.monotonic()
                postings = sources[name].fetch(board)
                with_text = sum(1 for p in postings if len(p.description) > 200)
                print(f"\n{name}: {len(postings)} postings, {with_text} with a description, "
                      f"{sum(1 for p in postings if p.remote)} remote, in {time.monotonic() - t0:.1f} s")
                self.assertTrue(postings)
                self.assertTrue(all(p.url.startswith("https://") and p.title for p in postings))


if __name__ == "__main__":
    unittest.main()
