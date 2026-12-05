"""Onboarding and profile edits (F6): the master CV upload, the profile role's rounds of questions, and
saving what the user approves. The CV and the replies go to the profile role in its prompt; its draft
is only a proposal: nothing it returns is used until the user saves it, and each answer is usable
only once the user approves it (contract 3)."""

from __future__ import annotations

import threading

from src.agent.harness.harness import Harness
from src.agent.tools.office import LibreOffice, OfficeError
from src.database.paths import Paths
from src.database.profile_repository import ProfileRepository
from src.database.settings_repository import SettingsRepository
from src.model.cv_document import CvDocument
from src.model.profile import SENSITIVE, Answer, Profile, Search
from src.model.run import Run

KEY = "onboarding"  # settings: {"rounds", "replies", "draft", "run", "error"} while a draft is open
MAX_CV_BYTES = 10 * 1024 * 1024
ROUNDS = 4  # ponytail: a guess at enough questions; the user can save the draft at any round


class OnboardingError(ValueError):
    """The request cannot be done (no CV yet, a file that is not a CV, a round already running)."""


class Onboarding:
    def __init__(self, harness: Harness, profiles: ProfileRepository, settings: SettingsRepository, paths: Paths,
                 office: LibreOffice):
        self.harness, self.profiles, self.settings, self.paths, self.office = harness, profiles, settings, paths, office
        self._lock = threading.Lock()

    def state(self) -> dict:
        return self.settings.get(KEY) or {"rounds": 0, "replies": [], "draft": None, "run": None, "error": None}

    def upload(self, filename: str, data: bytes) -> dict:
        """A new master CV, Word or PDF (a PDF is converted to Word once, its layout may shift).
        Returns {"paragraphs": n, "from_pdf": bool}. A new CV starts the questions over."""
        if len(data) > MAX_CV_BYTES:
            raise OnboardingError("the CV is larger than 10 MB")
        folder = self.paths.profile
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        docx, pdf = folder / "master.docx", None
        if data.startswith(b"%PDF"):
            pdf = folder / "master-original.pdf"
            self._write(pdf, data)
            try:
                self.office.convert(pdf, "docx:MS Word 2007 XML", docx, infilter="writer_pdf_import")
            except OfficeError as e:
                raise OnboardingError(str(e)) from e
        elif data.startswith(b"PK"):  # a Word file is a zip
            self._write(docx, data)
        else:
            raise OnboardingError(f"{filename or 'the file'} is not a Word (.docx) or PDF file")
        try:
            paragraphs = CvDocument(docx).paragraphs()
        except Exception as e:  # noqa: BLE001  python-docx raises several kinds on a broken file
            raise OnboardingError(f"the CV could not be read: {type(e).__name__}") from e
        if not paragraphs:
            raise OnboardingError("no text found in the CV (a scanned PDF has none)")
        self.profiles.save_cv(str(docx), str(pdf) if pdf else None, paragraphs)
        self.settings.set(KEY, None)
        return {"paragraphs": len(paragraphs), "from_pdf": pdf is not None}

    def upload_letter(self, filename: str, data: bytes) -> dict:
        """The user's own cover letter (Word): every letter is made from it, keeping its layout and
        structure; only its details change for each job, as the user accepts them (T2)."""
        if len(data) > MAX_CV_BYTES:
            raise OnboardingError("the letter is larger than 10 MB")
        if not data.startswith(b"PK"):
            raise OnboardingError(f"{filename or 'the file'} is not a Word (.docx) file")
        self.paths.profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        new = self.paths.letter_sample.with_suffix(".new")
        self._write(new, data)
        try:
            paragraphs = CvDocument(new).paragraphs()
        except Exception as e:  # noqa: BLE001  python-docx raises several kinds on a broken file
            new.unlink()
            raise OnboardingError(f"the letter could not be read: {type(e).__name__}") from e
        if not paragraphs:
            new.unlink()
            raise OnboardingError("no text found in the letter")
        new.replace(self.paths.letter_sample)
        return {"paragraphs": len(paragraphs)}

    @staticmethod
    def _write(path, data: bytes) -> None:
        path.touch(mode=0o600)
        path.write_bytes(data)

    def ask(self, replies: list[dict]) -> int:
        """Start the next round with the user's new replies ([{key, question, answer}]); returns the run id."""
        paragraphs = self.profiles.cv()["paragraphs"]
        if not paragraphs:
            raise OnboardingError("upload your CV first")
        with self._lock:
            state = self.state()
            if state["run"] in self.harness.active():
                raise OnboardingError("a round is already running")
            state["replies"] += [r for r in replies if r["answer"].strip()]
            state["rounds"] += 1
            cv = "\n".join(f"[{p['id']}] {p['text']}" for p in paragraphs)
            last = state["rounds"] >= ROUNDS
            task = (f"CV paragraphs:\n{cv}\n\nThe user's replies so far:\n"
                    + ("\n".join(f"- ({r['key']}) {r['question']}\n  {r['answer']}" for r in state["replies"]) or "(none yet)")
                    + f"\n\nThis is round {state['rounds']} of {ROUNDS}." + (" It is the last round: ask no more questions." if last else ""))
            state["run"] = self.harness.start("profile", task, on_done=self._done)
            state["error"] = None
            self.settings.set(KEY, state)
            return state["run"]

    def _done(self, run: Run, output) -> None:
        with self._lock:
            state = self.state()
            if state["run"] != run.id:
                return  # a new CV or a reset came in meanwhile
            if output is None:
                state["error"] = run.error or run.status
            else:
                # contract 3, enforced here as well as in the prompt: a sensitive answer comes from a reply
                output["answers"] = [a for a in output["answers"] if not (a["key"] in SENSITIVE and a["source"] != "reply")]
                if state["rounds"] >= ROUNDS:
                    output["questions"] = []
                state["draft"] = output
            self.settings.set(KEY, state)

    def save(self, profile: dict, searches: list[dict], answers: list[dict]) -> None:
        """What the user saves from the page; each answer is approved or not by the user's own tick.
        The open draft is closed."""
        keys = [a["key"] for a in answers]
        if len(set(keys)) != len(keys):
            raise OnboardingError("two answers have the same key")
        self.profiles.save_profile(Profile(**profile))
        self.profiles.replace_searches([Search(**s) for s in searches])
        old = {a.key: a for a in self.profiles.answers()}
        kept = []
        for item in answers:
            a = old.get(item["key"]) or Answer(item["key"], item["question"], item["answer"])
            a.edit(item["question"], item["answer"])
            a.approve(item["approved"])
            kept.append(a)
        self.profiles.replace_answers(kept)
        self.settings.set(KEY, None)
