"""The JSON API and the live stream. GET routes only read; every other route changes something and
is reached only with the install token (checked for all requests in JobSeeker, contract 7)."""

from __future__ import annotations

import json
import queue
import smtplib
from dataclasses import asdict
from pathlib import Path
from typing import Callable

import jsonschema
from flask import Blueprint, Response, abort, jsonify, request, send_file
from werkzeug.exceptions import HTTPException

from src.agent.harness.harness import Harness
from src.agent.LLM.ollama_client import OllamaClient
from src.database.job_repository import JobRepository
from src.database.source_repository import SourceRepository
from src.agent.LLM.engine_catalog import KEY as ENGINES_KEY, NoEngine
from src.agent.tools.office import missing_fonts
from src.model.cv_document import CvDocument
from src.model.preferences import PREFERENCES, SCHEMA
from src.model.profile import SENSITIVE
from src.service.approvals import ApprovalError, Approvals
from src.service.autostart import Autostart
from src.service.event_hub import EventHub
from src.service.onboarding import Onboarding, OnboardingError
from src.service.matcher import Matcher, MatchError
from src.service.notify import EmailNotifier
from src.service.scheduler import Scheduler
from src.service.telegram import TelegramBot, TelegramError
from src.service.tailor import Tailor, TailorError
from src.service.watchlist import Watchlist, WatchlistError

KEEPALIVE = 15  # seconds between comments that keep an idle stream open
SETTINGS = {**SCHEMA, "properties": {**SCHEMA["properties"], "autostart": {"type": "boolean"}}}
NAME = {"type": ["string", "null"], "maxLength": 100}
ENGINE_CHOICE = {"type": "object", "properties": {"role": NAME, "engine": NAME, "model": NAME, "effort": NAME},
                 "required": ["engine"], "additionalProperties": False}
TEXT = lambda n: {"type": "string", "maxLength": n}  # noqa: E731
OPT = lambda n: {"type": ["string", "null"], "maxLength": n}  # noqa: E731
WORDS = {"type": "array", "maxItems": 20, "items": TEXT(120)}


def _obj(props: dict, optional: tuple = ()) -> dict:
    return {"type": "object", "properties": props, "required": [k for k in props if k not in optional],
            "additionalProperties": False}


ANSWERS = _obj({"answers": {"type": "array", "minItems": 1, "maxItems": 5, "items": _obj(
    {"question": TEXT(300), "answer": TEXT(2000)})}})
N = {"type": "integer", "minimum": 0}
CHOICE = _obj({"accept": {"type": "array", "maxItems": 60, "items": N},
               "wording": {"type": "array", "maxItems": 60, "items": _obj({"n": N, "text": TEXT(2000)})}}, ("wording",))
CONFIRM = _obj({"confirm": {"type": "array", "maxItems": 60, "items": N}})
REJECT = _obj({"reason": TEXT(500)})
SNOOZE = _obj({"days": {"type": "integer", "minimum": 1, "maximum": 30}})
BOT = _obj({"token": {"type": "string", "pattern": "^[0-9]{5,15}:[A-Za-z0-9_-]{30,60}$"}}, ("token",))
MAIL = _obj({"host": {"type": "string", "pattern": "^[A-Za-z0-9.-]{3,200}$"},
             "port": {"type": "integer", "enum": [465, 587, 25, 2525]},
             "user": {"type": "string", "pattern": "^[^@\\s]{1,100}@[^@\\s]{1,150}$"},
             "to": {"type": "string", "pattern": "^[^@\\s]{1,100}@[^@\\s]{1,150}$"},
             "password": {"type": "string", "minLength": 4, "maxLength": 200}}, ("password",))
REPLIES = _obj({"replies": {"type": "array", "maxItems": 10, "items": _obj(
    {"key": TEXT(60), "question": TEXT(300), "answer": TEXT(2000)})}})
