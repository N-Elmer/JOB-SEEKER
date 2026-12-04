"""F7: the Ollama client (loopback and local models only) and the vector store, against a fake Ollama
on a local port; the live test uses the real one (JOBSEEKER_LIVE=1). Invented texts only."""

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from src.agent.LLM.ollama_client import OllamaClient, OllamaError
from src.agent.tools.vector_store import VectorStore
from src.database.database import Database
from src.database.paths import Paths
from src.job_seeker import TOKEN_HEADER, JobSeeker
from src.service.autostart import Autostart

WORDS = ["visa", "sponsorship", "salary", "notice", "python", "remote", "relocate", "degree"]


def fake_vector(text: str) -> list[float]:
    """A bag of known words, so similar questions get similar vectors."""
    t = text.lower()
    return [float(w in t) for w in WORDS] + [0.01]


class FakeOllama(BaseHTTPRequestHandler):
    calls: list = []

    def log_message(self, *a):
        pass

    def reply(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/version":
            return self.reply({"version": "0.0.1"})
        if self.path == "/api/tags":
            return self.reply({"models": [{"name": "embeddinggemma:latest", "size": 1}, {"name": "judge:latest", "size": 1},
                                          {"name": "nomic-embed-text:latest", "size": 1},
                                          {"name": "big:cloud", "size": 1}, {"name": "far:latest", "remote_host": "x"}]})
        if self.path == "/api/ps":
            return self.reply({"models": [{"name": "judge:latest", "size": 100, "size_vram": 50}]})
        self.reply({"error": "not found"}, 404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.calls.append((self.path, body))
        if self.path == "/api/embed":
            return self.reply({"embeddings": [fake_vector(t) for t in body["input"]]})
        if self.path == "/api/chat":
            return self.reply({"message": {"content": json.dumps({"ok": True})}})
        if self.path == "/api/generate":
            return self.reply({"done_reason": "unload"})
        if self.path == "/v1/systemone":
            return self.reply({"answers": {"q": {"noul": 0.9}}})
        self.reply({"error": "not found"}, 404)


class OllamaTest(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.device = "auto"
        self.client = OllamaClient(self.url, device=lambda: self.device)
        FakeOllama.calls.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Paths(Path(self.tmp.name) / "data").create().db).migrate()
        self.model = "embeddinggemma"
        self.store = VectorStore(self.db, self.client, lambda: self.model)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def test_loopback_only(self):
        for url in ("http://192.168.1.5:11434", "http://ollama.example.com", "https://example.com:11434"):
            with self.assertRaises(ValueError):
                OllamaClient(url)
        OllamaClient("http://localhost:11434")

    def test_status_and_local_models_only(self):
        s = self.client.status()
        self.assertEqual((s["running"], s["version"]), (True, "0.0.1"))
        self.assertEqual({m["name"]: m["local"] for m in s["models"]},
                         {"embeddinggemma:latest": True, "judge:latest": True, "nomic-embed-text:latest": True, "big:cloud": False, "far:latest": False})
        self.assertEqual(s["loaded"], [{"name": "judge:latest", "processor": "50% GPU, 50% CPU"}])
        for model in ("big:cloud", "far", "missing"):
            with self.assertRaises(OllamaError):
                self.client.embed(model, ["x"])
        self.assertEqual(FakeOllama.calls, [])  # nothing was sent to a refused model

    def test_calls_carry_prefixes_device_and_schema(self):
        self.client.embed("embeddinggemma", ["a posting"])
        self.client.embed("embeddinggemma", ["a question"], as_query=True)
        self.assertEqual([c[1]["input"][0] for c in FakeOllama.calls],
                         ["title: none | text: a posting", "task: search result | query: a question"])
        self.assertNotIn("num_gpu", FakeOllama.calls[0][1]["options"])
        self.device = "cpu"
        self.assertEqual(self.client.chat("judge", "system", "user", {"type": "object"}), {"ok": True})
        chat = FakeOllama.calls[-1][1]
        self.assertEqual((chat["options"]["num_gpu"], chat["options"]["temperature"], chat["format"]), (0, 0, {"type": "object"}))
        unloads = [c[1] for c in FakeOllama.calls if c[0] == "/api/generate"]
        self.assertEqual(unloads, [{"model": "embeddinggemma", "keep_alive": 0}])  # the device changed: reload elsewhere
        self.assertEqual(self.client.decide("judge", "text", {"q": {"type": "noul"}}), {"q": {"noul": 0.9}})

    def test_vector_store(self):
        answers = {"visa": "Will you now or in the future need visa sponsorship?",
                   "salary": "What are your salary expectations?",
                   "notice": "What is your notice period?"}
        self.assertEqual(self.store.add("answer", answers), 3)
        self.assertEqual(self.store.add("answer", answers), 0)  # unchanged: not embedded again
        self.assertEqual(self.store.add("answer", {**answers, "notice": "How long is your notice?"}), 1)
        self.assertEqual(self.store.nearest("answer", "Do you require sponsorship for a work visa?", 2)[0][0], "visa")
        self.model = "nomic-embed-text"  # another model: the old vectors are not compared; words until re-embedded
        self.assertEqual(self.store.nearest("answer", "visa sponsorship")[0][0], "visa")
        self.assertEqual(self.store.add("answer", answers), 3)
        self.model = "embeddinggemma"
        self.store.remove("answer", "salary")
        self.server.shutdown()  # Ollama gone: the word search stands in
        self.store.ollama = OllamaClient("http://127.0.0.1:9")
        hits = self.store.words("answer", "visa?")
        self.assertEqual([h[0] for h in hits], ["visa"])
        self.assertEqual(self.store.nearest("answer", "What notice do you need?")[0][0], "notice")
        self.assertFalse(self.store.words("answer", "salary"))  # removed
        with self.assertRaises(ValueError):
            self.store.add("secret", {"x": "y"})

    def test_settings_show_ollama_and_check_model_names(self):
        os.environ["JOBSEEKER_OLLAMA"] = self.url
        try:
            seeker = JobSeeker(Paths(Path(self.tmp.name) / "app"), port=8765, autostart=Autostart(Path(self.tmp.name) / "a"))
        finally:
            del os.environ["JOBSEEKER_OLLAMA"]
        client = seeker.app.test_client()
        s = client.get("/api/settings", base_url="http://127.0.0.1:8765").json
        self.assertEqual((s["ollama"]["running"], s["preferences"]["judge_model"]), (True, "gemma4:e4b"))
        post = lambda body: client.post("/api/settings", base_url="http://127.0.0.1:8765", json=body,
                                        headers={TOKEN_HEADER: seeker.token}).status_code
        self.assertEqual(post({"judge_model": "judge", "local_ai_device": "cpu"}), 200)
        self.assertEqual(post({"judge_model": "rm -rf /"}), 400)
        self.assertEqual(post({"local_ai_device": "gpu"}), 400)
        self.assertEqual(seeker.ollama.device(), "cpu")


@unittest.skipUnless(os.environ.get("JOBSEEKER_LIVE"), "JOBSEEKER_LIVE=1 uses the real Ollama and its models")
class LiveOllama(unittest.TestCase):
    def test_the_chosen_models(self):
        import time
        client = OllamaClient()
        s = client.status()
        self.assertTrue(s["running"], s["error"])
        print(f"\nOllama {s['version']}, {len(s['models'])} models")
        with tempfile.TemporaryDirectory() as tmp:
            store = VectorStore(Database(Paths(Path(tmp) / "data").create().db).migrate(), client, lambda: "embeddinggemma")
            t0 = time.monotonic()
            store.add("question", {"visa": "Will you now or in the future require sponsorship for employment visa status?",
                                   "salary": "What are your salary expectations for this role?",
                                   "notice": "What is your notice period?",
                                   "relocate": "Are you willing to relocate?"})
            best = store.nearest("question", "Do you need a work permit sponsored by the employer?", 2)
            print(f"embeddinggemma: {best} in {time.monotonic() - t0:.1f} s")
            self.assertEqual(best[0][0], "visa")
        t0 = time.monotonic()
        kinds = {"received": "The recipient's job application was received or is being reviewed.",
                 "interview": "An interview about a role the recipient applied for is proposed or scheduled.",
                 "not_job": "Not about jobs or hiring for the recipient: shopping, banking, news, personal."}
        a = client.decide("laya", "Thank you for applying to the backend developer role at Example Corp. "
                                  "We have received your application and will review it.",
                          {"kind": {"type": "choice", "instructions": "What kind of email is this?", "criteria": kinds}})
        print(f"laya: {a['kind']['choice']} {a['kind']['probabilities']} in {time.monotonic() - t0:.1f} s")
        self.assertEqual(a["kind"]["choice"], "received")  # S7: the choice question is the signal that works
        t0 = time.monotonic()
        out = client.chat("gemma4:e4b", "Answer in JSON.", "Is 'Your interview is on Monday' about a job? Answer job: true or false.",
                          {"type": "object", "properties": {"job": {"type": "boolean"}}, "required": ["job"]}, think=False)
        print(f"gemma4:e4b: {out} in {time.monotonic() - t0:.1f} s; loaded: {client.status()['loaded']}")
        self.assertTrue(out["job"])


if __name__ == "__main__":
    unittest.main()
