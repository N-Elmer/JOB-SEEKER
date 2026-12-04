"""The CV in Word format (S4, T1): the user's file read as paragraphs with stable ids in document
order: b<n> for the body (tables and text boxes included), h<n> and f<n> for headers and footers.
The master is read as it is; a tailored copy is edited by these ids and saved elsewhere, so the
master file is never written.

An edit aligns the new text with the old, character by character: kept characters keep their own
run, inserted ones take the run of the character before them. The runs are reused in place, so bold
labels, italic dates, tabs, hyperlinks and every untouched paragraph stay exactly as they were.
Bullets are reordered by moving sibling paragraphs. Tracked changes are accepted when the file is
opened (in memory), so what is edited is what the user sees with changes accepted.

The fit check compares the tailored PDF with the original: more pages, or an untouched paragraph
pushed to a later page, means the edit is too long.

A cover letter (T2) is made from a copy of the CV: its letterhead (the name and contact lines at
the top), page size, margins, and the name and contact lines of its headers and footers stay; the rest gives way to the letter's
paragraphs, each made like the CV's usual body paragraph, so the letter is in the CV's style."""

from __future__ import annotations

import copy
import difflib
from collections import Counter
from pathlib import Path
from typing import Callable

from docx import Document
from docx.oxml.ns import qn
from lxml import etree

W_P, W_R, W_T, W_TAB, W_BR = (qn(t) for t in ("w:p", "w:r", "w:t", "w:tab", "w:br"))
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
FALLBACK, ALTERNATE = MC + "Fallback", MC + "AlternateContent"
# tracked changes: insertions are kept (their runs unwrapped), deletions and old formatting dropped.
# ponytail: a deleted paragraph mark or table row keeps its (now empty) paragraph, so ids stay
# those of the master; merge them if empty lines ever show in a tailored CV
KEEP = {qn("w:ins"), qn("w:moveTo")}
DROP = {qn(f"w:{t}") for t in ("del", "moveFrom", "rPrChange", "pPrChange", "sectPrChange", "tblPrChange",
                               "tblPrExChange", "trPrChange", "tcPrChange", "tblGridChange", "numberingChange",
                               "moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart", "moveToRangeEnd")}
KEY_CHARS = 40  # what of a paragraph's start the fit check looks for on the pages
MIN_KEY = 12  # shorter paragraphs ("Python", a date) appear in too many places to place them
# ponytail: the letterhead is among the CV's first 6 blocks with text, each shorter than 400
# characters (a CV laid out as one big two-column table keeps no table); tune on real CVs
LETTERHEAD, LETTERHEAD_CHARS = 6, 400
BODY_CHARS = 60  # a paragraph this long is body text: the letter's paragraphs are made like it


def _run_text(r) -> str:
    return "".join(c.text or "" if c.tag == W_T else "\t" if c.tag == W_TAB else "\n"
                   for c in r if c.tag in (W_T, W_TAB, W_BR))


def _text_runs(p) -> list:
    """The runs of a paragraph that carry text (inside hyperlinks too), in order; a text box's runs
    belong to the text box's own paragraph. Runs with only a drawing or a field code are left alone."""
    return [r for r in p.iter(W_R) if any(c.tag in (W_T, W_TAB, W_BR) for c in r) and next(r.iterancestors(W_P)) is p]


def _set_run_text(r, text: str) -> None:
    for c in [c for c in r if c.tag in (W_T, W_TAB, W_BR)]:
        r.remove(c)
    for i, line in enumerate(text.split("\n")):
        if i:
            r.append(r.makeelement(W_BR, {}))
        for j, part in enumerate(line.split("\t")):
            if j:
                r.append(r.makeelement(W_TAB, {}))
            if part:
                t = r.makeelement(W_T, {})
                t.text = part
                t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                r.append(t)


def _accept_changes(root) -> None:
    for el in [e for e in root.iter() if e.tag in KEEP or e.tag in DROP]:
        parent = el.getparent()
        if el.tag in KEEP:
            for child in reversed(list(el)):
                parent.insert(parent.index(el) + 1, child)
        parent.remove(el)


def _flat(text: str) -> str:
    return " ".join(text.split())


