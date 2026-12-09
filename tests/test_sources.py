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
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.agent.tools.sources.ats import (ATS, AshbySource, GreenhouseSource, LeverSource, OracleSource, PhenomSource, TeamtailorSource,
                                        WorkableSource, WorkdaySource)
from src.agent.tools.sources.boards import (BOARDS, ArbeitnowSource, DubaiCareersSource, GulfJobsSource, HimalayasSource,
                                            JobicySource, JobTechSource, MichaelPageSource, RemoteOkSource, RemotiveSource,
                                            WeWorkRemotelySource, WorkingNomadsSource)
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
        self.answer(Fake.routes.get(self.path, (404, "not found")))

    def do_POST(self):
        """A search sent as JSON; routed by path and the body's page, with the headers it came with."""
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        Fake.hits.append((time.monotonic(), self.path, self.headers.get("User-Agent"), body,
                          {k.lower(): v for k, v in self.headers.items()}))
        page = body.get("pageNo", body.get("offset", body.get("from")))
        self.answer(Fake.routes.get(f"POST {self.path} {page}", (404, "not found")))

    def answer(self, route):
        status, body = route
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
    "/ww": ('<?xml version="1.0"?><rss><channel><item><title>Example Corp: Backend developer</title><region>Anywhere in the World</region>'
            '<pubDate>Wed, 09 Dec 2026 00:40:20 +0000</pubDate><guid>https://weworkremotely.com/remote-jobs/example-1</guid>'
            '<link>https://weworkremotely.com/remote-jobs/example-1?utm_source=rss</link><description>'
            + DESC.replace("&", "&amp;").replace("<", "&lt;") + '</description></item></channel></rss>'),
    "/wn": [{"url": "https://www.workingnomads.com/job/go/1/", "title": "Support lead", "company_name": "Example Corp",
             "location": "Global", "pub_date": "2026-12-08T13:28:45-05:00", "description": DESC}],
}
GULF = ('<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom"><channel><country>UAE</country>{}</channel></feed>')
GULF_ITEM = ('<item><title><![CDATA[Site supervisor]]></title><link rel="alternate" href="https://www.gulfjobs.com/job/site-supervisor-'
             '97191?utm_source=gulfjobs" /><description type="html"><![CDATA[' + DESC + ']]></description><country>UAE</country>'
             '<city> Example City </city><posted_date>2026-11-21</posted_date></item>')
