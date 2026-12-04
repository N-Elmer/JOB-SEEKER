"""The JSON API and the live stream. GET routes only read; every other route changes something and
is reached only with the install token (checked for all requests in JobSeeker, contract 7)."""

from __future__ import annotations

import json
import queue
from dataclasses import asdict
from typing import Callable

import jsonschema
from flask import Blueprint, Response, abort, jsonify, request
from werkzeug.exceptions import HTTPException

from src.agent.harness.harness import Harness
from src.agent.LLM.engine_catalog import KEY as ENGINES_KEY, NoEngine
from src.model.preferences import PREFERENCES, SCHEMA
from src.service.autostart import Autostart
from src.service.event_hub import EventHub

KEEPALIVE = 15  # seconds between comments that keep an idle stream open
SETTINGS = {**SCHEMA, "properties": {**SCHEMA["properties"], "autostart": {"type": "boolean"}}}
NAME = {"type": ["string", "null"], "maxLength": 100}
ENGINE_CHOICE = {"type": "object", "properties": {"engine": {"type": "string", "maxLength": 20}, "model": NAME,
                                                  "effort": NAME},
                 "required": ["engine"], "additionalProperties": False}


class ApiBlueprint:
    def __init__(self, harness: Harness, hub: EventHub, autostart: Autostart, on_change: Callable[[], None] = lambda: None):
        """`on_change` is called after Settings change (the tray shows Pause or Resume)."""
        self.harness, self.hub, self.autostart, self.on_change = harness, hub, autostart, on_change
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
                       budget_left=self.harness.budget_left(), held=self.harness.held())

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

    def save_engine(self):
        """The engine, model and effort for all roles. ponytail: per-role rows join Settings with the
        first role that runs on the saved choice (F6); EngineCatalog.set_choice already takes a role."""
        body = self._valid(ENGINE_CHOICE)
        try:
            self.harness.catalog.set_choice(None, body["engine"], body.get("model"), body.get("effort"))
        except ValueError as e:
            abort(400, str(e))
        return jsonify(saved=True)

    @staticmethod
    def _valid(schema: dict) -> dict:
        body = request.get_json(silent=True)
        try:
            jsonschema.validate(body, schema)
        except jsonschema.ValidationError as e:
            abort(400, f"{'.'.join(map(str, e.absolute_path)) or 'request'}: {e.message}")
        return body
