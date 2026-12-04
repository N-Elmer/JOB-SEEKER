"""Polite HTTP for job sources (contract 4): at most one request every few seconds per host, robots.txt
respected where it applies, a size cap and a timeout, and a plain User-Agent that says what we are.
Standard library only."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
import urllib.robotparser
from urllib.parse import urlparse

USER_AGENT = "JobSeeker/1 (a personal job-search assistant; few requests a day)"
MAX_BYTES = 20 * 1024 * 1024  # ponytail: a board's whole feed with descriptions; raise if a big board needs it


class FetchError(RuntimeError):
    """The request failed, was refused by robots.txt, or the answer was too large or not JSON."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code  # the HTTP status, when there was one


class Fetcher:
    def __init__(self, interval: float = 3.0, timeout: float = 30, user_agent: str = USER_AGENT):
        self.interval, self.timeout, self.user_agent = interval, timeout, user_agent
        self._next: dict[str, float] = {}  # host: the earliest time of its next request
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._lock = threading.Lock()

    def _wait(self, host: str) -> None:
        """One request per `interval` per host, whatever thread asks."""
        with self._lock:
            now = time.monotonic()
            at = max(now, self._next.get(host, 0))
            self._next[host] = at + self.interval
        time.sleep(max(0, at - now))

    def _raw(self, url: str, body: dict | None = None, extra: dict | None = None) -> bytes:
        """GET, or POST `body` as JSON (a search some boards take only that way; it changes nothing).
        `extra`: headers a source needs (its API answers 500 without them)."""
        self._wait(urlparse(url).netloc)
        headers = {"User-Agent": self.user_agent, "Accept": "application/json, */*", **(extra or {})}
        if body is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as res:
                data = res.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as e:
            e.close()
            raise FetchError(f"{url}: HTTP {e.code}", e.code) from e
        except (urllib.error.URLError, OSError) as e:
            raise FetchError(f"{url}: {getattr(e, 'reason', e)}") from e
        if len(data) > MAX_BYTES:
            raise FetchError(f"{url}: larger than {MAX_BYTES // 1024 // 1024} MB")
        return data

    def allowed(self, url: str) -> bool:
        """robots.txt says this user agent may fetch `url`. No robots.txt (or none readable) allows it."""
        p = urlparse(url)
        root = f"{p.scheme}://{p.netloc}"
        if root not in self._robots:
            parser = urllib.robotparser.RobotFileParser(root + "/robots.txt")
            try:
                parser.parse(self._raw(root + "/robots.txt").decode("utf-8", "replace").splitlines())
            except FetchError as e:
                if e.code in (401, 403):  # as the standard library reads it: nothing is allowed
                    parser.disallow_all = True
                else:
                    parser = None  # ponytail: a 404 or an unreachable robots.txt counts as no rules
            self._robots[root] = parser
        parser = self._robots[root]
        return parser is None or parser.can_fetch(self.user_agent, url)

    def get(self, url: str, robots: bool = True, body: dict | None = None, extra: dict | None = None) -> bytes:
        if robots and not self.allowed(url):
            raise FetchError(f"{url}: robots.txt does not allow it")
        return self._raw(url, body, extra)

    def json(self, url: str, robots: bool = True, body: dict | None = None, extra: dict | None = None):
        try:
            return json.loads(self.get(url, robots, body, extra))
        except ValueError as e:
            raise FetchError(f"{url}: the answer is not JSON") from e
