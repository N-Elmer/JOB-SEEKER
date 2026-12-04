"""The honesty check (contract 3): edited CV or letter text may reorder, rephrase and emphasise what
the master CV says, never add to it. Every word of the edit that the master does not contain is
looked at, and flagged when it is:

- a number: digits (a date, a figure, a version) or a number word ("five years");
- a title or degree word ("senior", "lead", "bachelor"), wherever it stands;
- a name or term: an acronym, a word with a capital inside or a symbol (+, #, .), or a capitalised
  word in mid-sentence (an employer, a title, a degree, a product, a place);
- from the job: a word of the job posting the CV never used (a skill copied from the requirements).

A plain new word that is none of these ("designed" for "built") is rephrasing and passes. A flagged
change blocks approval until the user accepts or removes it (T3). Words are compared without case
and without a common ending ("mentoring" is the CV's "mentored"); a title or degree word only as
it is ("leading" in the CV does not allow "Lead")."""

from __future__ import annotations

import re

WORD = re.compile(r"\w[\w+#./&'-]*[\w+#]|\w")
NUMBERS = {"zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
           "twelve", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred",
           "thousand", "million", "billion", "dozen", "once", "twice", "double", "triple", "half"}
# ponytail: words of the job's text that say nothing about the user; tune on real tailorings (T2)
PLAIN = {"the", "and", "for", "with", "our", "you", "your", "will", "are", "who", "that", "this", "from", "into",
         "about", "have", "has", "can", "able", "work", "working", "team", "teams", "role", "join", "help",
         "experience", "strong", "good", "great", "new", "skill", "knowledge", "ability", "including", "within"}
RANKS = {"senior", "junior", "lead", "head", "principal", "staff", "chief", "manager", "director", "architect",
         "expert", "specialist", "certified", "licensed", "chartered", "bachelor", "master", "phd", "doctorate",
         "diploma", "degree", "mba", "msc", "bsc"}  # ponytail: titles and degrees a first word may claim
SENTENCE_START = re.compile(r"(^|[.!?:;•\n(]|\s-)\s*$")  # what may come before a sentence's first word


def _key(word: str) -> str:
    """The word without case and without one common ending. ponytail: no irregular forms ("built" is not
    "build"), which only adds flags; a real stemmer if they become noise."""
    w = word.casefold()
    if len(w) > 4 and not w.endswith("ss"):
        for end in ("ing", "ed", "es", "s"):
            if w.endswith(end) and (end != "es" or w[-3] in "sxz" or w.endswith(("ches", "shes"))):
                w = w[:-len(end)]
                break
        return w[:-1] if w.endswith("e") else w  # "service" and "services" alike
    return w


def _words(text: str):
    for m in WORD.finditer(text):
        yield m.group().strip(".'-&/"), m.start()


class HonestyCheck:
    def __init__(self, master: list[str], job: str = ""):
        """`master`: the master CV's paragraph texts; `job`: the posting the edit is for."""
        self.exact = {w.casefold() for text in master for w, _ in _words(text)} | {"i"}  # "I" names no one
        self.known = {_key(w) for w in self.exact}
        self.job = {_key(w) for w, _ in _words(job)} - PLAIN

    def flags(self, pid: str, text: str) -> list[dict]:
        """[{id, term, kind}] for each new term in one edited paragraph (or a letter), each once."""
        out, seen = [], set()
        for word, start in _words(text):
            k = _key(word)
            if not word or k in seen or word.casefold() in self.exact or \
                    (k in self.known and word.casefold() not in RANKS):
                continue
            kind = self._kind(word, k, text[:start])
            if kind:
                seen.add(k)
                out.append({"id": pid, "term": word, "kind": kind})
        return out

    def check(self, edits: dict[str, str]) -> list[dict]:
        return [f for pid, text in edits.items() for f in self.flags(pid, text)]

    def _kind(self, word: str, key: str, before: str) -> str | None:
        plain = word.casefold().removesuffix("s")  # the lists hold whole words: "three", "degree(s)"
        if any(c.isdigit() for c in word) or plain in NUMBERS or word.casefold() in NUMBERS:
            return "number"
        if plain in RANKS or word.casefold() in RANKS:
            return "title or degree"
        if (len(word) > 1 and word.isupper()) or any(c in "+#." for c in word) or any(c.isupper() for c in word[1:]) \
                or (word[0].isupper() and not SENTENCE_START.search(before)):
            return "name or term"
        if key in self.job and len(key) > 2:
            return "from the job"
        return None
