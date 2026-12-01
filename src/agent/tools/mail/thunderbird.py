"""Thunderbird, the process: is the user's Thunderbird running, and if not, run it headless for a mail
check and quit it cleanly afterwards (plan S5b).

Running means holding the POSIX lock on the profile's `.parentlock`; it is queried with F_GETLK and
never taken (the `lock` symlink stays behind after a clean exit, so it proves nothing). A
Thunderbird the app starts gets a Marionette remote-control port on 127.0.0.1 for the length of the
check, so it can be asked to quit cleanly: SIGTERM kills it uncleanly, and a VS Code terminal may
not signal the snap at all. The app never quits a Thunderbird it did not start and never writes
Thunderbird's own files or settings. Standard library only.
"""

from __future__ import annotations

import configparser
import contextlib
import fcntl
import json
import os
import socket
import struct
import subprocess
import time
from pathlib import Path

PROFILE_ROOTS = (Path.home() / "snap/thunderbird/common/.thunderbird", Path.home() / ".thunderbird")
# ponytail: Marionette's default port, refused when busy; another port would need a pref written into
# the user's profile, which the app never does
MARIONETTE_PORT = 2828


class ThunderbirdBusy(RuntimeError):
    """A mail check cannot start Thunderbird now (port taken, or it would not start)."""


class _Marionette:
    """The smallest Marionette client: length-prefixed JSON over a local socket."""

    def __init__(self, port: int, timeout: float = 30):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.ids = 0
        self._read()  # the server's hello

    def _read(self):
        size = b""
        while not size.endswith(b":"):
            chunk = self.sock.recv(1)
            if not chunk:
                raise ConnectionError("Marionette closed the connection")
            size += chunk
        need, data = int(size[:-1]), b""
        while len(data) < need:
            data += self.sock.recv(need - len(data))
        return json.loads(data)

    def call(self, name: str, params: dict | None = None):
        self.ids += 1
        body = json.dumps([0, self.ids, name, params or {}]).encode()
        self.sock.sendall(str(len(body)).encode() + b":" + body)
        _, _, error, result = self._read()
        if error:
            raise RuntimeError(f"{name}: {error}")
        return result

    def quit(self):
        try:
            self.call("WebDriver:NewSession", {"capabilities": {}})
            return self.call("Marionette:Quit", {"flags": ["eAttemptQuit"]})
        finally:
            self.sock.close()


