"""Notifications (T5): each event goes to every channel the user has set up whose row in the plan's
table takes it: the desktop (tray.py), Telegram (telegram.py) and email (here). Telegram and email
travel through other companies' servers, so the user's private details (Settings) are blanked in
what goes there, and mail content never goes (contract 5). Their credentials live in the system
keyring, never in the database, logs or .env (contract 6)."""

from __future__ import annotations

import logging
import re
import smtplib
import ssl
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from src.database.settings_repository import SettingsRepository
from src.model.profile import now

log = logging.getLogger("job_seeker.notify")

# email per event kind (the plan's table): "now", "digest" (one mail a day) or absent (never by email)
EMAIL = {"matches": "digest", "snoozed": "digest"}
BLANK = "[private]"


def ago(stamp: str | None) -> timedelta:
    return datetime.now(timezone.utc) - datetime.fromisoformat(stamp) if stamp else timedelta.max


@dataclass(frozen=True)
class Note:
    title: str
    body: str
    kind: str = "info"  # matches, snoozed, question, failed, info
    jobs: tuple = ()  # the Jobs it is about: Telegram adds buttons to act on each
    questions: tuple = ()  # the agent's questions about jobs[0]: Telegram takes the replies
    test: bool = False  # from Settings' test: buttons and replies only say they work


class Notifier(ABC):
    """A channel. Desktop, Telegram and email are the implementations."""
    remote = False  # True: the note leaves this computer, private details are blanked first

    def ready(self) -> bool:
        return True

    @abstractmethod
    def send(self, note: Note) -> None: ...

    def tick(self, now: bool = False) -> None:
        """Called by the scheduler's clock each minute (the email digest); `now` sends what waits at once."""


class NotificationCenter:
    def __init__(self, settings: SettingsRepository):
        self.settings, self.notifiers = settings, []

    def add(self, notifier: Notifier) -> None:
        self.notifiers.append(notifier)

    def notify(self, title: str, body: str, kind: str = "info", jobs=(), questions=(), test: bool = False) -> None:
        note = Note(title, body, kind, tuple(jobs), tuple(questions), test)
        for n in self.notifiers:
            try:
                if n.ready():
                    n.send(self.blank(note) if n.remote else note)
            except Exception as e:  # noqa: BLE001  one broken channel never stops the others
                log.warning("%s: not sent (%s)", type(n).__name__, type(e).__name__)

    def tick(self, now: bool = False) -> None:
        for n in self.notifiers:
            try:
                if n.ready():
                    n.tick(now)
            except Exception as e:  # noqa: BLE001
                log.warning("%s: not sent (%s)", type(n).__name__, type(e).__name__)

    def test(self, jobs: list) -> None:
        """One note of each kind, as Settings' test: on real jobs, but their buttons change nothing."""
        t = dict(test=True)
        self.notify("Test 1 of 4: new matches", "This is how new matches arrive. The buttons below only say "
                    "they work; nothing is changed.", kind="matches", jobs=jobs[:2], **t)
        self.notify("Test 2 of 4: snoozed jobs back", "This is how a snoozed job comes back for review.", kind="snoozed", **t)
        if jobs:
            self.notify("Test 3 of 4: a question from the agent", "Reply to the question to try it; nothing goes to the agent.",
                        kind="question", jobs=jobs[:1], questions=["Test question: what should the agent know about you?"], **t)
        self.notify("Test 4 of 4: a problem", "This is how a failed search or a used-up budget is told. "
                    "Email gets only the first two, in its daily digest, sent now for this test.", kind="failed", **t)
        self.tick(now=True)

    def blank(self, note: Note) -> Note:
        """The note with each private detail replaced by [private], capitals ignored, longest first."""
        terms = sorted(self.settings.preference("private_terms"), key=len, reverse=True)
        if not terms:
            return note
        pattern = re.compile("|".join(map(re.escape, terms)), re.IGNORECASE)
        b = lambda s: pattern.sub(BLANK, s) if s else s  # noqa: E731
        return replace(note, title=b(note.title), body=b(note.body), questions=tuple(map(b, note.questions)),
                       jobs=tuple(replace(j, title=b(j.title), company=b(j.company), location=b(j.location))
                                  for j in note.jobs))