class CvDocument:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.doc = Document(str(path))  # raises on a file that is not a Word document
        self.parts = [("b", self.doc.element.body)]
        for s in self.doc.sections:
            self.parts += [("h", s.header._element), ("f", s.footer._element)]
        for _, root in self.parts:
            _accept_changes(root)
        self._paras = self._elements()
        self.touched: set[str] = set()  # edited or moved: the fit check does not look for them

    def _elements(self) -> dict:
        """Every paragraph by id; the Fallback copies of text boxes are skipped (they repeat the real ones)."""
        out, counters = {}, {}
        for prefix, root in self.parts:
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
        for pid, p in self._paras.items():
            text = "".join(_run_text(r) for r in _text_runs(p))
            if any(c.isalnum() for c in text):
                out.append({"id": pid, "text": text.strip()})
        return out

    def list_items(self) -> set[str]:
        """Ids of list paragraphs (bullets), numbered by themselves or by a list style; only items of one
        list, side by side, can be reordered."""
        out = set()
        for pid, p in self._paras.items():
            ppr = p.find(qn("w:pPr"))
            style = ppr.find(qn("w:pStyle")) if ppr is not None else None
            if ppr is not None and (ppr.find(qn("w:numPr")) is not None or
                                    (style is not None and "list" in style.get(qn("w:val"), "").casefold())):
                out.add(pid)
        return out

    def make_letter(self, paragraphs: list[str], personal: Callable[[str], bool]) -> None:
        """Turn this copy of the CV into a letter: the letterhead (the first blocks, up to the last one
        that holds the user's name or contact details), then `paragraphs` ("" for a blank line)."""
        body = self.doc.element.body
        blocks = [e for e in body if e.tag != qn("w:sectPr")]
        top = [e for e in blocks if any(c.isalnum() for c in "".join(_run_text(r) for r in e.iter(W_R)))][:LETTERHEAD]
        heads = [e for e in top if len(t := "".join(_run_text(r) for r in e.iter(W_R))) < LETTERHEAD_CHARS and personal(t)]
        rest = blocks[blocks.index(heads[-1]) + 1:] if heads else blocks
        model = self._body_model(rest)
        for e in rest:
            body.remove(e)
        sect = body.find(qn("w:sectPr"))
        for text in paragraphs:
            p = copy.deepcopy(model)
            _set_run_text(p.find(W_R), text)
            if sect is not None:
                sect.addprevious(p)
            else:
                body.append(p)
        for _, root in self.parts[1:]:  # headers and footers keep the user's name and contacts only ("Curriculum vitae" goes)
            for p in root.iter(W_P):
                runs = _text_runs(p)
                if not personal("".join(_run_text(r) for r in runs)):
                    for r in runs:
                        _set_run_text(r, "")
        self._paras = self._elements()
        self.touched = set(self._paras)

    @staticmethod
    def _body_model(blocks) -> object:
        """An empty copy of the CV's usual body paragraph: the most common paragraph settings among
        top-level paragraphs that are not list items and hold some text, with its first run's formatting."""
        counts, first = Counter(), {}
        for p in (e for e in blocks if e.tag == W_P):
            ppr = p.find(qn("w:pPr"))
            if (ppr is not None and ppr.find(qn("w:numPr")) is not None) or \
                    len("".join(_run_text(r) for r in _text_runs(p))) < BODY_CHARS:
                continue
            key = etree.tostring(ppr) if ppr is not None else b""
            counts[key] += 1
            first.setdefault(key, p)
        if not counts:
            p = etree.Element(W_P)
            p.append(etree.Element(W_R))
            return p
        model = copy.deepcopy(first[counts.most_common(1)[0][0]])
        run = copy.deepcopy(_text_runs(model)[0])
        for child in [c for c in model if c.tag != qn("w:pPr")]:
            model.remove(child)
        model.append(run)
        return model

    def _para(self, pid: str):
        if pid not in self._paras:
            raise ValueError(f"the CV has no paragraph {pid}")
        return self._paras[pid]

    def edit(self, pid: str, new_text: str) -> None:
        """Replace a paragraph's text, keeping each kept character's formatting."""
        p = self._para(pid)
        runs = _text_runs(p)
        if not runs:
            raise ValueError(f"{pid} has no text to edit")
        if not any(c.isalnum() for c in new_text):
            raise ValueError(f"an edit may not empty {pid}")
        old, owner = "", []
        for i, r in enumerate(runs):
            t = _run_text(r)
            old += t
            owner += [i] * len(t)
        assigned: list[int] = []
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new_text, autojunk=False).get_opcodes():
            for k in range(j2 - j1):
                if op == "equal":
                    assigned.append(owner[i1 + k])
                elif op == "replace":
                    assigned.append(owner[min(i1 + k * (i2 - i1) // (j2 - j1), i2 - 1)])
                else:  # inserted: the formatting of the character before
                    assigned.append(assigned[-1] if assigned else owner[min(i1, len(owner) - 1)])
        for i, r in enumerate(runs):
            _set_run_text(r, "".join(c for c, a in zip(new_text, assigned) if a == i))
        box = next((a for a in p.iterancestors() if a.tag == ALTERNATE), None)
        for fallback in box.findall(FALLBACK) if box is not None else ():
            box.remove(fallback)  # the text box's old copy for older readers would show the old text
        holders = set(p.iterancestors(W_P))  # the paragraph a text box stands in changed with it
        self.touched.update([pid, *(i for i, e in self._paras.items() if e in holders)])

    def reorder(self, ids: list[str]) -> None:
        """Put one list's items (one job's bullets) in the given order, in the same slots. Only list
        items side by side: a bullet never moves under another heading or job."""
        els = [self._para(i) for i in ids]
        parent = els[0].getparent()
        slots = sorted(parent.index(e) for e in els) if all(e.getparent() is parent for e in els) else []
        if len(set(ids)) != len(ids) or len(ids) < 2 or not set(ids) <= self.list_items() \
                or not slots or slots[-1] - slots[0] != len(slots) - 1:
            raise ValueError("only items of one list, side by side, can be reordered")
        for e in els:
            parent.remove(e)
        for slot, e in zip(slots, els):
            parent.insert(slot, e)
        self.touched.update(ids)

    def save(self, path: Path) -> Path:
        if Path(path).resolve() == self.path.resolve():
            raise ValueError("a tailored CV is saved as a copy; the master is never written")
        self.doc.save(str(path))
        return Path(path)

    def fit(self, before: list[str], after: list[str]) -> list[str]:
        """What no longer fits, from the original's and the tailored PDF's page texts: empty if all fits."""
        problems = [f"the CV grew from {len(before)} to {len(after)} pages"] if len(after) > len(before) else []
        b, a = [_flat(x) for x in before], [_flat(x) for x in after]
        for x in self.paragraphs():
            key = _flat(x["text"])[:KEY_CHARS]
            if x["id"] in self.touched or len(key) < MIN_KEY:
                continue
            pb = next((i for i, page in enumerate(b) if key in page), None)
            pa = next((i for i, page in enumerate(a) if key in page), None)
            if pb is not None and pa is not None and pa > pb:
                problems.append(f'"{key}" moved from page {pb + 1} to page {pa + 1}')
        return problems
