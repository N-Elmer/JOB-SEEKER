"""Where the app keeps the user's data: one folder, `data/` in the checkout unless JOBSEEKER_DATA says
otherwise. Created at first start, readable by the user only (contract 1: local only)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Paths:
    def __init__(self, data: Path | str | None = None):
        self.data = Path(data) if data else ROOT / "data"
        self.db = self.data / "job-seeker.db"
        self.profile = self.data / "profile"
        self.letter_sample = self.profile / "letter-sample.docx"  # the user's own cover letter, the letters' template (T2)
        self.applications = self.data / "applications"
        self.tailoring = self.data / "tailoring"  # <job id>/: the tailored CV and the letter (T2)
        self.chrome_profile = self.data / "chrome-profile"
        self.runs = self.data / "runs"
        self.exports = self.data / "exports"

    def create(self) -> Paths:
        for d in (self.data, self.profile, self.applications, self.tailoring, self.chrome_profile, self.runs, self.exports):
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.data.chmod(0o700)  # mkdir's mode does not apply to a folder that already existed
        return self
