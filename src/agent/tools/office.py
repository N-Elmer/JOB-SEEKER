"""LibreOffice, headless, for file conversions: a PDF-only CV to DOCX once (F6), and each tailored
CV to PDF (S4, T1); `pdf_pages` reads a PDF's text page by page for the fit check (poppler's
`pdftotext`, installed with the desktop); `missing_fonts` says which of a document's fonts this
computer lacks (fontconfig's `fc-match`), since LibreOffice then draws the PDF with look-alikes. It runs with its own profile, so it never clashes with a LibreOffice the
user has open. The snap build sees only its own folder under ~/snap and non-hidden home folders, so
every conversion happens in a work folder inside ~/snap/libreoffice/common/ for the snap (a
temporary folder otherwise), and the work folder is deleted afterwards."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path


class OfficeError(RuntimeError):
    """LibreOffice is missing or could not convert the file."""


class LibreOffice:
    def __init__(self, command: str = "libreoffice", timeout: float = 180):
        self.binary = shutil.which(command) or shutil.which("soffice")
        self.timeout = timeout
        snap = bool(self.binary) and self.binary.startswith("/snap/")
        self.root = Path.home() / "snap/libreoffice/common/job-seeker" if snap else Path(tempfile.gettempdir()) / "job-seeker-office"
        self._lock = threading.Lock()  # one conversion at a time: they share LibreOffice's profile

    def convert(self, src: Path, to: str, dest: Path, infilter: str | None = None) -> Path:
        """`src` converted to the format `to` ("docx:MS Word 2007 XML", "pdf"), written to `dest`."""
        if not self.binary:
            raise OfficeError("LibreOffice is not installed")
        work = self.root / uuid.uuid4().hex
        (work / "out").mkdir(parents=True, mode=0o700)
        try:
            shutil.copyfile(src, work / f"in{src.suffix}")
            argv = [self.binary, f"-env:UserInstallation={(self.root / 'profile').as_uri()}", "--headless",
                    *([f"--infilter={infilter}"] if infilter else []), "--convert-to", to,
                    "--outdir", str(work / "out"), str(work / f"in{src.suffix}")]
            try:
                with self._lock:
                    done = subprocess.run(argv, capture_output=True, text=True, timeout=self.timeout, stdin=subprocess.DEVNULL)
            except subprocess.TimeoutExpired as e:
                raise OfficeError(f"LibreOffice took longer than {self.timeout:.0f} s") from e
            made = list((work / "out").iterdir())
            if done.returncode or not made:
                raise OfficeError(f"LibreOffice could not convert the file: {(done.stderr or done.stdout).strip()[-300:]}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(made[0], dest)
            dest.chmod(0o600)
            return dest
        finally:
            shutil.rmtree(work, ignore_errors=True)


def pdf_pages(pdf: Path) -> list[str]:
    """Each page's text, in reading order (not -layout, which puts a table's columns on one line)."""
    if not shutil.which("pdftotext"):
        raise OfficeError("pdftotext is not installed (poppler-utils)")
    try:
        done = subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired as e:
        raise OfficeError("pdftotext took longer than 60 s") from e
    if done.returncode:
        raise OfficeError(f"pdftotext could not read the PDF: {done.stderr.strip()[-300:]}")
    return done.stdout.split("\f")[:-1]  # every page ends with a form feed


SYMBOLS = {"symbol", "wingdings", "noto sans symbols", "opensymbol", "courier new"}  # bullets and marks only
# free fonts with the same letter widths: a PDF drawn with them keeps the Word file's lines and pages
SAME_SIZE = {"times new roman": "liberation serif", "arial": "liberation sans", "courier new": "liberation mono",
             "calibri": "carlito", "cambria": "caladea", "georgia": "gelasio"}


def missing_fonts(fonts: set[str]) -> dict[str, str]:
    """{font: the look-alike LibreOffice will use} for each font this computer does not have: the
    PDF made here then looks different from the Word file (in Word, at an employer, it does not)."""
    if not shutil.which("fc-match"):
        return {}
    out = {}
    for font in sorted(f for f in fonts if f.casefold() not in SYMBOLS and not f.startswith("+")):
        got = subprocess.run(["fc-match", font, "family"], capture_output=True, text=True, timeout=10).stdout.strip()
        if got.split(",")[0].casefold() not in (font.casefold(), SAME_SIZE.get(font.casefold())):
            out[font] = got.split(",")[0]
    return out
