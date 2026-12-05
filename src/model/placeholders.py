"""Private details the user lists in Settings, kept from the online AI: each one in a run's task is
replaced by a placeholder (<PRIVATE_1>, <PRIVATE_2>, ...) before the task leaves this computer, and
the run's answer gets the real text back before anything reads it. A detail is matched without case
but put back exactly as it was written where it was found ("ACME" and "Acme" get placeholders of
their own), so a restored suggestion never changes the user's spelling."""

from __future__ import annotations

import re

NOTE = ("\n\nPlaceholders such as <PRIVATE_1> stand for details the user keeps private. Keep each one exactly "
        "as written wherever its detail belongs; never guess or spell out what it stands for.")
TOKEN = re.compile(r"<PRIVATE_\d+>")


class Placeholders:
    def __init__(self, terms: list[str]):
        terms = sorted({t.strip() for t in terms if t.strip()}, key=len, reverse=True)  # "Example Corp Ltd" first
        self.pattern = re.compile("|".join(rf"(?<!\w){re.escape(t)}(?!\w)" for t in terms), re.I) if terms else None
        self.real: dict[str, str] = {}  # placeholder: the text it hides, as written

    def hide(self, text: str) -> str:
        """`text` with each private detail replaced, and the note telling the AI what placeholders are."""
        if not self.pattern:
            return text
        found: dict[str, str] = {v: k for k, v in self.real.items()}

        def swap(m: re.Match) -> str:
            if m.group() not in found:
                found[m.group()] = f"<PRIVATE_{len(found) + 1}>"
                self.real[found[m.group()]] = m.group()
            return found[m.group()]

        hidden = self.pattern.sub(swap, text)
        return hidden + NOTE if self.real else hidden

    def restore(self, value):
        """The answer with the real details back, in every string of it (dicts and lists walked)."""
        if isinstance(value, str):
            return TOKEN.sub(lambda m: self.real.get(m.group(), m.group()), value)
        if isinstance(value, dict):
            return {k: self.restore(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.restore(v) for v in value]
        return value


if __name__ == "__main__":
    p = Placeholders(["Example Corp", "you@example.com", " ", "Corp"])
    sent = p.hide("At Example Corp and EXAMPLE CORP; mail you@example.com. Example Corporation stays.")
    assert sent.startswith("At <PRIVATE_1> and <PRIVATE_2>; mail <PRIVATE_3>. Example Corporation stays."), sent
    assert p.restore({"a": ["<PRIVATE_2> hired me", "<PRIVATE_9>"], "n": 3}) == {"a": ["EXAMPLE CORP hired me", "<PRIVATE_9>"], "n": 3}
    assert Placeholders([]).hide("Example Corp") == "Example Corp"
    print("ok")
