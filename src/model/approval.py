"""An approval (T4, contract 3): the user's yes to one job's CV, letter and approved answers as they
are now. It binds the tailoring (its id and the hash of both Word files) and a hash of every
approved answer, and carries a token the fill (A1, contract 2 layer 5) must present. Anything that
changes them makes it invalid: new files, a flagged change no longer confirmed, an answer edited,
approved or withdrawn."""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass, field

from src.model.job import Tailoring
from src.model.profile import Answer, now


def answers_hash(answers: list[Answer]) -> str:
    """The approved answers, word for word: what a form may be filled with."""
    usable = sorted((a.key, a.question, a.answer) for a in answers if a.usable)
    return hashlib.sha256(json.dumps(usable).encode()).hexdigest()


@dataclass
class Approval:
    job_id: int
    tailoring_id: int
    content_hash: str
    answers_hash: str
    channel: str = "app"  # or "telegram" (T5); a fill starts only from the app either way
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    approved_at: str = field(default_factory=now)
    voided_at: str | None = None
    id: int | None = None

    def is_valid_for(self, tailoring: Tailoring | None, answers: list[Answer]) -> bool:
        """Still the yes to exactly these files, confirmations and answers. Nothing else decides it."""
        return (self.voided_at is None and tailoring is not None and tailoring.id == self.tailoring_id
                and tailoring.content_hash == self.content_hash and not tailoring.unconfirmed()
                and answers_hash(answers) == self.answers_hash)
