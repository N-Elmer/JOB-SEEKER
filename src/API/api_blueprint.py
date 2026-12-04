"""The JSON API and the live stream. GET routes only read; every other route changes something and
is reached only with the install token (checked for all requests in JobSeeker, contract 7)."""

from __future__ import annotations

import json
import queue
from dataclasses import asdict

from flask import Blueprint, Response, abort, jsonify, request
from werkzeug.exceptions import HTTPException

from src.agent.harness.harness import Harness
from src.agent.LLM.engine_catalog import NoEngine
from src.service.event_hub import EventHub

KEEPALIVE = 15  # seconds between comments that keep an idle stream open


class ApiBlueprint:
    def __init__(self, harness: Harness, hub: EventHub):
        self.harness, self.hub = harness, hub
        bp = self.blueprint = Blueprint("api", __name__, url_prefix="/api")
        bp.register_error_handler(HTTPException, lambda e: (jsonify(error=e.description), e.code))
        bp.get("/health")(lambda: jsonify(status="ok"))
        bp.get("/runs")(self.runs)
        bp.get("/runs/<int:run_id>/events")(self.events)
        bp.get("/runs/stream")(self.stream)
        bp.post("/runs/check")(self.check)
        bp.post("/runs/<int:run_id>/cancel")(self.cancel)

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
