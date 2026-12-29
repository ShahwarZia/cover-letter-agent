"""Where the saved runs, the exported letters and your own files are."""

import os
from dataclasses import dataclass
from pathlib import Path


def data_folder() -> Path:
    """``$XDG_DATA_HOME/cover-letter-agent``, by default under ``~/.local/share``."""
    return _data_home() / "cover-letter-agent"


def runs_db() -> Path:
    return data_folder() / "runs.db"


def letters_folder() -> Path:
    return data_folder() / "letters"


def found_jobs_file() -> Path:
    """The jobs of the last search."""
    return data_folder() / "found-jobs.json"


def known_jobs_file() -> Path:
    """Which jobs you don't want, and when each job was found for the first time."""
    return data_folder() / "known-jobs.json"


def me_file() -> Path:
    """Your contact details and your facts."""
    return data_folder() / "me.toml"


def signature_file() -> Path:
    """The picture of your signature. You don't need one."""
    return data_folder() / "signature.png"


def profile_file() -> Path:
    """Your profile, in the data folder of job-match-mcp. Both programs can save it."""
    return _data_home() / "job-match-mcp" / "profile.json"


def career_file() -> Path:
    """What your CV says about each job, project and degree."""
    return data_folder() / "career.json"


def interview_file() -> Path:
    """The questions about your career, and what you have typed as answers."""
    return data_folder() / "interview.json"


@dataclass(frozen=True)
class Files:
    """The files that the web app reads and changes: yours, or the copies of the demo.

    Paths and not what is in them, because a change by hand has to count at once.
    """

    profile: Path
    me: Path
    career: Path
    interview: Path


def my_files() -> Files:
    return Files(
        profile=profile_file(),
        me=me_file(),
        career=career_file(),
        interview=interview_file(),
    )


def _data_home() -> Path:
    """A relative ``$XDG_DATA_HOME`` is ignored, as the XDG spec says.

    It would put letters into the current folder, perhaps a repo.
    """
    # Path("") is relative too, so this covers an unset and an empty variable.
    home = Path(os.environ.get("XDG_DATA_HOME", ""))
    return home if home.is_absolute() else Path.home() / ".local" / "share"