PAGE_TILE = ('<li class="views-row"><div class="job-title"><h3><a href="/job-detail/data-engineer/ref/jn-1" rel="bookmark">Data '
             '&amp; AI engineer</a></h3></div><div class="job-properties"><div class="job-location"><i class="fal"></i> Dubai</div>'
             '</div><div class="job-summary"><div class="job_advert__job-summary-text"><p>Lead invented pipelines.</p></div></div>'
             '</li>')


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
                                                              "Backend developer", "Example AB", "Example City, Example County, Exampleland", True)),
                 (WeWorkRemotelySource, "/ww", "", ("https://weworkremotely.com/remote-jobs/example-1",
                                                    "https://weworkremotely.com/remote-jobs/example-1", "Backend developer",
                                                    "Example Corp", "Anywhere in the World", True)),
                 (WorkingNomadsSource, "/wn", "", ("https://www.workingnomads.com/job/go/1/", "https://www.workingnomads.com/job/go/1/",
                                                   "Support lead", "Example Corp", "Global", True))]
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
                 WorkableSource: {"https://apply.workable.com/example/": "example", "https://example.workable.com/jobs/1": "example"},
                 OracleSource: {"https://abcd.fa.em2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/7":
                                "abcd.fa.em2.oraclecloud.com/CX_1"},
                 TeamtailorSource: {"https://example.teamtailor.com/jobs": "example.teamtailor.com",
                                    "https://careers.example.com/jobs.rss": "careers.example.com"},
                 WorkdaySource: {"https://example.wd3.myworkdayjobs.com/en-US/Example_Careers": "example.wd3.myworkdayjobs.com/Example_Careers",
                                 "https://example.wd3.myworkdayjobs.com/Example_Careers/job/X/Y_R1": "example.wd3.myworkdayjobs.com/Example_Careers"}}
        for cls, urls in cases.items():
            for url, board in urls.items():
                self.assertEqual(cls.board_from_url(url), board, url)
            self.assertIsNone(cls.board_from_url("https://careers.example.com/jobs"))

    def test_sources_with_a_short_list_describe_each_job(self):
        """Oracle and Dubai Careers give a short list and one more request per new job; Teamtailor's RSS."""
        host = self.base.removeprefix("http://")
        Fake.routes = {
            "/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations"
            "&finder=findReqs;siteNumber=CX_1,limit=25,offset=0,sortBy=POSTING_DATES_DESC": (200, {"items": [{"TotalJobsCount": 1, "requisitionList": [
                {"Id": "71", "Title": "Platform engineer", "PrimaryLocation": "Example City", "WorkplaceTypeCode": "ORA_HYBRID",
                 "PostedDate": "2026-12-01", "ShortDescriptionStr": ""}]}]}),
            "/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true&finder=ById;Id=%2271%22,siteNumber=CX_1":
                (200, {"items": [{"ExternalDescriptionStr": DESC, "ExternalQualificationsStr": "<ul><li>Python</li></ul>"}]}),
            "/jobs.rss": (200, '<?xml version="1.0"?><rss xmlns:tt="https://teamtailor.com/locations"><channel><item>'
                               '<title>Store manager</title><description>' + DESC.replace("&", "&amp;").replace("<", "&lt;") + '</description>'
                               '<pubDate>Fri, 04 Dec 2026 13:31:14 +0400</pubDate><link>https://careers.example.com/jobs/1-store</link>'
                               '<remoteStatus>none</remoteStatus><guid>tt-1</guid><company_name>Example Group</company_name><tt:locations>'
                               '<tt:location><tt:city>Example City</tt:city><tt:country>Exampleland</tt:country></tt:location>'
                               '</tt:locations></item></channel></rss>'),
            "POST /dc 1": (200, {"pagingData": {"pageSize": 25, "totalCount": 1}, "requisitionList": [
                {"jobId": "5", "contestNo": "26000005", "column": ["Data engineer", "30/11/2026", "UAE Only"]}]}),
            "/dc/26000005": (200, '<input type="hidden" id="initialHistory" value="ftlx0!|!x!|!!*!%3Cp%3EBuild invented %26amp; '
                                  'tested services.%3C/p%3E!|!!*!%3Cp%3EBuild invented %26amp; tested services.%3C/p%3E!|!Technology!|!'
                                  'Technology!|!Example Authority!|!Example Authority!|!Bachelor"/>'),
        }
        oracle = OracleSource(Fetcher(interval=0))
        oracle.scheme = "http"
        [p] = oracle.fetch(f"{host}/CX_1")
        self.assertEqual((p.external_id, p.title, p.remote, p.url), ("71", "Platform engineer", False, f"{self.base}/hcmUI/CandidateExperience/en/sites/CX_1/job/71"))
        self.assertIn("Build invented & tested services.\n\n- Python", oracle.describe(p).description)
        tt = TeamtailorSource(Fetcher(interval=0))
        tt.scheme = "http"
        [p] = tt.fetch(host)
        self.assertEqual((p.external_id, p.title, p.company, p.location, p.remote, p.posted_at[:10]),
                         ("tt-1", "Store manager", "Example Group", "Example City, Exampleland", False, "2026-12-04"))
        self.assertIn("Build invented & tested services.", p.description)
        dc = DubaiCareersSource(Fetcher(interval=0))
        dc.api, dc.page = self.base + "/dc", self.base + "/dc/{no}"
        self.assertEqual(dc.fetch(""), [])  # no title, no search
        [p] = dc.fetch("data engineer")
        self.assertEqual((p.title, p.posted_at, p.description, p.url), ("Data engineer", "2026-11-30", "Open to: UAE nationals only",
                                                                       self.base + "/dc/26000005"))
        sent = Fake.hits[-1]
        self.assertEqual((sent[3]["fieldData"]["fields"]["KEYWORD"], sent[4].get("tz")), ("data engineer", "GMT+04:00"))
        d = dc.describe(p)
        self.assertEqual(d.company, "Example Authority")
        self.assertEqual(d.description, "Open to: UAE nationals only\n\nBuild invented & tested services.")

    def test_workday_and_phenom(self):
        """Workday: the newest list by POST, a job's detail by GET. Phenom: known by its page, list and detail by POST."""
        host = self.base.removeprefix("http://")
        Fake.routes = {
            "POST /wday/cxs/127/Careers/jobs 0": (200, {"total": 1, "jobPostings": [
                {"title": "ML engineer", "externalPath": "/job/Example-City/ML-engineer_R1", "locationsText": "Example City",
                 "postedOn": "Posted 3 Days Ago"}]}),
            "/wday/cxs/127/Careers/job/Example-City/ML-engineer_R1": (200, {"jobPostingInfo": {
                "jobDescription": DESC, "location": "Example City, Exampleland", "startDate": "2026-12-06", "remoteType": "Remote",
                "hiringOrganization": {"name": "Example Corp"}}}),
            "POST /widgets 0": (200, {"refineSearch": {"totalHits": 1, "data": {"jobs": [
                {"jobId": "77", "title": "Data scientist", "location": "Example City, Exampleland", "postedDate": "2026-12-01T00:00:00.000+0000",
                 "descriptionTeaser": "Models."}]}}}),
            "POST /widgets None": (200, {"jobDetail": {"data": {"job": {"description": DESC, "companyName": "Example Institute"}}}}),
        }
        wd = WorkdaySource(Fetcher(interval=0))
        wd.scheme = "http"
        [p] = wd.fetch(f"{host}/Careers")
        self.assertEqual((p.title, p.url, p.location), ("ML engineer", f"{self.base}/Careers/job/Example-City/ML-engineer_R1", "Example City"))
        self.assertEqual(p.posted_at, (datetime.now(timezone.utc) - timedelta(days=3)).date().isoformat())
        d = wd.describe(p)
        self.assertEqual((d.company, d.location, d.posted_at, d.remote), ("Example Corp", "Example City, Exampleland", "2026-12-06", True))
        self.assertIn("Build invented & tested services.", d.description)
        self.assertEqual(next(h for h in Fake.hits if len(h) > 3)[3], {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": ""})
        page = '<script>phApp.ddo = {"siteConfig": {"locale":"en_xx","refNum":"EXAMPLE"}};</script>'
        self.assertEqual(PhenomSource.board_in_page(page, f"{self.base}/xx/en/search-results"), f"{host}/en_xx")
        self.assertIsNone(PhenomSource.board_in_page("<html>an ordinary page</html>", self.base))
        ph = PhenomSource(Fetcher(interval=0))
        ph.scheme = "http"
        [p] = ph.fetch(f"{host}/en_xx")
        self.assertEqual((p.title, p.url, p.description), ("Data scientist", f"{self.base}/xx/en/job/77", "Models."))
        self.assertEqual({k: [h for h in Fake.hits if len(h) > 3][-1][3][k] for k in ("lang", "country", "ddoKey")}, {"lang": "en_xx", "country": "xx", "ddoKey": "refineSearch"})
        d = ph.describe(p)
        self.assertEqual(d.company, "Example Institute")
        self.assertIn("Build invented & tested services.", d.description)

    def test_gulf_boards(self):
        """GulfJobs: one Atom-namespaced feed per Gulf country. Michael Page: listing pages, then each
        new job's JobPosting data."""
        Fake.routes = {f"/gj-{c}": (200, GULF.format(GULF_ITEM if c == "uae" else "")) for c in GulfJobsSource.countries}
        gj = GulfJobsSource(Fetcher(interval=0))
        gj.api = self.base + "/gj-{country}"
        [p] = gj.fetch()
        self.assertEqual((p.external_id, p.url, p.title, p.location, p.posted_at),
                         ("97191", "https://www.gulfjobs.com/job/site-supervisor-97191", "Site supervisor", "Example City, UAE", "2026-11-21"))
        self.assertIn("Build invented & tested services.", p.description)
        job = {"@context": "http://schema.org/", "@type": "JobPosting", "title": "Data engineer", "datePosted": "2026-12-01",
               "description": "<p>Build invented\n&amp; tested services.</p>"}
        Fake.routes = {"/mp?page=0": (200, "<ul>" + PAGE_TILE + "</ul>"),
                       "/job-detail/data-engineer/ref/jn-1": (200, '<script type="application/ld+json">'
                                                                    + json.dumps(job).replace("\\n", "\n") + "</script>")}
        mp = MichaelPageSource(Fetcher(interval=0))
        mp.site, mp.api = self.base, self.base + "/mp?page={page}"
        [p] = mp.fetch()
        self.assertEqual((p.external_id, p.url, p.title, p.company, p.location, p.description),
                         ("jn-1", self.base + "/job-detail/data-engineer/ref/jn-1", "Data & AI engineer", None, "Dubai",
                          "Lead invented pipelines."))
        d = mp.describe(p)
        self.assertEqual((d.posted_at, d.description), ("2026-12-01", "Build invented\n& tested services."))

    def test_register_keeps_the_users_switch(self):
        db = Database(Paths(Path(self.tmp.name) / "data").create().db).migrate()
        reg = SourceRepository(db)
        sources = [cls(Fetcher()) for cls in (*ATS, *BOARDS)]
        reg.sync(sources)
        rows = {r["name"]: r for r in reg.all()}
        self.assertEqual(set(rows), {"greenhouse", "lever", "ashby", "workable", "oracle", "teamtailor", "workday", "phenom", "remotive", "arbeitnow",
                                     "remoteok", "himalayas", "jobicy", "jobtech", "dubaicareers", "gulfjobs", "michaelpage",
                                 "weworkremotely", "workingnomads"})
        self.assertTrue(all(r["terms_url"].startswith("https://") and r["terms_checked_on"] and r["enabled"] for r in rows.values()))
        self.assertTrue(all(rows[n]["attribution"] for n in ("remotive", "arbeitnow", "remoteok", "himalayas", "jobicy", "jobtech", "dubaicareers")))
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
