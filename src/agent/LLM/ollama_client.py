"""Ollama on this computer: the local models that read mail and match answers (contract 1 and 5).
Loopback only, local models only: a model Ollama would run in the cloud is refused, so text sent
here never leaves the computer. Plain HTTP with the standard library (Laya's /v1/systemone is not
in Ollama's client libraries, S7).

Three uses: decisions with Laya (`decide`), the judge's chat with a JSON schema (`chat`), and
embeddings (`embed`, with each model's own prefixes, S8)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Callable
from urllib.parse import urlparse

DEFAULT_URL = "http://127.0.0.1:11434"
LOOPBACK = ("127.0.0.1", "localhost", "::1")
KEEP_ALIVE = "10m"  # ponytail: one value for every model; the GPU frees itself 10 minutes after the last call

# per model, the text put before a query and before a document (S8); unknown models get none
PREFIXES = {
    "embeddinggemma": ("task: search result | query: ", "title: none | text: "),
    "nomic-embed-text": ("search_query: ", "search_document: "),
}


class OllamaError(RuntimeError):
    """Ollama is not running, the model is missing or not local, or the call failed."""


class OllamaClient:
    def __init__(self, url: str | None = None, device: Callable[[], str] = lambda: "auto", timeout: float = 600):
        """`device()` is "auto" (Ollama decides: the GPU when there is room) or "cpu"."""
        self.url = (url or os.environ.get("JOBSEEKER_OLLAMA") or DEFAULT_URL).rstrip("/")
        if urlparse(self.url).hostname not in LOOPBACK:
            raise ValueError(f"Ollama must be on this computer (127.0.0.1), not {self.url}")
        self.device, self.timeout = device, timeout
        self._local: set[str] = set()  # models seen installed and local
        self._used: set[str] = set()  # models this app loaded with a device option
        self._last_device: str | None = None

    def _call(self, path: str, body: dict | None = None, timeout: float | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as res:
                return json.loads(res.read())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            try:
                detail = json.loads(detail).get("error", detail)
            except ValueError:
                pass
            raise OllamaError(f"Ollama {path}: {detail}") from e
        except (urllib.error.URLError, OSError) as e:
            raise OllamaError(f"Ollama is not running at {self.url}") from e

    def models(self) -> list[dict]:
        """Installed models: [{name, size, local}]; `local` is false for one Ollama runs in the cloud."""
        out = [{"name": m["name"], "size": m.get("size", 0),
                "local": not m.get("remote_host") and not m["name"].split(":")[-1].endswith("cloud")}
               for m in self._call("/api/tags", timeout=10).get("models", [])]
        self._local = {m["name"] for m in out if m["local"]}
        return out

    def status(self) -> dict:
        """For Settings: running or not, the version, installed models, and where each loaded one runs."""
        try:
            version = self._call("/api/version", timeout=5)["version"]
            loaded = [{"name": m["name"], "processor": _processor(m.get("size", 0), m.get("size_vram", 0))}
                      for m in self._call("/api/ps", timeout=5).get("models", [])]
            return {"running": True, "version": version, "models": self.models(), "loaded": loaded, "error": None}
        except OllamaError as e:
            return {"running": False, "version": None, "models": [], "loaded": [], "error": str(e)}

    def _check(self, model: str) -> None:
        if model in self._local or f"{model}:latest" in self._local:
            return
        names = {m["name"]: m for m in self.models()}
        m = names.get(model) or names.get(f"{model}:latest")
        if m is None:
            raise OllamaError(f"the model {model} is not installed (ollama pull {model})")
        if not m["local"]:
            raise OllamaError(f"the model {model} runs in the cloud; only local models may be used")

    def _options(self, model: str, **extra) -> dict:
        """The call's options for the device setting. Ollama keeps a loaded model where it is whatever
        the options say, so after the setting changes, the models this app used are unloaded first
        and load again where the setting wants them (checked live)."""
        device = self.device()
        if self._last_device not in (None, device):
            for m in self._used:
                self._call("/api/generate", {"model": m, "keep_alive": 0}, timeout=30)
        self._last_device = device
        self._used.add(model)
        return {**extra, **({"num_gpu": 0} if device == "cpu" else {})}

    def decide(self, model: str, state: str, questions: dict) -> dict:
        """Laya's typed answers to `questions` about `state` (S7). Ollama ignores options on this
        endpoint, so the device setting does not reach it: Laya is small and fast on either."""
        self._check(model)
        return self._call("/v1/systemone", {"model": model, "state": state, "questions": questions,
                                            "keep_alive": KEEP_ALIVE})["answers"]

    def chat(self, model: str, system: str, user: str, schema: dict, think: bool = True, num_ctx: int = 8192):
        """One answer as JSON matching `schema` (the judge, S7: temperature 0)."""
        self._check(model)
        r = self._call("/api/chat", {"model": model, "stream": False, "think": think, "format": schema,
                                     "keep_alive": KEEP_ALIVE, "options": self._options(model, temperature=0, num_ctx=num_ctx),
                                     "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        try:
            return json.loads(r["message"]["content"])
        except (KeyError, ValueError) as e:
            raise OllamaError(f"{model} did not answer in JSON") from e

    def embed(self, model: str, texts: list[str], as_query: bool = False) -> list[list[float]]:
        """One vector per text, with the model's query or document prefix."""
        self._check(model)
        prefix = PREFIXES.get(model.removesuffix(":latest"), ("", ""))[0 if as_query else 1]
        r = self._call("/api/embed", {"model": model, "input": [prefix + t for t in texts], "keep_alive": KEEP_ALIVE,
                                      "options": self._options(model)})
        return r["embeddings"]


def _processor(size: int, vram: int) -> str:
    if not size or not vram:
        return "CPU"
    share = round(100 * vram / size)
    return "GPU" if share >= 100 else f"{share}% GPU, {100 - share}% CPU"
