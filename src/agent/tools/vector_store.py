"""Embeddings in the `embedding` table, searched by cosine similarity; the same texts in an FTS5 table,
searched by words while Ollama is not running. Similarity only shortlists (S8): rules and the user
decide what is used.

Vectors are stored normalised as float32, so cosine similarity is a dot product. ponytail: a plain
Python scan, fine for thousands of rows; numpy or sqlite-vec if a kind grows to hundreds of thousands."""

from __future__ import annotations

import hashlib
import math
import re
from array import array
from typing import Callable

from src.agent.LLM.ollama_client import OllamaClient, OllamaError
from src.database.database import Database

KINDS = ("job", "cv", "answer", "question", "mail")


def _unit(v: list[float]) -> array:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return array("f", (x / n for x in v))


class VectorStore:
    def __init__(self, db: Database, ollama: OllamaClient, model: Callable[[], str]):
        """`model()` names the embedding model in Settings; vectors of another model are not compared."""
        self.db, self.ollama, self.model = db, ollama, model

    def add(self, kind: str, items: dict[str, str]) -> int:
        """Store {ref_id: text}; only new or changed texts (or a new model) are embedded. Returns how
        many were. The text is kept for the word search at once, even if Ollama is not running."""
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind!r}")
        model = self.model()
        with self.db.connect() as con:
            for ref, text in items.items():
                con.execute("DELETE FROM embedding_text WHERE kind = ? AND ref_id = ?", (kind, ref))
                con.execute("INSERT INTO embedding_text (kind, ref_id, text) VALUES (?, ?, ?)", (kind, ref, text))
            stored = {r[0]: (r[1], r[2]) for r in con.execute(
                "SELECT ref_id, model, text_hash FROM embedding WHERE kind = ?", (kind,))}
        todo = {ref: text for ref, text in items.items()
                if stored.get(ref) != (model, hashlib.sha256(text.encode()).hexdigest())}
        if not todo:
            return 0
        vectors = self.ollama.embed(model, list(todo.values()))
        with self.db.connect() as con:
            con.executemany(
                "INSERT OR REPLACE INTO embedding (kind, ref_id, model, dim, vector, text_hash) VALUES (?, ?, ?, ?, ?, ?)",
                [(kind, ref, model, len(v), _unit(v).tobytes(), hashlib.sha256(text.encode()).hexdigest())
                 for (ref, text), v in zip(todo.items(), vectors)])
        return len(todo)

    def remove(self, kind: str, ref_id: str) -> None:
        with self.db.connect() as con:
            con.execute("DELETE FROM embedding WHERE kind = ? AND ref_id = ?", (kind, ref_id))
            con.execute("DELETE FROM embedding_text WHERE kind = ? AND ref_id = ?", (kind, ref_id))

    def nearest(self, kind: str, text: str, k: int = 5) -> list[tuple[str, float]]:
        """The k closest [(ref_id, score)], best first: cosine similarity from the embedding model,
        or word matches (score from the FTS5 rank, not comparable) while Ollama is not running or
        before anything of this kind is embedded with the current model (just after a switch)."""
        model = self.model()
        try:
            q = _unit(self.ollama.embed(model, [text], as_query=True)[0])
        except OllamaError:
            return self.words(kind, text, k)
        with self.db.connect() as con:
            rows = con.execute("SELECT ref_id, vector FROM embedding WHERE kind = ? AND model = ?", (kind, model)).fetchall()
        if not rows:
            return self.words(kind, text, k)
        scored = []
        for ref, blob in rows:
            v = array("f")
            v.frombytes(blob)
            scored.append((ref, sum(a * b for a, b in zip(q, v))))
        return sorted(scored, key=lambda s: -s[1])[:k]

    def _vectors(self, kind: str) -> dict[str, array]:
        with self.db.connect() as con:
            rows = con.execute("SELECT ref_id, vector FROM embedding WHERE kind = ? AND model = ?", (kind, self.model()))
            out = {}
            for ref, blob in rows:
                out[ref] = array("f")
                out[ref].frombytes(blob)
        return out

    def similar(self, kind: str, ref_id: str, k: int = 5) -> list[tuple[str, float]]:
        """The k stored texts closest to a stored one (document to document), best first; [] when it
        has no vector of the current model."""
        vectors = self._vectors(kind)
        me = vectors.pop(ref_id, None)
        if me is None:
            return []
        return sorted(((ref, sum(a * b for a, b in zip(me, v))) for ref, v in vectors.items()), key=lambda s: -s[1])[:k]

    def score(self, kind: str, refs: list[str], queries: list[str]) -> dict[str, float]:
        """Each stored text's best similarity to any of the queries (S8: the CV and each search).
        Raises OllamaError while Ollama is not running; texts without a vector are left out."""
        qs = [_unit(v) for v in self.ollama.embed(self.model(), queries, as_query=True)]
        vectors = self._vectors(kind)
        return {r: max(sum(a * b for a, b in zip(q, vectors[r])) for q in qs) for r in refs if r in vectors}

    def words(self, kind: str, text: str, k: int = 5) -> list[tuple[str, float]]:
        """The fallback: texts sharing words with `text`, best first."""
        words = re.findall(r"\w+", text.lower())
        if not words:
            return []
        query = " OR ".join(f'"{w}"' for w in dict.fromkeys(words))
        with self.db.connect() as con:
            rows = con.execute("SELECT ref_id, -bm25(embedding_text) AS s FROM embedding_text "
                               "WHERE embedding_text MATCH ? AND kind = ? ORDER BY s DESC LIMIT ?",
                               (query, kind, k)).fetchall()
        return [(r[0], r[1]) for r in rows]
