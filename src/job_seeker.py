"""JobSeeker: the composition root. It builds each service once and passes it through constructors
(contract 1); services, controllers and the tray join it with their tasks.

Contract 7, enforced here for every request: the server binds 127.0.0.1 only, a request whose Host
is not the app's own is refused (so a website cannot reach the app through DNS rebinding), and every
request that is not a read (GET, HEAD, OPTIONS) must carry the per-install token in the
X-Job-Seeker-Token header, which only the app's own pages are given. GET routes never change state.
"""

from __future__ import annotations

import hmac
import logging

from flask import Flask, abort, request
from werkzeug.serving import make_server

from src.API.api_blueprint import ApiBlueprint
from src.agent.LLM.engine import ClaudeEngine, CodexEngine
from src.agent.LLM.engine_catalog import EngineCatalog
from src.agent.harness.harness import Harness
from src.agent.harness.role import RoleRegistry
from src.database.database import Database
from src.database.paths import ROOT, Paths
from src.database.run_repository import RunRepository
from src.controller.console_controller import ConsoleController
from src.database.settings_repository import SettingsRepository
from src.service.event_hub import EventHub

HOST = "127.0.0.1"
TOKEN_HEADER = "X-Job-Seeker-Token"
READS = ("GET", "HEAD", "OPTIONS")
log = logging.getLogger("job_seeker")


class JobSeeker:
    def __init__(self, paths: Paths, port: int = 8765):
        self.paths = paths.create()
        self.port = port
        self.db = Database(paths.db).migrate()
        self.settings = SettingsRepository(self.db)
        self.token = self.settings.install_token()
        self.engines = EngineCatalog([ClaudeEngine(), CodexEngine()], self.settings)
        self.hub = EventHub()
        self.harness = Harness(self.engines, RoleRegistry(), RunRepository(self.db), self.settings, self.paths,
                               listener=self.hub.publish)
        self.app = self._flask()
        self._server = None

    def _flask(self) -> Flask:
        app = Flask(__name__, template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
        app.before_request(self._guard)
        app.register_blueprint(ApiBlueprint(self.harness, self.hub).blueprint)
        app.register_blueprint(ConsoleController(self.token).blueprint)
        return app

    def _guard(self):
        if request.host not in (f"{HOST}:{self.port}", f"localhost:{self.port}"):
            abort(403, "unknown host")
        if request.method not in READS and not hmac.compare_digest(
                request.headers.get(TOKEN_HEADER, ""), self.token):
            abort(403, "missing or wrong token")

    def run(self, minimized: bool = False) -> None:
        """Serve until stopped. ponytail: Werkzeug's threaded server, enough for one local user."""
        self._server = make_server(HOST, self.port, self.app, threaded=True)
        address = f"http://{HOST}:{self.port}/"
        (log.info if minimized else print)(f"Job Seeker is running at {address}")
        try:
            self._server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self._server.server_close()

    def stop(self) -> None:
        """Called from another thread (the tray's Quit, F5)."""
        if self._server:
            self._server.shutdown()