def _port_open(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


class Thunderbird:
    """The user's Thunderbird, seen from the app: a profile folder and, at most, one headless
    instance the app started for a mail check."""

    def __init__(self, profile: Path, command: tuple[str, ...] = ("thunderbird",), port: int = MARIONETTE_PORT,
                 min_wait: float = 30, quiet: float = 20, max_wait: float = 300):
        self.profile = Path(profile)
        self.command = tuple(command)
        self.port = port
        # tuning knobs: give Thunderbird time to log in, then wait until its mail files stop changing
        self.min_wait, self.quiet, self.max_wait = min_wait, quiet, max_wait
        self._proc: subprocess.Popen | None = None  # the headless instance of a mail check
        self._opened: list[subprocess.Popen] = []  # windows opened for the user, reaped when they exit

    @classmethod
    def find(cls, **kwargs) -> Thunderbird | None:
        """The profile Thunderbird uses (snap or not), from profiles.ini; None if Thunderbird was never set up."""
        for root in PROFILE_ROOTS:
            ini = root / "profiles.ini"
            if not ini.exists():
                continue
            cp = configparser.ConfigParser()
            cp.read(ini)
            for section in cp.sections():  # [Install...] names the profile this installation uses
                if section.startswith("Install") and cp[section].get("Default"):
                    return cls(root / cp[section]["Default"], **kwargs)
            for section in cp.sections():
                if cp[section].get("Default") == "1" and cp[section].get("Path"):
                    path = cp[section]["Path"]
                    return cls(root / path if cp[section].get("IsRelative", "1") == "1" else Path(path), **kwargs)
        return None

    def running_pid(self) -> int | None:
        """The pid of the Thunderbird holding this profile, or None."""
        try:
            fd = os.open(self.profile / ".parentlock", os.O_RDONLY)
        except OSError:
            return None
        try:
            query = struct.pack("hhqqi4x", fcntl.F_WRLCK, 0, 0, 0, 0)
            l_type, _, _, _, pid = struct.unpack("hhqqi4x", fcntl.fcntl(fd, fcntl.F_GETLK, query))
            return pid if l_type != fcntl.F_UNLCK else None
        finally:
            os.close(fd)

    def is_running(self) -> bool:
        for p in ([self._proc] if self._proc else []) + self._opened:
            p.poll()  # reap exited children: a zombie would still look alive
        self._opened = [p for p in self._opened if p.returncode is None]
        return self.running_pid() is not None

    def started_by_us(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and self.running_pid() == self._proc.pid

    def _mail_files(self) -> dict:
        state = {}
        for root in (self.profile / "ImapMail", self.profile / "Mail"):
            for p in root.rglob("*") if root.is_dir() else ():
                if p.is_file() and p.suffix not in (".msf", ".dat", ".json", ".html"):
                    st = p.stat()
                    state[p] = (st.st_size, st.st_mtime)
        return state

    def _start_headless(self) -> None:
        if _port_open(self.port):
            raise ThunderbirdBusy(f"port {self.port} is in use")
        args = list(self.command) + (["--marionette"] if "--marionette" not in self.command else [])
        self._proc = subprocess.Popen(args + ["--headless", "--profile", str(self.profile)],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        deadline = time.time() + 60
        while time.time() < deadline:
            if self.started_by_us() and _port_open(self.port):
                return
            if self._proc.poll() is not None:
                break
            time.sleep(0.5)
        if not self.quit_own() and self._proc.poll() is None:
            self._proc.terminate()
        raise ThunderbirdBusy("Thunderbird did not start")

    def _wait_settled(self) -> None:
        start = time.time()
        last, quiet_since = self._mail_files(), time.time()
        while time.time() - start < self.max_wait:
            time.sleep(min(2.0, self.quiet))
            now = self._mail_files()
            if now != last:
                last, quiet_since = now, time.time()
            elif time.time() - start >= self.min_wait and time.time() - quiet_since >= self.quiet:
                return

    def quit_own(self) -> bool:
        """Quit the headless instance the app started, cleanly. Never touches any other Thunderbird."""
        if not self.started_by_us():
            if self._proc is not None:
                self._proc.poll()
            return False
        try:
            _Marionette(self.port).quit()
        except (OSError, RuntimeError, ConnectionError):
            pass
        deadline = time.time() + 60
        while time.time() < deadline and self.is_running():
            time.sleep(0.2)
        if self.started_by_us():  # last resort; may be refused under some AppArmor labels
            self._proc.terminate()
        self._proc.poll()
        return not self.is_running()

    @contextlib.contextmanager
    def mail_check(self, on_checking=None):
        """Around one mail check. If the user's Thunderbird runs, use its files as they are. If not,
        run it headless until its mail files are quiet, and quit it after the check.
        `on_checking(True|False)` reports the headless run (for the "checking mail" notification)."""
        if self.is_running():
            yield
            return
        self._start_headless()
        try:
            if on_checking:
                on_checking(True)
            self._wait_settled()
            yield
        finally:
            self.quit_own()
            if on_checking:
                on_checking(False)

    def open_for_user(self) -> None:
        """The tray's "Open Thunderbird": stop a headless check first so the two never collide, then
        open the user's own window (no remote control in it). If the user's Thunderbird already
        runs, launching it again only brings its window forward."""
        self.quit_own()
        self._opened.append(subprocess.Popen(list(self.command) + ["--profile", str(self.profile)],
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                             start_new_session=True))
