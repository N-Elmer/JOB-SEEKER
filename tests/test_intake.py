"""D4: normalising and fingerprinting postings, the search rules, and the intake's prefilter (place,
near-duplicates, relevance) with a fake embedding model whose vectors count topic words, so similarity
is predictable; every posting is invented."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from src.agent.LLM.ollama_client import OllamaError
from src.agent.tools.sources.job_source import Posting
from src.agent.tools.vector_store import VectorStore
from src.database.company_repository import CompanyRepository
from src.database.database import Database
from src.database.job_repository import JobRepository
from src.database.paths import Paths
from src.database.profile_repository import ProfileRepository
from src.database.source_repository import SourceRepository
from src.model.company import Company
from src.model.job import Job, canonical_url, norm_company, norm_title
from src.model.profile import Search
from src.service.intake import JobIntake

# topic words, German ones on the same axes: a posting in another language lands near its English twin
AXES = [("python", "backend", "api", "services", "entwickler", "dienste", "softwareentwicklerin"),
        ("nurse", "patients", "ward", "care"), ("sales", "quota", "clients", "deals")]


class FakeOllama:
    up = True

    def embed(self, model, texts, as_query=False):
        if not self.up:
            raise OllamaError("Ollama is not running")
        return [[1.0 + sum(t.lower().count(w) for w in ws) * 10 for ws in AXES[:1]] +
                [sum(t.lower().count(w) for w in ws) * 10 + 0.01 for ws in AXES[1:]] for t in texts]


def posting(title, company, location, text, url, source="remotive", remote=None):
    return Posting(source, "", url, url, title, company, location, remote, "2026-12-01", text)


A = posting("Backend Developer (m/w/d)", "Example GmbH", "Example City", "Python backend services and APIs.",
            "https://jobs.example.com/a?utm_source=board#apply")


class NormaliseTest(unittest.TestCase):
    def test_fingerprint_finds_the_same_job_across_sources(self):
        other = posting("backend developer", "Example", "Example City, Exampleland", "Other words.", "https://board.example.org/9")
        self.assertEqual(Job.from_posting(A).fingerprint, Job.from_posting(other).fingerprint)
        self.assertNotEqual(Job.from_posting(A).fingerprint,
                            Job.from_posting(posting("Backend Developer", "Example GmbH", "Other City", "", "https://x.example")).fingerprint)
        self.assertEqual(canonical_url("HTTPS://Jobs.Example.com/a/?utm_source=x&id=3&ref=y#top"), "https://jobs.example.com/a?id=3")
        self.assertEqual(norm_company("Example Holdings, Inc."), "example holdings")
        self.assertEqual(norm_title("Data Engineer (f/m/x) - Remote"), "data engineer remote")
        lever = Job.from_posting(posting("QA engineer", None, "Example City", "", "https://jobs.lever.co/example/1", "lever"),
                                 company_id=4, company="Example Corp")  # the watched company names it
        self.assertEqual((lever.company, lever.company_id), ("Example Corp", 4))

    def test_search_rules(self):
        s = Search(["Backend developer"], ["Python"], ["Example City, Exampleland"], remote=True)
        self.assertTrue(s.fits_place("Other City, Exampleland", None))  # the country matches
        self.assertTrue(s.fits_place("Remote", None) and s.fits_place("Worldwide", True) and s.fits_place(None, None))
        self.assertFalse(s.fits_place("Far City, Farland", None))
        self.assertFalse(s.fits_place("Far City", True) or s.fits_place("Remote - Farland only", True))  # tied elsewhere
        self.assertFalse(Search(["x"], locations=["Example City"]).fits_place("Worldwide", True))  # remote not wanted
        uae = Search(["x"], locations=["United Arab Emirates"], remote=True)
        for place in ("Abu Dhabi", "Dubai - UAE", "Sharjah, U.A.E.", "Belgium, United Arab Emirates", "Middle East",
                      "Remote (GCC)", "EMEA", "Anywhere"):
            self.assertTrue(uae.fits_place(place, True), place)
        for place in ("US Only", "United States", "Europe", "Canada Only", "Remote - USA"):
            self.assertFalse(uae.fits_place(place, True), place)
        self.assertFalse(Search(["x"], locations=["Dubai"]).fits_place("Abu Dhabi", False))  # a city is only that city
        self.assertTrue(Search(["x"], locations=["UAE"]).fits_place("Al Ain, United Arab Emirates", False))
        self.assertTrue(s.fits_words("Senior Backend Engineer", ""))
        self.assertTrue(s.fits_words("Engineer", "We use Python."))
        self.assertFalse(s.fits_words("Senior Nurse", "Care for patients."))  # "senior" says nothing


class IntakeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Paths(Path(self.tmp.name) / "data").create().db).migrate()
        self.ollama = FakeOllama()
        self.profiles = ProfileRepository(self.db)
        self.profiles.replace_searches([Search(["Backend developer"], ["Python"], ["Example City, Exampleland"], remote=True)])
        self.jobs = JobRepository(self.db)
        register = SourceRepository(self.db)
        self.intake = JobIntake(self.jobs, VectorStore(self.db, self.ollama, lambda: "fake"), self.profiles, register)

    def tearDown(self):
        self.tmp.cleanup()

    def states(self):
        return {j.title: (j.state, j.filter_reason) for j in self.jobs.recent()}

    def test_prefilter(self):
        batch = [A,
                 posting("Backend developer", "Example", "Example City, Exampleland", "Same job, board copy.", "https://board.example.org/1"),
                 posting("Nurse", "Example Clinic", "Example City", "Care for patients on the ward.", "https://clinic.example.com/1"),
                 posting("Backend developer", "Far Corp", "Far City, Farland", "Python backend services.", "https://far.example.com/1"),
                 posting("Softwareentwicklerin", "Example AG", "Remote", "Dienste und API, Backend.", "https://example.de/1"),
                 posting("Backend Developer", "Example GmbH", "Example City Centre", "Python backend services and APIs.",
                         "https://jobs.example.com/a2"),  # another place: another posting, kept
                 posting("Backend Developers", "Example GmbH", None, "Python backend services and APIs.",
                         "https://board.example.org/2")]  # no place, an alike title, a close text: the same job
        out = self.intake.ingest(batch)
        self.assertEqual((out["seen"], out["new"], out["kept"], out["similarity"]), (7, 6, 3, True))
        self.assertEqual(out["filtered"], {"place": 1, "off_topic": 1, "duplicate": 1})
        s = self.states()
        self.assertEqual(s["Nurse"], ("filtered_out", "far from your CV and searches"))
        self.assertEqual(s["Softwareentwicklerin"], ("discovered", None))  # none of the user's words, but close
        dup = next(j for j in self.jobs.recent() if j.title == "Backend Developers")
        self.assertEqual((dup.state, dup.duplicate_of), ("filtered_out", next(j.id for j in self.jobs.recent() if j.location == "Example City")))
        self.assertEqual(self.intake.ingest(batch)["new"], 0)  # read again: nothing new
        best = self.jobs.recent("discovered")
        self.assertTrue(all(j.prefilter_score > 0.35 for j in best))

    def test_without_ollama_words_decide(self):
        self.ollama.up = False
        out = self.intake.ingest([A, posting("Softwareentwicklerin", "Example AG", "Remote", "Dienste.", "https://example.de/1"),
                                  posting("Nurse", "Example Clinic", "Example City", "Care.", "https://clinic.example.com/1")])
        self.assertEqual((out["kept"], out["similarity"], out["filtered"]), (1, False, {"off_topic": 2}))

    def test_no_searches_keep_everything_in_place(self):
        self.profiles.replace_searches([])
        out = self.intake.ingest([posting("Nurse", "Example Clinic", "Far City", "Care.", "https://clinic.example.com/1")])
        self.assertEqual(out["kept"], 1)

    def test_changed_searches_bring_place_filtered_jobs_back(self):
        self.profiles.replace_searches([Search(["Backend developer"], ["Python"], ["Example City"])])
        self.intake.ingest([posting("Backend developer", "Remote Co", "Worldwide", "Python backend services.",
                                    "https://remote.example.com/1", remote=True),
                            posting("Nurse", "Remote Clinic", "Worldwide", "Care for patients.", "https://clinic.example.com/9",
                                    remote=True)])
        self.assertEqual(self.intake.recheck_places(), 0)  # same searches: nothing comes back
        self.profiles.replace_searches([Search(["Backend developer"], ["Python"], ["Example City"], remote=True)])
        self.assertEqual(self.intake.recheck_places(), 1)
        s = self.states()
        self.assertEqual((s["Backend developer"], s["Nurse"]), (("discovered", None),
                                                                ("filtered_out", "far from your CV and searches")))

    def test_company_from_the_watchlist(self):
        db_company = CompanyRepository(self.db).save(Company("Example Corp"))
        self.intake.ingest([posting("Backend developer", None, "Example City", "Python.", "https://jobs.lever.co/example/1", "lever")], db_company)
        j = self.jobs.recent()[0]
        self.assertEqual((j.company, j.company_id), ("Example Corp", db_company.id))


class DescribeOnce(unittest.TestCase):
    def test_a_short_list_is_described_once_per_new_job(self):
        calls = []

        class Short:
            def describe(self, p):
                calls.append(p.url)
                return Posting(p.source, p.board, p.external_id, p.url, p.title, "Example Authority", p.location, p.remote,
                               p.posted_at, "Python backend services.")

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Paths(Path(tmp) / "data").create().db).migrate()
            jobs = JobRepository(db)
            intake = JobIntake(jobs, VectorStore(db, FakeOllama(), lambda: "fake"), ProfileRepository(db), SourceRepository(db),
                               {"dubaicareers": Short()})
            p = posting("Data engineer", None, "Dubai", "Open to: all", "https://jobs.example.com/dc/1", "dubaicareers")
            intake.ingest([p])
            intake.ingest([p])  # read again: known by its address, not described again
            self.assertEqual(calls, ["https://jobs.example.com/dc/1"])
            self.assertEqual(jobs.recent()[0].company, "Example Authority")


class MigrationTest(unittest.TestCase):
    def test_older_job_table_gets_the_new_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            con = sqlite3.connect(path)
            con.execute("CREATE TABLE job (id INTEGER PRIMARY KEY, source_id INTEGER, company_id INTEGER, url TEXT NOT NULL, "
                        "title TEXT NOT NULL, location TEXT, posted_at TEXT, description_text TEXT, snapshot_dir TEXT, "
                        "fingerprint TEXT NOT NULL UNIQUE, first_seen TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'discovered')")
            con.close()
            db = Database(path).migrate().migrate()  # twice: the second start adds nothing
            JobRepository(db).add(Job.from_posting(A))
            self.assertEqual(JobRepository(db).recent()[0].company, "Example GmbH")


if __name__ == "__main__":
    unittest.main()
