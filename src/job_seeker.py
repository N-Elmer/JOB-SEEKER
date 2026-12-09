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
import threading
import webbrowser

from flask import Flask, abort, request
from werkzeug.serving import make_server

from src.API.api_blueprint import ApiBlueprint
from src.agent.LLM.engine import ClaudeEngine, CodexEngine
from src.agent.LLM.engine_catalog import EngineCatalog
from src.agent.LLM.ollama_client import OllamaClient
from src.agent.harness.harness import Harness
from src.agent.harness.role import RoleRegistry
from src.database.database import Database
from src.database.paths import ROOT, Paths
from src.database.run_repository import RunRepository
from src.agent.tools.mail.thunderbird import Thunderbird
from src.agent.tools.office import LibreOffice
from src.agent.tools.sources.ats import ATS
from src.agent.tools.sources.boards import BOARDS
from src.agent.tools.sources.careers import CareersFinder, CareersPageSource
from src.agent.tools.sources.fetcher import Fetcher
from src.controller.companies_controller import CompaniesController
from src.controller.console_controller import ConsoleController
from src.controller.inbox_controller import InboxController
from src.controller.review_controller import ReviewController
from src.controller.profile_controller import ProfileController
from src.controller.settings_controller import SettingsController
from src.agent.tools.vector_store import VectorStore
from src.database.company_repository import CompanyRepository
from src.database.job_repository import JobRepository
from src.database.profile_repository import ProfileRepository
from src.database.source_repository import SourceRepository
from src.database.settings_repository import SettingsRepository
from src.service.approvals import Approvals
from src.service.autostart import ICON, Autostart
from src.service.event_hub import EventHub
from src.service.onboarding import MAX_CV_BYTES, Onboarding
from src.service.scheduler import Scheduler
from src.service.tailor import Tailor
from src.service.tray import DesktopNotifier, Tray, claim_name, session_bus
from src.service.intake import JobIntake
from src.service.matcher import Matcher
from src.service.notify import EmailNotifier, Keyring, NotificationCenter
from src.service.telegram import TelegramBot
from src.service.watchlist import Watchlist

HOST = "127.0.0.1"
TOKEN_HEADER = "X-Job-Seeker-Token"
READS = ("GET", "HEAD", "OPTIONS")
BUS_NAME = "local.JobSeeker"  # one running copy per user; a second start opens the page and leaves
log = logging.getLogger("job_seeker")


