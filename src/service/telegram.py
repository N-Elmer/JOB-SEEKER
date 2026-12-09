"""The Telegram bot (T5): a bot the user makes with BotFather, its token in the system keyring.
Long polling (getUpdates), so no public server. Pairing: Settings shows a one-time code (10 minutes,
5 tries); the first private chat to send it is the user's, and from then on every other chat is
ignored. The bot sends the notifications; under a job it offers what the user may do there
(approve, reject with a reason, snooze), through the same Approvals service as the app; it never
fills or submits anything (contract 2). The tailor role's questions come one message each, and the
replies start the next round of suggestions once every question has one. stdlib only (urllib)."""

from __future__ import annotations

import hmac
import json
import logging
import secrets
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from src.agent.LLM.engine_catalog import NoEngine
from src.agent.harness.harness import Held
from src.database.job_repository import JobRepository
from src.database.settings_repository import SettingsRepository
from src.model.job import Job
from src.service.approvals import Approvals
from src.service.notify import Keyring, Note, Notifier
from src.service.tailor import Tailor

API = "https://api.telegram.org"
KEY, STATE = "telegram_token", "telegram"  # keyring key; settings key {"bot", "chat", "code", "code_until", "tries"}
CODE_MINUTES, TRIES = 10, 5
SNOOZE_DAYS = 7
JOBS = 5  # ponytail: job messages per notification, the rest are in the Inbox
WAIT = 30  # seconds before polling again after an error, or while there is no token
log = logging.getLogger("job_seeker.telegram")


class TelegramError(ValueError):
    """Telegram refused; the message is its own description (it never holds the token)."""


