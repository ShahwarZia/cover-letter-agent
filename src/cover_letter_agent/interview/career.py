"""Your career: each job, own project and degree, with what your CV says about it.

It is a file of its own and no part of the profile, because job-match-mcp reads the
profile too and refuses a field that it doesn't know.
"""

from pathlib import Path
from typing import Annotated, Literal

from job_match_agent.text import normalize
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from cover_letter_agent.files import read_or_put_aside, write_json
from cover_letter_agent.interview.times import start_year

MAX_STATIONS = 20
MAX_LINES = 8
MAX_NAME = 100  # characters of a title or a place
MAX_TIME = 60
MAX_LINE = 500

type StationKind = Literal["work", "own_project", "education"]


class Station(BaseModel):
    """A new field needs a default, and none is renamed: the career is saved."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    kind: StationKind
    title: Annotated[str, StringConstraints(min_length=1, max_length=MAX_NAME)]
    place: Annotated[str, StringConstraints(max_length=MAX_NAME)] = ""
    # As it stands in the CV. times.py reads it.
    time: Annotated[str, StringConstraints(max_length=MAX_TIME)] = ""
    lines: tuple[
        Annotated[str, StringConstraints(min_length=1, max_length=MAX_LINE)], ...
    ] = Field(default=(), max_length=MAX_LINES)

    @property
    def employer(self) -> str:
        """For a job. A CV sometimes names no company, for example for "Freelancer"."""
        return self.place or self.title


class Career(BaseModel):
    model_config = ConfigDict(frozen=True)

    stations: tuple[Station, ...] = Field(max_length=MAX_STATIONS)


def same_station(station: Station) -> tuple[str, int | None]:
    """Equal for a job that has only another end or other lines in a new CV.

    Without the place: a CV writes the same company with and without its city.
    """
    return normalize(station.title), start_year(station.time)


def load_career(file: Path) -> Career | None:
    """None if there is none yet. A damaged file counts as none and is kept."""
    return read_or_put_aside(file, Career, "so read your CV again")


def save_career(career: Career, file: Path) -> None:
    """Raises ``NotSavedError``."""
    write_json(file, career, "your career")