class JobSeeker:
    def __init__(self, paths: Paths, port: int = 8765, autostart: Autostart | None = None, keyring: Keyring | None = None):
        """`autostart` and `keyring` stand in for the user's real ones in tests."""
        self.paths = paths.create()
        self.port = port
        self.address = f"http://{HOST}:{port}/"
        self.autostart = autostart or Autostart()
        self.db = Database(paths.db).migrate()
        self.settings = SettingsRepository(self.db)
        self.token = self.settings.install_token()
        self.engines = EngineCatalog([ClaudeEngine(), CodexEngine()], self.settings)
        self.hub = EventHub()
        self.harness = Harness(self.engines, RoleRegistry(), RunRepository(self.db), self.settings, self.paths,
                               listener=self.hub.publish)
        self.profiles = ProfileRepository(self.db)
        self.office = LibreOffice()
        self.onboarding = Onboarding(self.harness, self.profiles, self.settings, self.paths, self.office)
        self.ollama = OllamaClient(device=lambda: self.settings.preference("local_ai_device"))
        self.vectors = VectorStore(self.db, self.ollama, lambda: self.settings.preference("embedding_model"))
        self.jobs = JobRepository(self.db)
        # contract 4: every source in the register with its terms; discovery (D4, D6) reads them
        self.fetcher = Fetcher()
        self.sources = {s.name: s(self.fetcher) for s in (*ATS, *BOARDS, CareersPageSource)}
        self.source_register = SourceRepository(self.db)
        self.source_register.sync(self.sources.values())
        self.intake = JobIntake(self.jobs, self.vectors, self.profiles, self.source_register, self.sources)
        self.watchlist = Watchlist(CompanyRepository(self.db), CareersFinder(self.fetcher, self.sources), self.sources,
                                   self.source_register, self.harness, self.profiles, self.settings, self.intake)
        self.matcher = Matcher(self.harness, self.jobs, self.profiles)
        self.tailor = Tailor(self.harness, self.jobs, self.profiles, self.office, self.paths)
        self.approvals = Approvals(self.jobs, self.profiles)
        self.keyring = keyring if keyring is not None else Keyring(str(self.paths.data))
        self.notices = NotificationCenter(self.settings)
        self.telegram = TelegramBot(self.settings, self.keyring, self.approvals, self.tailor, self.jobs)
        self.email = EmailNotifier(self.settings, self.keyring)
        self.notices.add(self.telegram)
        self.notices.add(self.email)
        self.scheduler = Scheduler(self.sources, self.source_register, self.watchlist, self.intake, self.jobs, self.matcher,
                                   self.tailor, self.harness, self.profiles, self.settings, self.notices, self._settings_changed)
        self.app = self._flask()
        self._server = None
        self._tray: Tray | None = None
        self.thunderbird: Thunderbird | None = None

    def _flask(self) -> Flask:
        app = Flask(__name__, template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
        app.config["MAX_CONTENT_LENGTH"] = MAX_CV_BYTES + 1024 * 1024  # the largest request: a CV upload
        app.before_request(self._guard)
        app.register_blueprint(ApiBlueprint(self.harness, self.hub, self.autostart, self.onboarding, self.ollama,
                                            self.source_register, self.watchlist, self.jobs, self.matcher,
                                            self.tailor, self.approvals, self.scheduler, self.telegram, self.email,
                                            self._settings_changed).blueprint)
        app.register_blueprint(ProfileController(self.token, self.profiles).blueprint)
        app.register_blueprint(ConsoleController(self.token, self.settings).blueprint)
        app.register_blueprint(CompaniesController(self.token).blueprint)
        app.register_blueprint(InboxController(self.token).blueprint)
        app.register_blueprint(ReviewController(self.token).blueprint)
        app.register_blueprint(SettingsController(self.token).blueprint)
        return app

    def _guard(self):
        if request.host not in (f"{HOST}:{self.port}", f"localhost:{self.port}"):
            abort(403, "unknown host")
        if request.method not in READS and not hmac.compare_digest(
                request.headers.get(TOKEN_HEADER, ""), self.token):
            abort(403, "missing or wrong token")

    def run(self, minimized: bool = False) -> None:
        """Serve until Quit (tray), Ctrl+C or SIGTERM. With a desktop session: one copy only, the web
        server in a thread and the tray's loop in this one; without one, the web server alone.
        `minimized` (at login) opens no page. ponytail: Werkzeug's threaded server, enough for one
        local user."""
        bus = session_bus()
        if bus and not claim_name(bus, BUS_NAME):
            log.info("Job Seeker is already running at %s", self.address)
            if not minimized:
                webbrowser.open(self.address)
            return
        self._server = make_server(HOST, self.port, self.app, threaded=True)
        (log.info if minimized else print)(f"Job Seeker is running at {self.address}")
        try:
            if bus:
                self.thunderbird = Thunderbird.find()
                self._tray = Tray(bus, self._menu, ICON)
                self.notices.add(DesktopNotifier(bus, ICON, lambda: webbrowser.open(self.address + "inbox")))
                threading.Thread(target=self._server.serve_forever, daemon=True, name="web").start()
                self.scheduler.start()
                self.telegram.start()
                if not minimized:
                    webbrowser.open(self.address)
                self._tray.run()
                self._server.shutdown()
            else:
                self.scheduler.start()
                self.telegram.start()
                self._server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self.scheduler.stop()
            self.telegram.stop()
            for run_id in self.harness.active():  # no CLI outlives the app
                self.harness.cancel(run_id)
            self._server.server_close()

    def _menu(self) -> list:
        """The tray menu, read each time the desktop shows it."""
        paused = self.settings.preference("paused")
        searching = self.scheduler.status["running"]
        items = [("Open Job Seeker", lambda: webbrowser.open(self.address)),
                 ("Searching for jobs…" if searching else "Search for jobs now", None if searching else self.scheduler.search_now),
                 ("Resume background work" if paused else "Pause background work", self._toggle_pause),
                 (None, None),
                 ("Agent console", lambda: webbrowser.open(self.address + "console"))]
        if self.thunderbird:
            items.append(("Open Thunderbird", lambda: threading.Thread(target=self.thunderbird.open_for_user,
                                                                        daemon=True).start()))
        return items + [(None, None), ("Quit", self._tray.quit)]

    def _toggle_pause(self) -> None:
        self.settings.set("paused", not self.settings.preference("paused"))
        self._settings_changed()

    def _settings_changed(self) -> None:
        if self._tray:
            self._tray.refresh()
