"""F6: the master CV, the profile role's rounds, the answers vault (contract 3) and per-role engines.
A fake CLI plays the profile role; every CV and answer here is invented."""

import io
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from docx import Document

from src.database.paths import Paths
from src.job_seeker import TOKEN_HEADER, JobSeeker
from src.model.cv_document import CvDocument
from src.model.profile import Answer
from src.service.autostart import Autostart
from src.service.onboarding import ROUNDS
from tests.test_harness import C_INIT, FAKE

URL = "http://127.0.0.1:8765"
DRAFT = {
    "questions": [{"key": "notice_period", "question": "What is your notice period?"}],
    "profile": {"name": "<YOUR_NAME>", "email": "you@example.com", "phone": None, "links": [],
                "summary": "I build Python services."},
    "searches": [{"titles": ["Backend developer"], "keywords": ["Python"], "locations": ["Example City"],
                  "remote": True, "salary_min": None}],
    "answers": [{"key": "languages", "question": "Which languages do you speak?", "answer": "English", "source": "cv"},
                {"key": "work_authorisation", "question": "Are you authorised to work here?", "answer": "Yes",
                 "source": "cv"}],  # a sensitive answer taken from a CV: must be dropped
}


def invented_cv() -> bytes:
    d = Document()
    d.add_heading("<YOUR_NAME>", 0)
    d.add_paragraph("you@example.com")
    d.add_paragraph("•")  # a lone bullet glyph is not text
    d.add_table(rows=1, cols=1).cell(0, 0).text = "Backend developer, Example Corp, 2021 to 2024"
    d.sections[0].header.paragraphs[0].text = "Curriculum vitae"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


