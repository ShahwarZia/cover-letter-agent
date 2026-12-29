"""Reads and writes the small files of the app: never half a file, and never over a
damaged one."""

import logging
import os
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from job_match_agent.schema import compact_errors
from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)


class DamagedError(Exception):
    """A file is there, but it can't be read. The text says why, without a value."""


class NotSavedError(Exception):
    """The PC can't write a file, for example because the disk is full.

    Nothing is wrong with the content. ``what`` is for the web app, because the text
    holds a path.
    """

    def __init__(self, what: str, reason: str) -> None:
        super().__init__(reason)
        self.what = what  # "your career"


def read_json[T: BaseModel](file: Path, form: type[T]) -> T | None:
    """None if there is no file. Raises ``DamagedError``."""
    try:
        return form.model_validate_json(file.read_bytes())
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise DamagedError(exc.strerror) from None
    except ValidationError as exc:
        raise DamagedError(compact_errors(exc)) from None


def read_or_put_aside[T: BaseModel](file: Path, form: type[T], hint: str) -> T | None:
    """Like ``read_json``, but a damaged file stops nothing: it counts as missing.

    It gets another name, so that no save replaces it. ``hint`` says in the terminal
    what that means for you.
    """
    try:
        return read_json(file, form)
    except DamagedError as exc:
        kept = file.with_suffix(".broken")
        os.replace(file, kept)
        logger.warning("%s: %s. It is %s now, %s", file, exc, kept.name, hint)
        return None


def write_json(file: Path, content: BaseModel, what: str) -> None:
    """Raises ``NotSavedError``."""
    write_text(file, content.model_dump_json(), what)


def write_text(
    file: Path, text: str, what: str, check: Callable[[Path], object] | None = None
) -> None:
    """First a new file, then the exchange. So a crash never leaves half a file.

    ``check`` gets the new file. If it raises an error, your old file stays. Raises
    ``NotSavedError``.
    """
    new = file.with_suffix(".new")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        new.write_text(text, encoding="utf-8")
        if check is not None:
            check(new)
        os.replace(new, file)
    except OSError as exc:
        reason = f"{file}: cannot write the file ({exc.strerror})"
        raise NotSavedError(what, reason) from None
    finally:
        with suppress(OSError):
            new.unlink(missing_ok=True)