class Keyring:
    """Secrets in the system keyring: GNOME Keyring through Secret Service (libsecret), over the same
    GTK bindings as the tray, so no new dependency. `scope` (the data folder) keeps two installs apart."""

    def __init__(self, scope: str):
        self.scope = scope

    def _call(self, name: str, key: str, *args):
        """libsecret's `password_<name>_sync`; a missing or locked keyring is an OSError the caller reports."""
        try:
            import gi
            gi.require_version("Secret", "1")
            from gi.repository import Secret
            schema = Secret.Schema.new("local.JobSeeker", Secret.SchemaFlags.NONE,
                                       {"key": Secret.SchemaAttributeType.STRING, "scope": Secret.SchemaAttributeType.STRING})
            attrs = {"key": key, "scope": self.scope}
            if name == "store":
                return Secret.password_store_sync(schema, attrs, Secret.COLLECTION_DEFAULT, f"Job Seeker: {key}", *args, None)
            return getattr(Secret, f"password_{name}_sync")(schema, attrs, None)
        except Exception as e:  # noqa: BLE001  no gi, no libsecret, GLib.Error from the service
            raise OSError(f"the system keyring is not available ({type(e).__name__})") from e

    def get(self, key: str) -> str | None:
        return self._call("lookup", key)

    def set(self, key: str, value: str) -> None:
        self._call("store", key, value)

    def delete(self, key: str) -> None:
        self._call("clear", key)


class EmailNotifier(Notifier):
    """Mail to the user's own address through their provider's SMTP server with an app password
    (decided 2026-11-30). TLS always: port 465 directly, any other port through STARTTLS."""
    remote = True
    KEY, ACCOUNT, DIGEST, SENT = "smtp_password", "email", "email_digest", "email_digest_sent"
    SSL, PLAIN = smtplib.SMTP_SSL, smtplib.SMTP  # tests put a fake server here

    def __init__(self, settings: SettingsRepository, keyring: Keyring):
        self.settings, self.keyring = settings, keyring

    def account(self) -> dict | None:
        return self.settings.get(self.ACCOUNT)

    def ready(self) -> bool:
        return bool(self.account())

    def send(self, note: Note) -> None:
        mode = EMAIL.get(note.kind)
        if mode == "now":
            self._mail(note.title, note.body)
        elif mode == "digest":  # ponytail: the newest 100 lines, enough for a day
            self.settings.set(self.DIGEST, (self.settings.get(self.DIGEST) or [])[-99:] + [f"{note.title}. {note.body}"])

    def tick(self, now: bool = False) -> None:
        lines = self.settings.get(self.DIGEST) or []
        if lines and (now or ago(self.settings.get(self.SENT)) >= timedelta(days=1)):
            self._mail("your day", "\n".join(f"- {line}" for line in lines))
            self.settings.set(self.DIGEST, [])
            self.settings.set(self.SENT, now())

    def save(self, account: dict, password: str | None) -> None:
        """Checks the account with a test mail, then keeps it (the password in the keyring)."""
        password = password or self.keyring.get(self.KEY)
        if not password:
            raise ValueError("the app password is missing")
        self._mail("test", "Job Seeker can send you mail. You will get a daily digest of new matches.",
                   account, password)
        self.keyring.set(self.KEY, password)
        self.settings.set(self.ACCOUNT, account)

    def remove(self) -> None:
        self.keyring.delete(self.KEY)
        self.settings.set(self.ACCOUNT, None)
        self.settings.set(self.DIGEST, [])

    def _mail(self, subject: str, body: str, account: dict | None = None, password: str | None = None) -> None:
        a, password = account or self.account(), password or self.keyring.get(self.KEY)
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = a["user"], a["to"], f"Job Seeker: {subject}"
        msg.set_content(f"{body}\n\nOpen Job Seeker on your computer to act on it.\n")
        tls = ssl.create_default_context()
        if a["port"] == 465:
            server = self.SSL(a["host"], a["port"], context=tls, timeout=30)
        else:
            server = self.PLAIN(a["host"], a["port"], timeout=30)
            server.starttls(context=tls)
        with server:
            server.login(a["user"], password)
            server.send_message(msg)