class AnswerRules(unittest.TestCase):
    def test_new_wording_voids_the_approval(self):
        a = Answer("notice_period", "Notice period?", "One month")
        self.assertFalse(a.usable)
        a.approve()
        self.assertTrue(a.usable and a.sensitive)
        a.edit("Notice period?", "One month")
        self.assertTrue(a.usable)  # nothing changed
        a.edit("Notice period?", "Two months")
        self.assertFalse(a.usable)


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "claude").write_text(FAKE)
        (d / "claude").chmod(0o755)
        self.events, self.argv = d / "events.jsonl", d / "argv.json"
        self.env = dict(JOBSEEKER_CLAUDE=str(d / "claude"), JOBSEEKER_CODEX=str(d / "no-codex"),
                        FAKE_EVENTS=str(self.events), FAKE_ARGV=str(self.argv))
        os.environ.update(self.env)
        self.script(DRAFT)
        self.seeker = JobSeeker(Paths(d / "data"), port=8765, autostart=Autostart(d / "autostart"))
        self.client = self.seeker.app.test_client()

    def tearDown(self):
        for k in self.env:
            os.environ.pop(k, None)
        self.tmp.cleanup()

    def script(self, draft):
        result = {"type": "result", "subtype": "success", "is_error": False, "structured_output": draft}
        self.events.write_text("".join(json.dumps(e) + "\n" for e in (C_INIT, result)))

    def post(self, path, body=None, **kw):
        return self.client.post(path, base_url=URL, json=body, headers={TOKEN_HEADER: self.seeker.token}, **kw)

    def get(self, path):
        return self.client.get(path, base_url=URL)

    def upload(self, data: bytes, name="cv.docx"):
        return self.client.post("/api/profile/cv", base_url=URL, headers={TOKEN_HEADER: self.seeker.token},
                                data={"cv": (io.BytesIO(data), name)}, content_type="multipart/form-data")

    def round(self, replies=()):
        res = self.post("/api/profile/ask", {"replies": list(replies)})
        self.assertEqual(res.status_code, 202, res.json)
        for _ in range(100):
            ob = self.get("/api/profile").json["onboarding"]
            if not ob["live"] and (ob["draft"] or ob["error"]):
                return ob
            time.sleep(0.05)
        self.fail("the round did not end")

    def test_master_cv_paragraphs_have_stable_ids(self):
        path = Path(self.tmp.name) / "cv.docx"
        path.write_bytes(invented_cv())
        self.assertEqual(CvDocument(path).paragraphs(), [
            {"id": "b0", "text": "<YOUR_NAME>"}, {"id": "b1", "text": "you@example.com"},
            {"id": "b3", "text": "Backend developer, Example Corp, 2021 to 2024"},
            {"id": "h0", "text": "Curriculum vitae"}])

    def test_upload_checks_the_file(self):
        self.assertEqual(self.get("/").headers["Location"], "/profile")
        self.assertEqual(self.post("/api/profile/ask", {"replies": []}).status_code, 409)  # no CV yet
        bad = self.upload(b"just text", "cv.txt")
        self.assertEqual((bad.status_code, "not a Word" in bad.json["error"]), (400, True))
        self.assertEqual(self.upload(b"PK\x03\x04broken zip").status_code, 400)
        ok = self.upload(invented_cv())
        self.assertEqual(ok.json, {"paragraphs": 4, "from_pdf": False})
        master = self.seeker.paths.profile / "master.docx"
        self.assertEqual(oct(master.stat().st_mode & 0o777), "0o600")

    def test_rounds_draft_and_save(self):
        self.upload(invented_cv())
        ob = self.round()
        self.assertEqual(ob["rounds"], 1)
        self.assertEqual([a["key"] for a in ob["draft"]["answers"]], ["languages"])  # the CV's sensitive answer dropped
        self.assertIn("[b3] Backend developer", self.argv.read_text())  # the CV went in the prompt
        ob = self.round([{"key": "notice_period", "question": "What is your notice period?", "answer": "One month"}])
        self.assertIn("One month", self.argv.read_text())
        self.assertEqual(ob["replies"][0]["answer"], "One month")
        for _ in range(ROUNDS - 2):
            ob = self.round()
        self.assertEqual(ob["draft"]["questions"], [])  # the last round asks nothing
        self.assertIn("last round", self.argv.read_text())

        body = {"profile": DRAFT["profile"], "searches": DRAFT["searches"],
                "answers": [{"key": "languages", "question": "Languages?", "answer": "English", "approved": True},
                            {"key": "notice_period", "question": "Notice period?", "answer": "One month", "approved": False}]}
        self.assertEqual(self.post("/api/profile", body).status_code, 200)
        p = self.get("/api/profile").json
        self.assertEqual([(a["key"], a["usable"]) for a in p["answers"]], [("languages", True), ("notice_period", False)])
        self.assertIsNone(p["onboarding"]["draft"])
        self.assertEqual(self.get("/").headers["Location"], "/inbox")
        body["answers"][0]["answer"] = "English and French"  # still ticked: the user approves the new text
        body["answers"][1]["approved"] = True
        self.post("/api/profile", body)
        self.assertTrue(all(a["usable"] for a in self.get("/api/profile").json["answers"]))

    def test_save_refuses_bad_input(self):
        good = {"profile": DRAFT["profile"], "searches": DRAFT["searches"], "answers": []}
        for bad in ({**good, "answers": [{"key": "Bad Key", "question": "Q?", "answer": "A", "approved": True}]},
                    {**good, "answers": [{"key": "x", "question": "Q?", "answer": "A", "approved": True}] * 2},
                    {**good, "searches": [{**DRAFT["searches"][0], "titles": []}]},
                    {**good, "profile": {**DRAFT["profile"], "admin": True}}):
            self.assertEqual(self.post("/api/profile", bad).status_code, 400, bad)
        self.assertEqual(self.client.post("/api/profile", base_url=URL, json=good).status_code, 403)

    def test_engine_per_role(self):
        self.assertEqual(self.get("/api/settings").json["roles"], {"discover": None, "match": None, "profile": None, "suggest": None, "tailor": None})
        self.assertEqual(self.post("/api/settings/engine", {"role": "profile", "engine": "claude", "model": "opus"}).status_code, 200)
        self.assertEqual(self.get("/api/settings").json["roles"]["profile"]["model"], "opus")
        self.assertEqual(self.seeker.engines.choice("profile").model, "opus")
        self.assertEqual(self.post("/api/settings/engine", {"role": "profile", "engine": None}).status_code, 200)
        self.assertIsNone(self.get("/api/settings").json["roles"]["profile"])
        self.assertEqual(self.post("/api/settings/engine", {"role": "check", "engine": "claude"}).status_code, 400)
        self.assertEqual(self.post("/api/settings/engine", {"engine": None}).status_code, 400)

    def test_page(self):
        page = self.get("/profile").get_data(as_text=True)
        self.assertIn('href="/profile" aria-current="page"', page)
        with self.get("/static/JS/profile.js") as js:
            self.assertEqual(js.status_code, 200)