PROFILE = _obj({
    "profile": _obj({"name": OPT(120), "email": OPT(200), "phone": OPT(60), "links": WORDS, "summary": OPT(2000)}),
    "searches": {"type": "array", "maxItems": 10, "items": _obj({
        "titles": {**WORDS, "minItems": 1}, "keywords": WORDS, "locations": WORDS, "remote": {"type": "boolean"},
        "salary_min": {"type": ["integer", "null"], "minimum": 0}, "min_score": {"type": ["integer", "null"],
        "minimum": 0, "maximum": 100}, "active": {"type": "boolean"}}, optional=("min_score", "active"))},
    "answers": {"type": "array", "maxItems": 100, "items": _obj({
        "key": {"type": "string", "pattern": "^[a-z0-9_]{1,60}$"}, "question": {**TEXT(300), "minLength": 1},
        "answer": {**TEXT(2000), "minLength": 1}, "approved": {"type": "boolean"}})},
})

FILES = ("cv.pdf", "cv.docx", "letter.pdf", "letter.docx")  # a tailoring's files (T2)

class ApiBlueprint:
    def __init__(self, harness: Harness, hub: EventHub, autostart: Autostart, onboarding: Onboarding,
                 ollama: OllamaClient, sources: SourceRepository, watchlist: Watchlist, jobs: JobRepository,
                 matcher: Matcher, tailor: Tailor, approvals: Approvals, scheduler: Scheduler, telegram: TelegramBot,
                 email: EmailNotifier, on_change: Callable[[], None] = lambda: None):
        """`on_change` is called after Settings change (the tray shows Pause or Resume)."""
        self.harness, self.hub, self.autostart, self.on_change = harness, hub, autostart, on_change
        self.onboarding, self.ollama, self.sources, self.watchlist, self.jobs = onboarding, ollama, sources, watchlist, jobs
        self.matcher, self.tailor, self.approvals, self.scheduler = matcher, tailor, approvals, scheduler
        self.telegram, self.email = telegram, email
        bp = self.blueprint = Blueprint("api", __name__, url_prefix="/api")
        bp.register_error_handler(HTTPException, lambda e: (jsonify(error=e.description), e.code))
        bp.get("/health")(lambda: jsonify(status="ok"))
        bp.get("/runs")(self.runs)
        bp.get("/runs/<int:run_id>/events")(self.events)
        bp.get("/runs/stream")(self.stream)
        bp.post("/runs/check")(self.check)
        bp.post("/runs/<int:run_id>/cancel")(self.cancel)
        bp.get("/settings")(self.settings)
        bp.post("/settings")(self.save_settings)
        bp.post("/settings/engine")(self.save_engine)
        bp.post("/sources")(self.switch_source)
        bp.get("/profile")(self.profile)
        bp.post("/profile")(self.save_profile)
        bp.post("/profile/cv")(self.upload_cv)
        bp.post("/profile/letter")(self.upload_letter)
        bp.post("/profile/ask")(self.ask)
        bp.get("/companies")(self.companies)
        bp.post("/companies")(self.add_company)
        bp.post("/companies/<int:company_id>/feed")(self.use_feed)
        bp.post("/companies/<int:company_id>/check")(self.check_company)
        bp.delete("/companies/<int:company_id>")(self.remove_company)
        bp.get("/companies/suggestions")(self.suggestions)
        bp.get("/jobs")(self.job_list)
        bp.post("/jobs/match")(self.match)
        bp.post("/jobs/<int:job_id>/tailor")(self.tailor_job)
        bp.post("/jobs/<int:job_id>/answers")(self.answer_tailor)
        bp.post("/jobs/<int:job_id>/build")(self.build_tailored)
        bp.get("/jobs/<int:job_id>")(self.job_detail)
        bp.post("/jobs/<int:job_id>/confirm")(self.confirm_changes)
        bp.post("/jobs/<int:job_id>/reject")(self.reject_job)
        bp.post("/jobs/<int:job_id>/snooze")(self.snooze_job)
        bp.post("/jobs/<int:job_id>/approve")(self.approve_job)
        bp.get("/jobs/<int:job_id>/files/<name>")(self.job_file)
        bp.get("/notify")(self.notify_state)
        bp.post("/notify/telegram")(self.connect_telegram)
        bp.delete("/notify/telegram")(self.disconnect_telegram)
        bp.post("/notify/email")(self.save_email)
        bp.delete("/notify/email")(self.remove_email)
        bp.post("/notify/test")(self.test_notify)
        bp.get("/search")(self.search_state)
        bp.post("/search")(self.search)
        bp.post("/companies/suggest")(self.suggest)
        bp.post("/companies/suggestions/add")(self.add_suggestion)
        bp.post("/companies/suggestions/dismiss")(self.dismiss_suggestion)

    def runs(self):
        active = set(self.harness.active())
        return jsonify([dict(asdict(r), live=r.id in active) for r in self.harness.runs.recent()])

    def events(self, run_id: int):
        try:
            return jsonify(self.harness.replay(run_id))
        except KeyError:
            abort(404)

    def stream(self):
        """Server-sent events: every run's start, events and end, as they happen."""
        q = self.hub.subscribe()

        def feed():
            try:
                yield "retry: 3000\n\n"
                while True:
                    try:
                        item = q.get(timeout=KEEPALIVE)
                    except queue.Empty:
                        yield ": keepalive\n\n"
                        continue
                    yield f"data: {json.dumps(item)}\n\n"
            finally:
                self.hub.unsubscribe(q)

        return Response(feed(), mimetype="text/event-stream", headers={"Cache-Control": "no-store"})

    def check(self):
        """Start the check role on one engine (Settings and the console's test buttons)."""
        engine = (request.get_json(silent=True) or {}).get("engine")
        if engine not in self.harness.catalog.engines:
            abort(400, "unknown engine")
        try:
            return jsonify(run=self.harness.start("check", "", engine=engine)), 202
        except NoEngine as e:
            abort(409, str(e))

    def cancel(self, run_id: int):
        return jsonify(cancelled=self.harness.cancel(run_id))

    def settings(self):
        s = self.harness.settings
        return jsonify(preferences={k: s.preference(k) for k in PREFERENCES}, autostart=self.autostart.enabled(),
                       engines=self.harness.catalog.describe(), engine=s.get(ENGINES_KEY, {}).get("all"),
                       roles={r: s.get(ENGINES_KEY, {}).get("roles", {}).get(r) for r in self._roles()},
                       budget_left=self.harness.budget_left(), held=self.harness.held(), ollama=self.ollama.status(),
                       sources=self.sources.all())

    def save_settings(self):
        """Any of the preferences, and autostart; all checked before anything is saved."""
        body = self._valid(SETTINGS)
        for key, value in body.items():
            if key == "autostart":
                self.autostart.set(value)
            else:
                self.harness.settings.set(key, value)
        self.on_change()
        return jsonify(saved=sorted(body))

    def switch_source(self):
        """A source on or off (contract 4: the register lists every source with its terms)."""
        body = self._valid(_obj({"name": TEXT(40), "enabled": {"type": "boolean"}}))
        if not self.sources.set_enabled(body["name"], body["enabled"]):
            abort(400, f"no source {body['name']!r}")
        return jsonify(saved=True)

    def _roles(self) -> list[str]:
        """The roles that run on the saved choice (the check role is always told its engine)."""
        return [r for r in self.harness.roles.roles if r != "check"]

    def save_engine(self):
        """The engine, model and effort for all roles (role null), or one role's own (engine null:
        the role follows the choice for all roles again)."""
        body = self._valid(ENGINE_CHOICE)
        role = body.get("role")
        if role is not None and role not in self._roles():
            abort(400, f"no role {role!r}")
        if role is None and body["engine"] is None:
            abort(400, "choose an engine for all roles")
        try:
            self.harness.catalog.set_choice(role, body["engine"], body.get("model"), body.get("effort"))
        except ValueError as e:
            abort(400, str(e))
        return jsonify(saved=True)

    def profile(self):
        cv, letter = self.onboarding.profiles.cv(), self.onboarding.paths.letter_sample
        p = self.onboarding.profiles
        fonts = lambda f: missing_fonts(CvDocument(f).fonts()) if f and Path(f).exists() else {}  # noqa: E731
        return jsonify(cv={"uploaded": bool(cv["docx"]), "from_pdf": bool(cv["pdf"]), "paragraphs": len(cv["paragraphs"]),
                           "missing_fonts": fonts(cv["docx"])},
                       letter={"uploaded": letter.exists(), "missing_fonts": fonts(letter)},
                       profile=asdict(p.profile()), searches=[asdict(s) for s in p.searches()],
                       answers=[dict(asdict(a), usable=a.usable) for a in p.answers()],
                       onboarding={**(s := self.onboarding.state()), "live": s["run"] in self.harness.active()},
                       sensitive=list(SENSITIVE))

    def upload_cv(self):
        file = request.files.get("cv")
        if file is None:
            abort(400, "send the CV as the form field cv")
        try:
            return jsonify(self.onboarding.upload(file.filename, file.read()))
        except OnboardingError as e:
            abort(400, str(e))

    def upload_letter(self):
        file = request.files.get("letter")
        if file is None:
            abort(400, "send the letter as the form field letter")
        try:
            return jsonify(self.onboarding.upload_letter(file.filename, file.read()))
        except OnboardingError as e:
            abort(400, str(e))

    def ask(self):
        try:
            return jsonify(run=self.onboarding.ask(self._valid(REPLIES)["replies"])), 202
        except OnboardingError as e:
            abort(409, str(e))
        except NoEngine as e:
            abort(409, str(e))

    def save_profile(self):
        body = self._valid(PROFILE)
        try:
            self.onboarding.save(body["profile"], body["searches"], body["answers"])
        except OnboardingError as e:
            abort(400, str(e))
        return jsonify(saved=True)

    def companies(self):
        return jsonify(self.watchlist.all())

    def add_company(self):
        """A company to watch: its name, and its website or careers page if the user has one."""
        body = self._valid(_obj({"name": {**TEXT(120), "minLength": 1}, "url": OPT(2000)}, optional=("url",)))
        try:
            return jsonify(self.watchlist.add(body["name"], body.get("url"))), 201
        except WatchlistError as e:
            abort(409, str(e))

    def use_feed(self, company_id: int):
        """The board the user picked from the candidates, or a careers page address."""
        body = self._valid(_obj({"ats": OPT(40), "board": OPT(100), "careers_url": OPT(2000)},
                                optional=("ats", "board", "careers_url")))
        try:
            return jsonify(asdict(self.watchlist.use(company_id, body.get("ats"), body.get("board"),
                                                     body.get("careers_url"))))
        except WatchlistError as e:
            abort(400, str(e))

    def check_company(self, company_id: int):
        try:
            check = self.watchlist.check(company_id)
        except WatchlistError as e:
            abort(409, str(e))
        except NoEngine as e:
            abort(409, str(e))
        return jsonify(check), 202 if check.get("live") else 200

    def remove_company(self, company_id: int):
        if not self.watchlist.remove(company_id):
            abort(404)
        return jsonify(removed=True)

    def job_list(self):
        """Stored jobs, newest first (?state=discovered|filtered_out|scored|..., ?limit=n up to 1000),
        each with its match when scored and its source's credit (contract 4), the count in each state,
        its latest tailoring (T2), and the matcher's and tailor's state. The Inbox (D6) reads these."""
        limit = min(max(request.args.get("limit", 200, type=int), 1), 1000)
        self.approvals.sweep()  # a job whose approval no longer holds shows as ready for review
        jobs = self.jobs.recent(request.args.get("state"), limit)
        matches, tailorings = self.jobs.matches([j.id for j in jobs]), self.jobs.tailorings([j.id for j in jobs])
        sources = {r["id"]: {k: r[k] for k in ("name", "label", "attribution", "terms_url")} for r in self.sources.all()}
        tailored = {i: {k: v for k, v in asdict(t).items() if k != "folder"} for i, t in tailorings.items()}
        return jsonify(counts=self.jobs.counts(), matching=self.matcher.state(), tailoring=self.tailor.state(),
                       jobs=[dict(asdict(j), match=asdict(matches[j.id]) if j.id in matches else None,
                                  tailoring=tailored.get(j.id), source=sources.get(j.source_id)) for j in jobs])

    def tailor_job(self, job_id: int):
        """Suggestions and questions for a scored job (T2); nothing is changed until the user chooses."""
        try:
            return jsonify(run=self.tailor.start(job_id)), 202
        except (TailorError, NoEngine) as e:
            abort(409, str(e))

    def answer_tailor(self, job_id: int):
        """The user's answers to the tailor role's questions: a new round of suggestions."""
        try:
            return jsonify(run=self.tailor.start(job_id, answers=self._valid(ANSWERS)["answers"])), 202
        except (TailorError, NoEngine) as e:
            abort(409, str(e))

    def build_tailored(self, job_id: int):
        """Make the CV and letter with the suggestions the user accepted, and only those."""
        try:
            body = self._valid(CHOICE)
            t = self.tailor.build(job_id, body["accept"], {w["n"]: w["text"] for w in body.get("wording", [])})
        except TailorError as e:
            abort(409, str(e))
        return jsonify(accepted=t.accepted, fit=t.fit)

    def job_detail(self, job_id: int):
        """One job for the review page (T3): the posting, its match, its latest tailoring with the
        flagged changes still to confirm, its source's credit and the user's decisions on it."""
        approval = self.approvals.current(job_id)  # voids one that no longer holds, first
        job = self._job(job_id)
        t = self.jobs.tailorings([job_id]).get(job_id)
        source = next((r for r in self.sources.all() if r["id"] == job.source_id), None)
        return jsonify(dict(asdict(job), match=asdict(m) if (m := self.jobs.matches([job_id]).get(job_id)) else None,
                            tailoring=dict({k: v for k, v in asdict(t).items() if k != "folder"},
                                           unconfirmed=t.unconfirmed(),
                                           files=[n for n in FILES if (Path(t.folder) / n).exists()]) if t else None,
                            source={k: source[k] for k in ("name", "label", "attribution", "terms_url")} if source else None,
                            decisions=self.jobs.decisions(job_id), tailor=self.tailor.state(),
                            approval={k: getattr(approval, k) for k in ("approved_at", "channel", "token")}
                            if approval else None))

    def approve_job(self, job_id: int):
        """The user's yes to this job's files and approved answers (T4); from the app, so channel app."""
        try:
            a = self.approvals.approve(job_id, "app")
        except ApprovalError as e:
            abort(409, str(e))
        return jsonify(approved_at=a.approved_at, state="ready_to_fill")

    def confirm_changes(self, job_id: int):
        """The flagged changes the user confirms are true; each one left unconfirmed blocks approval."""
        try:
            t = self.tailor.confirm(job_id, self._valid(CONFIRM)["confirm"])
        except TailorError as e:
            abort(409, str(e))
        return jsonify(confirmed=t.confirmed, unconfirmed=t.unconfirmed())

    def reject_job(self, job_id: int):
        """Not for the user; the reason is kept for learning (T6)."""
        self._job(job_id)
        try:
            return jsonify(state=self.approvals.reject(job_id, self._valid(REJECT)["reason"]).state)
        except ValueError as e:
            abort(409, str(e))

    def snooze_job(self, job_id: int):
        """Back for review after some days (the scheduler wakes it and says so)."""
        self._job(job_id)
        try:
            job = self.approvals.snooze(job_id, self._valid(SNOOZE)["days"])
        except ValueError as e:
            abort(409, str(e))
        return jsonify(state=job.state, until=job.snooze_until)

    def _job(self, job_id: int):
        job = next(iter(self.jobs.get([job_id])), None)
        if job is None:
            abort(404)
        return job

    def job_file(self, job_id: int, name: str):
        """The tailored CV or letter, as PDF (shown) or Word (downloaded)."""
        t = self.jobs.tailorings([job_id]).get(job_id)
        if t is None or name not in FILES or not (Path(t.folder) / name).exists():
            abort(404)
        return send_file(Path(t.folder) / name, as_attachment=name.endswith(".docx"))

    def notify_state(self):
        """The Telegram bot and the email account (T5); never a token or password."""
        return jsonify(telegram=self.telegram.describe(), email=self.email.account())

    def connect_telegram(self):
        """The bot's token (checked with Telegram, kept in the keyring), or a new pairing code."""
        try:
            return jsonify(self.telegram.connect(self._valid(BOT).get("token")))
        except (TelegramError, OSError) as e:
            abort(409, f"Telegram did not answer: {e if isinstance(e, TelegramError) else type(e).__name__}")

    def disconnect_telegram(self):
        self.telegram.disconnect()
        return jsonify(telegram=self.telegram.describe())

    def save_email(self):
        """The SMTP account: a test mail first, then kept (the app password in the keyring)."""
        body = self._valid(MAIL)
        try:
            self.email.save({k: body[k] for k in ("host", "port", "user", "to")}, body.get("password"))
        except (ValueError, OSError, smtplib.SMTPException) as e:  # SMTPException: the server's own words
            abort(409, f"The test mail was not sent: {e}")
        return jsonify(email=self.email.account())

    def test_notify(self):
        """One notification of each kind to every channel set up, on the newest jobs worth a look."""
        jobs = [j for state in ("ready_for_review", "tailored", "scored") for j in self.jobs.recent(state, 2)][:2]
        self.scheduler.notices.test(jobs)
        return jsonify(sent=True, telegram=self.telegram.ready(), email=self.email.ready())

    def remove_email(self):
        self.email.remove()
        return jsonify(email=None)

    def search_state(self):
        return jsonify(self.scheduler.state())

    def search(self):
        """A search round now (the Inbox's Search now): sources, intake, then matching."""
        if not self.scheduler.search_now():
            abort(409, "a search is running already")
        return jsonify(started=True), 202

    def match(self):
        """Score the next few kept jobs with the match role."""
        try:
            return jsonify(run=self.matcher.start()), 202
        except MatchError as e:
            abort(409, str(e))
        except NoEngine as e:
            abort(409, str(e))

    def suggestions(self):
        return jsonify(self.watchlist.suggestions())

    def suggest(self):
        """Start the suggest role on the user's searches."""
        try:
            return jsonify(run=self.watchlist.suggest()), 202
        except WatchlistError as e:
            abort(409, str(e))
        except NoEngine as e:
            abort(409, str(e))

    def add_suggestion(self):
        try:
            return jsonify(asdict(self.watchlist.add_suggestion(self._valid(_obj({"name": TEXT(120)}))["name"]))), 201
        except WatchlistError as e:
            abort(409, str(e))

    def dismiss_suggestion(self):
        try:
            self.watchlist.dismiss_suggestion(self._valid(_obj({"name": TEXT(120)}))["name"])
        except WatchlistError as e:
            abort(409, str(e))
        return jsonify(dismissed=True)

    @staticmethod
    def _valid(schema: dict) -> dict:
        body = request.get_json(silent=True)
        try:
            jsonschema.validate(body, schema)
        except jsonschema.ValidationError as e:
            abort(400, f"{'.'.join(map(str, e.absolute_path)) or 'request'}: {e.message}")
        return body
