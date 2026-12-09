"""T5: the notification center, the Telegram bot (pairing, other chats ignored, buttons, replies to
questions) against a fake Telegram server, and email (test mail, STARTTLS, the daily digest)
against a fake SMTP server. Private details never leave the computer. Invented data only."""

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from src.database.paths import Paths
from src.job_seeker import TOKEN_HEADER, JobSeeker
from src.model.job import Job, Tailoring
from src.service.autostart import Autostart
from src.service.notify import EmailNotifier, Notifier
from src.service.telegram import KEY, STATE, TRIES

TOKEN = "123456:" + "A" * 35
USER, OTHER = 1001, 2002  # invented chat ids
URL = "http://127.0.0.1:8765"


class FakeKeyring(dict):
    def set(self, key, value):
        self[key] = value

    def delete(self, key):
        self.pop(key, None)


class FakeTelegram(BaseHTTPRequestHandler):
    calls: list = []
    updates: list = []

    def do_POST(self):
        token, method = self.path.removeprefix("/bot").split("/")
        params = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if token != TOKEN:
            return self._answer(401, {"ok": False, "description": "Unauthorized"})
        self.calls.append((method, params))
        result = {"getMe": {"username": "example_bot"}, "sendMessage": {"message_id": len(self.calls)},
                  "getUpdates": self.updates[:]}.get(method, True)
        self.updates.clear() if method == "getUpdates" else None
        self._answer(200, {"ok": True, "result": result})

    def _answer(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class FakeSmtp:
    sent: list = []

    def __init__(self, host, port, timeout=30, context=None):
        self.host, self.port, self.tls = host, port, context is not None

    def starttls(self, context=None):
        self.tls = True

    def login(self, user, password):
        if password != "app-password":
            raise OSError("535 authentication failed")

    def send_message(self, msg):
        assert self.tls, "never without TLS"
        FakeSmtp.sent.append(msg)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Recorder(Notifier):
    def __init__(self, remote):
        self.remote, self.notes = remote, []

    def send(self, note):
        self.notes.append(note)


class NotifyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.keyring = FakeKeyring()
        self.seeker = s = JobSeeker(Paths(d / "data"), port=8765, autostart=Autostart(d / "autostart"), keyring=self.keyring)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeTelegram)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        s.telegram.api = f"http://127.0.0.1:{self.server.server_port}"
        s.telegram.start = lambda: None  # the test polls; no bot thread
        FakeTelegram.calls, FakeTelegram.updates, FakeSmtp.sent = [], [], []
        s.email.SSL = s.email.PLAIN = FakeSmtp
        s.settings.set("private_terms", ["Example Secret"])
        self.client = s.app.test_client()
        self.post = lambda path, body=None: self.client.post(URL + path, json=body or {}, headers={TOKEN_HEADER: s.token})

    def tearDown(self):
        self.seeker.telegram.stop()
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def job(self, state, title="Backend developer"):
        j = self.seeker.jobs.add(Job(f"https://careers.example.com/{title}", title, title, "2026-12-09T00:00:00+00:00",
                                     company="Example Corp", location="Example City"))
        j.state = state
        self.seeker.jobs.save([j])
        return j

    def sent(self):
        """The texts and buttons sent since the last look."""
        out = [(p["text"], p.get("reply_markup")) for m, p in FakeTelegram.calls if m == "sendMessage"]
        FakeTelegram.calls.clear()
        return out

    def update(self, chat, text=None, reply_to=None, data=None, kind="private"):
        u = {"update_id": len(FakeTelegram.updates) + 1}
        if data:
            u["callback_query"] = {"id": "q1", "data": data, "message": {"chat": {"id": chat}}}
        else:
            u["message"] = {"chat": {"id": chat, "type": kind}, "text": text,
                            **({"reply_to_message": {"message_id": reply_to}} if reply_to else {})}
        FakeTelegram.updates.append(u)
        self.seeker.telegram.poll(None)

    def pair(self):
        code = self.post("/api/notify/telegram", {"token": TOKEN}).get_json()["code"]
        self.update(USER, f"/start {code}")
        self.sent()

    def test_center_blanks_private_details_for_remote_channels_only(self):
        local, remote = Recorder(False), Recorder(True)
        self.seeker.notices.notifiers = [local, remote]
        j = self.job("tailored", "Lead at Example Secret")
        self.seeker.notices.notify("example secret news", "About Example Secret.", jobs=[j], questions=["Example Secret?"])
        self.assertEqual(local.notes[0].title, "example secret news")
        self.assertEqual((remote.notes[0].title, remote.notes[0].body, remote.notes[0].questions, remote.notes[0].jobs[0].title),
                         ("[private] news", "About [private].", ("[private]?",), "Lead at [private]"))

    def test_pairing_other_chats_and_the_token(self):
        bad = self.post("/api/notify/telegram", {"token": "123456:" + "B" * 35})
        self.assertEqual((bad.status_code, bad.get_json()["error"]), (409, "Telegram did not answer: Unauthorized"))
        self.assertEqual(self.post("/api/notify/telegram", {"token": "not a token"}).status_code, 400)
        state = self.post("/api/notify/telegram", {"token": TOKEN}).get_json()
        self.assertEqual((state["bot"], state["paired"], len(state["code"])), ("example_bot", False, 8))
        self.assertEqual(self.keyring[KEY], TOKEN)
        self.assertNotIn(TOKEN, self.client.get(URL + "/api/notify").get_data(as_text=True))  # never shown again
        self.update(OTHER, state["code"], kind="group")  # a group never pairs
        self.assertFalse(self.seeker.telegram.ready())
        for _ in range(TRIES):  # wrong codes end the code
            self.update(OTHER, "/start 00000000")
        self.assertIsNone(self.seeker.settings.get(STATE)["code"])
        self.update(OTHER, state["code"])  # the right code, too late
        self.assertFalse(self.seeker.telegram.ready())
        code = self.post("/api/notify/telegram").get_json()["code"]  # a new code, the token kept
        self.update(USER, f"/start {code}")
        self.assertTrue(self.seeker.telegram.ready())
        self.assertIn("Paired", self.sent()[0][0])
        self.update(OTHER, "hello")  # other chats are ignored, without a word
        self.update(OTHER, data=f"a:{self.job('ready_for_review').id}")
        self.assertEqual(self.sent(), [])
        self.update(USER, "hello")
        self.assertIn("in the app", self.sent()[0][0])
        self.client.delete(URL + "/api/notify/telegram", headers={TOKEN_HEADER: self.seeker.token})
        self.assertNotIn(KEY, self.keyring)
        self.assertFalse(self.seeker.telegram.describe()["connected"])

    def test_buttons_reject_snooze_and_approve(self):
        self.pair()
        ready, tailored = self.job("ready_for_review"), self.job("tailored", "Data engineer")
        self.seeker.notices.notify("2 jobs", "Open the Inbox.", kind="matches", jobs=[ready, tailored])
        messages = self.sent()
        self.assertEqual(messages[0][0], "2 jobs\nOpen the Inbox.")
        self.assertEqual([b["callback_data"] for b in messages[1][1]["inline_keyboard"][0]],
                         [f"a:{ready.id}", f"r:{ready.id}", f"s:{ready.id}"])
        self.assertEqual([b["text"] for b in messages[2][1]["inline_keyboard"][0]], ["Reject"])
        self.update(USER, data=f"a:{tailored.id}")  # the app's rules hold: only a job ready for review
        self.assertIn("Not done: only a job ready for review", self.sent()[0][0])
        self.update(USER, data=f"s:{ready.id}")
        self.assertEqual(self.seeker.jobs.get([ready.id])[0].state, "snoozed")
        self.update(USER, data=f"r:{tailored.id}")
        ask = FakeTelegram.calls[-1]
        self.assertEqual(ask[1]["reply_markup"], {"force_reply": True})
        self.update(USER, "Too far away", reply_to=len(FakeTelegram.calls))
        self.assertEqual(self.seeker.jobs.get([tailored.id])[0].state, "rejected")
        self.assertEqual(self.seeker.jobs.decisions(tailored.id)[-1]["reason"], "Too far away")

    def test_the_settings_test_changes_nothing(self):
        self.pair()
        self.seeker.email.settings.set(EmailNotifier.ACCOUNT, {"host": "smtp.example.com", "port": 465,
                                                               "user": "you@example.com", "to": "you@example.com"})
        self.keyring[EmailNotifier.KEY] = "app-password"
        j = self.job("ready_for_review")
        self.assertTrue(self.post("/api/notify/test").get_json()["telegram"])
        calls = [p for m, p in FakeTelegram.calls if m == "sendMessage"]
        self.assertEqual(len(calls), 6)  # 4 notes, a job with its buttons, the question
        self.assertEqual([b["callback_data"] for b in calls[1]["reply_markup"]["inline_keyboard"][0]],
                         [f"ta:{j.id}", f"tr:{j.id}", f"ts:{j.id}"])
        question = next(n for n, (m, p) in enumerate(FakeTelegram.calls, 1) if "Test question" in p.get("text", ""))
        self.sent()
        self.update(USER, data=f"ta:{j.id}")
        self.update(USER, "I like Python", reply_to=question)
        self.assertEqual([t for t, _ in self.sent()], ["Test: the Approve button works. Nothing was changed.",
                                                       "Test: your reply arrived. Nothing was sent to the agent."])
        self.assertEqual(self.seeker.jobs.get([j.id])[0].state, "ready_for_review")
        self.assertEqual(len(FakeSmtp.sent), 1)  # the digest, at once
        self.assertIn("Test 1 of 4", FakeSmtp.sent[0].get_content())
        self.assertNotIn("Test 4 of 4", FakeSmtp.sent[0].get_content())

    def test_replies_to_questions_start_the_next_round(self):
        self.pair()
        j = self.job("tailored")
        self.seeker.jobs.save_tailoring(j, Tailoring(j.id, str(Path(self.tmp.name) / "t"), questions=[
            {"question": "Did you lead the Example project?", "why": "the job asks"},
            {"question": "Which Python version?", "why": "the job asks"}]))
        started = []
        self.seeker.tailor.start = lambda job_id, background=False, answers=None: started.append((job_id, answers))
        self.seeker.notices.notify("2 questions", "Your answers help.", kind="question", jobs=[j],
                                   questions=["Did you lead the Example project?", "Which Python version?"])
        first, second = [n for n, (m, p) in enumerate(FakeTelegram.calls, 1) if "Question about" in p.get("text", "")]
        self.update(USER, "Yes, for two years", reply_to=first)
        self.assertEqual(started, [])
        self.update(USER, "3.12", reply_to=second)
        self.assertEqual(started, [(j.id, [{"question": "Did you lead the Example project?", "answer": "Yes, for two years"},
                                           {"question": "Which Python version?", "answer": "3.12"}])])

    def test_email_test_mail_digest_and_password_in_the_keyring(self):
        account = {"host": "smtp.example.com", "port": 587, "user": "you@example.com", "to": "you@example.com"}
        wrong = self.post("/api/notify/email", {**account, "password": "wrong-one"})
        self.assertEqual(wrong.status_code, 409)
        self.assertIsNone(self.seeker.email.account())
        self.assertEqual(self.post("/api/notify/email", {**account, "password": "app-password"}).status_code, 200)
        self.assertEqual((self.keyring[EmailNotifier.KEY], FakeSmtp.sent[0]["Subject"]), ("app-password", "Job Seeker: test"))
        self.assertNotIn("app-password", self.client.get(URL + "/api/notify").get_data(as_text=True))
        self.seeker.notices.notify("1 new job match at Example Secret", "Open the Inbox.", kind="matches")
        self.seeker.notices.notify("The job search failed", "No network.", kind="failed")  # never by email
        self.seeker.notices.tick()
        self.seeker.notices.tick()  # one digest a day
        self.assertEqual(len(FakeSmtp.sent), 2)
        body = FakeSmtp.sent[1].get_content()
        self.assertIn("- 1 new job match at [private]. Open the Inbox.", body)
        self.assertNotIn("failed", body)
        self.client.delete(URL + "/api/notify/email", headers={TOKEN_HEADER: self.seeker.token})
        self.assertNotIn(EmailNotifier.KEY, self.keyring)
        self.assertFalse(self.seeker.email.ready())


if __name__ == "__main__":
    unittest.main()
