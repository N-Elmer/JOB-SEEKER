"""The master CV: the user's Word file, read as paragraphs with stable ids in document order (S4):
b<n> for the body (tables and text boxes included), h<n> and f<n> for headers and footers. The
tailor role (T1) returns its edits by these ids."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

W_P, W_R, W_T, W_TAB, W_BR = (qn(t) for t in ("w:p", "w:r", "w:t", "w:tab", "w:br"))
FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def _run_text(r) -> str:
    return "".join(c.text or "" if c.tag == W_T else "\t" if c.tag == W_TAB else "\n"
                   for c in r if c.tag in (W_T, W_TAB, W_BR))


class MasterCv:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.doc = Document(str(path))  # raises on a file that is not a Word document

    def _elements(self) -> dict:
        """Every paragraph by id; the Fallback copies of text boxes are skipped (they repeat the real ones)."""
        out, counters = {}, {}
        parts = [("b", self.doc.element.body)]
        for s in self.doc.sections:
            parts += [("h", s.header._element), ("f", s.footer._element)]
        for prefix, root in parts:
            for p in root.iter(W_P):
                if any(a.tag == FALLBACK for a in p.iterancestors()):
                    continue
                n = counters.get(prefix, 0)
                counters[prefix] = n + 1
                out[f"{prefix}{n}"] = p
        return out

    def paragraphs(self) -> list[dict]:
        """[{id, text}] for paragraphs with words in them (a lone bullet glyph is not text)."""
        out = []
        for pid, p in self._elements().items():
            runs = [r for r in p.iter(W_R) if next(r.iterancestors(W_P)) is p]  # a text box's runs are its own
            text = "".join(_run_text(r) for r in runs)
            if any(c.isalnum() for c in text):
                out.append({"id": pid, "text": text.strip()})
        return out
