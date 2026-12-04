"""Job Seeker: start the local app.

    python app.py               # serve at http://127.0.0.1:8765/
    python app.py --minimized   # as at login (autostart): no window, no address printed
"""

import argparse
import logging
import os
from pathlib import Path

from src.database.paths import Paths
from src.job_seeker import JobSeeker


def load_env(path: Path) -> None:
    """KEY=VALUE lines from .env; the shell's own environment wins. ponytail: no quoting or
    interpolation, add python-dotenv if a setting ever needs them."""
    if path.exists():
        for line in path.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip())


def main() -> None:
    parser = argparse.ArgumentParser(description="Job Seeker, a local job-search agent")
    parser.add_argument("--minimized", action="store_true", help="start in the background, as at login")
    args = parser.parse_args()
    load_env(Path(__file__).with_name(".env"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    seeker = JobSeeker(Paths(os.environ.get("JOBSEEKER_DATA") or None), port=int(os.environ.get("JOBSEEKER_PORT", "8765")))
    seeker.run(minimized=args.minimized)


if __name__ == "__main__":
    main()