class TelegramBot(Notifier):
    remote = True
    POLL = 25  # seconds a getUpdates call waits for news

    def __init__(self, settings: SettingsRepository, keyring: Keyring, approvals: Approvals, tailor: Tailor,
                 jobs: JobRepository, api: str = API):
        self.settings, self.keyring, self.approvals, self.tailor, self.jobs, self.api = \
            settings, keyring, approvals, tailor, jobs, api
        self._token: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # ponytail: in memory; after a restart a reply to an older message gets the help text, store them if that bites
        self.pending: dict[int, tuple] = {}  # message id -> ("reject", job id) or ("answer", job id, question index)
        self.answers: dict[int, dict[int, str]] = {}  # job id -> question index -> the user's answer

    # the user's side, from Settings

    def state(self) -> dict:
        return self.settings.get(STATE) or {}

    def describe(self) -> dict:
        s = self.state()
        return {"connected": bool(s), "bot": s.get("bot"), "paired": bool(s.get("chat")),
                "code": s.get("code"), "code_until": s.get("code_until")}

    def connect(self, token: str | None = None) -> dict:
        """With a token: checks it with Telegram and keeps it. Either way a new pairing code; the
        chat paired before is forgotten until a chat sends the new code."""
        token = token or self.token
        if not token:
            raise TelegramError("paste your bot's token first")
        me = self._call("getMe", {}, token)
        self.keyring.set(KEY, token)
        self._token = token
        until = datetime.now(timezone.utc) + timedelta(minutes=CODE_MINUTES)
        self.settings.set(STATE, {"bot": me.get("username"), "chat": None, "code": secrets.token_hex(4), "tries": 0,
                                  "code_until": until.isoformat(timespec="seconds")})
        self.start()
        return self.describe()

    def disconnect(self) -> None:
        self.keyring.delete(KEY)
        self._token = None
        self.settings.set(STATE, None)

    @property
    def token(self) -> str | None:
        if self._token is None and self.state():
            self._token = self.keyring.get(KEY)
        return self._token

    # Notifier

    def ready(self) -> bool:
        return bool(self.state().get("chat")) and bool(self.token)

    def send(self, note: Note) -> None:
        self._send(f"{note.title}\n{note.body}")
        for job in () if note.questions else note.jobs[:JOBS]:  # a question names its job itself
            if buttons := self._buttons(job, "t" if note.test else ""):
                self._send(self._line(job), buttons)
        for i, q in enumerate(note.questions):
            sent = self._send(f"Question about {self._line(note.jobs[0])}:\n{q}\n\nReply to this message to answer.",
                              force_reply=True)
            self.pending[sent] = ("test" if note.test else "answer", note.jobs[0].id, i)

    @staticmethod
    def _line(job: Job) -> str:
        return " · ".join(filter(None, (job.title, job.company, job.location)))

    @staticmethod
    def _buttons(job: Job, test: str = "") -> list[dict]:
        """`test` "t": the buttons of Settings' test, which change nothing."""
        b = lambda text, verb: {"text": text, "callback_data": f"{test}{verb}:{job.id}"}  # noqa: E731
        if job.state == "ready_for_review":
            return [b("Approve", "a"), b("Reject", "r"), b(f"Snooze {SNOOZE_DAYS} days", "s")]
        return [b("Reject", "r")] if job.state in ("scored", "tailored") else []

    # the bot's loop

    def start(self) -> None:
        if not (self._thread and self._thread.is_alive()):
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="telegram")
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        offset = None
        while not self._stop.is_set():
            if not self.token:
                self._stop.wait(WAIT)
                continue
            try:
                offset = self.poll(offset)
            except (TelegramError, OSError) as e:  # a revoked token, no network: try again later
                log.warning("telegram: %s", e if isinstance(e, TelegramError) else type(e).__name__)
                self._stop.wait(WAIT)

    def poll(self, offset: int | None) -> int | None:
        for u in self._call("getUpdates", {"offset": offset, "timeout": self.POLL,
                                           "allowed_updates": ["message", "callback_query"]}, wait=self.POLL + 10):
            offset = u["update_id"] + 1
            try:
                self.handle(u)
            except Exception:  # noqa: BLE001  one broken update never stops the bot
                log.exception("telegram update not handled")
        return offset

    def handle(self, u: dict) -> None:
        s = self.state()
        if m := u.get("message"):
            chat = m.get("chat", {})
            if not s.get("chat"):
                if chat.get("type") == "private":
                    self._pair(chat["id"], (m.get("text") or "").removeprefix("/start").strip(), s)
            elif chat.get("id") == s["chat"]:
                reply = (m.get("reply_to_message") or {}).get("message_id")
                if reply in self.pending:
                    log.info("telegram: a reply (%s)", self.pending[reply][0])  # the kind only, never the text
                    self._act(lambda: self._reply(self.pending.pop(reply), (m.get("text") or "").strip()))
                else:
                    self._send("I send news about your job search, and take replies to my questions. "
                               "Everything else is in the app on your computer.")
        elif (q := u.get("callback_query")) and s.get("chat") and (q.get("message") or {}).get("chat", {}).get("id") == s["chat"]:
            log.info("telegram: a button (%s)", (q.get("data") or "").partition(":")[0])
            self._call("answerCallbackQuery", {"callback_query_id": q["id"]})
            self._act(lambda: self._button(q.get("data") or ""))

    def _pair(self, chat: int, code: str, s: dict) -> None:
        """The pairing code from a private chat: that chat is the user's. Wrong codes count; at five the code ends."""
        if not code or not s.get("code") or datetime.fromisoformat(s["code_until"]) < datetime.now(timezone.utc):
            return
        if hmac.compare_digest(code.encode(), s["code"].encode()):
            log.info("telegram: paired")
            self.settings.set(STATE, {**s, "chat": chat, "code": None, "code_until": None, "tries": 0})
            self._send("Paired. I will tell you about new matches, questions and problems here. "
                       "I never fill or send an application: that stays with you, in the app.")
        else:
            tries = s.get("tries", 0) + 1
            self.settings.set(STATE, {**s, "tries": tries, **({"code": None} if tries >= TRIES else {})})

    def _button(self, data: str) -> None:
        verb, _, n = data.partition(":")
        if not n.isdigit():
            return
        job = int(n)
        if verb in ("ta", "tr", "ts"):
            self._send(f"Test: the {dict(ta='Approve', tr='Reject', ts='Snooze')[verb]} button works. Nothing was changed.")
        elif verb == "a":
            self.approvals.approve(job, "telegram")
            self._send("Approved: it is ready to fill. The agent fills the form when you start it in the app, "
                       "and you send it yourself.")
        elif verb == "s":
            self.approvals.snooze(job, SNOOZE_DAYS)
            self._send(f"Snoozed: it is back for review in {SNOOZE_DAYS} days.")
        elif verb == "r":
            self.pending[self._send("Why is it not for you? Reply to this message; your reason helps the search.",
                                    force_reply=True)] = ("reject", job)

    def _reply(self, p: tuple, text: str) -> None:
        if p[0] == "test":
            self._send("Test: your reply arrived. Nothing was sent to the agent.")
            return
        if p[0] == "reject":
            self.approvals.reject(p[1], text)
            self._send("Rejected.")
            return
        _, job, i = p
        t = self.jobs.tailorings([job]).get(job)
        if not t or i >= len(t.questions):
            raise ValueError("those questions were replaced; the new ones are in the app")
        answers = self.answers.setdefault(job, {})
        answers[i] = text
        if left := [n for n in range(len(t.questions)) if not answers.get(n)]:
            self._send(f"Thanks. {len(left)} question{'s' if len(left) != 1 else ''} left.")
            return
        self.tailor.start(job, answers=[{"question": q["question"], "answer": answers[n]} for n, q in enumerate(t.questions)])
        self.answers.pop(job)
        self._send("Thanks. New suggestions are on their way; I will tell you when they are ready.")

    def _act(self, action) -> None:
        """Runs what the user asked for; when the app says no, the reason goes back to the chat."""
        try:
            action()
        except (ValueError, Held, NoEngine) as e:
            log.info("telegram: not done (%s)", type(e).__name__)
            self._send(f"Not done: {e}.")

    # Telegram's API

    def _send(self, text: str, buttons: list[dict] | None = None, force_reply: bool = False) -> int:
        params = {"chat_id": self.state()["chat"], "text": text[:4000]}
        if buttons:
            params["reply_markup"] = {"inline_keyboard": [buttons]}
        elif force_reply:
            params["reply_markup"] = {"force_reply": True}
        return self._call("sendMessage", params)["message_id"]

    def _call(self, method: str, params: dict, token: str | None = None, wait: float = 30):
        req = urllib.request.Request(f"{self.api}/bot{token or self.token}/{method}", json.dumps(params).encode(),
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=wait) as r:
                body = json.load(r)
        except urllib.error.HTTPError as e:  # Telegram explains in its JSON body; the URL (with the token) is never kept
            with e:
                try:
                    body = json.load(e)
                except ValueError:
                    body = {"description": f"HTTP {e.code}"}
        if not body.get("ok"):
            raise TelegramError(body.get("description") or "Telegram refused")
        return body["result"]