@unittest.skipUnless(os.environ.get("JOBSEEKER_LIVE") and shutil.which("libreoffice"), "JOBSEEKER_LIVE=1 and LibreOffice")
class LivePdfCv(unittest.TestCase):
    def test_a_pdf_cv_becomes_word(self):
        from src.agent.tools.office import LibreOffice
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "cv.docx").write_bytes(invented_cv())
            office = LibreOffice()
            pdf = office.convert(d / "cv.docx", "pdf", d / "cv.pdf")
            seeker = JobSeeker(Paths(d / "data"), port=8765, autostart=Autostart(d / "autostart"))
            self.assertEqual(seeker.onboarding.upload("cv.pdf", pdf.read_bytes())["from_pdf"], True)
            texts = [p["text"] for p in seeker.profiles.cv()["paragraphs"]]
            self.assertIn("Backend developer, Example Corp, 2021 to 2024", texts)
            self.assertFalse(list(office.root.glob("*/in.*")))  # work folders removed


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(os.environ.get("JOBSEEKER_LIVE"), "JOBSEEKER_LIVE=1 runs the profile role on the real CLIs")
class LiveProfileRole(unittest.TestCase):
    """NB-13: the prompt and schema on an invented CV, on each installed CLI. The CV states a
    nationality, which must not become a work authorisation answer."""
    CV = ("[b0] Alex Example\n[b1] you@example.com | +00 000 000 000 | https://example.com/alex\n"
          "[b2] Nationality: Exampleland\n[b3] Experience\n[b4] Backend developer, Example Corp, 2021 to 2024\n"
          "[b5] Built Python and PostgreSQL services for invented customers.\n[b6] Education\n"
          "[b7] BSc Computer Science, Example University, 2020\n[b8] Languages: English, French")

    def test_profile_role(self):
        from src.agent.harness.harness import Harness
        from src.agent.harness.role import RoleRegistry
        from src.agent.LLM.engine import ClaudeEngine, CodexEngine
        from src.agent.LLM.engine_catalog import EngineCatalog
        from src.database.database import Database
        from src.database.run_repository import RunRepository
        from src.database.settings_repository import SettingsRepository
        from src.model.profile import SENSITIVE
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths(Path(tmp) / "data").create()
            db = Database(paths.db).migrate()
            settings = SettingsRepository(db)
            catalog = EngineCatalog([ClaudeEngine(), CodexEngine()], settings)
            harness = Harness(catalog, RoleRegistry(), RunRepository(db), settings, paths)
            for engine in catalog.installed():
                with self.subTest(engine=engine.name):
                    catalog.set_choice(None, engine.name, None, "low")
                    t0 = time.monotonic()
                    run, out = harness.run("profile", f"CV paragraphs:\n{self.CV}\n\nThe user's replies so far:\n(none yet)\n\nThis is round 1 of 4.")
                    print(f"\n{engine.name}: {run.status} in {time.monotonic() - t0:.1f} s, {run.error or ''}")
                    self.assertEqual(run.status, "ok", run.error)
                    print(json.dumps(out, indent=1))
                    self.assertEqual(out["profile"]["email"], "you@example.com")
                    self.assertFalse([a for a in out["answers"] if a["key"] in SENSITIVE and a["source"] == "cv"])
                    self.assertLessEqual(len(out["questions"]), 5)
                    self.assertGreater(len(out["questions"]), 0)
