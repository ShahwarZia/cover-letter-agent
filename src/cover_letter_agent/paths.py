"""Where the saved runs and the exported letters are."""

import os
from pathlib import Path


def data_folder() -> Path:
    """``$XDG_DATA_HOME/cover-letter-agent``, by default under ``~/.local/share``.

    A relative ``$XDG_DATA_HOME`` is ignored, as the XDG spec says. It would put
    letters into the current folder, perhaps a repo.
    """
    # Path("") is relative too, so this covers an unset and an empty variable.
    base = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not base.is_absolute():
        base = Path.home() / ".local" / "share"
    return base / "cover-letter-agent"


def runs_db() -> Path:
    return data_folder() / "runs.db"


def letters_folder() -> Path:
    return data_folder() / "letters"
