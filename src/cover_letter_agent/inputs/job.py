"""The job ad: loaded from the BA job board, cleaned and cut."""

from collections.abc import Sequence
from typing import Protocol

from job_match_agent.output import clean
from jobsuche_client import JobDetails, JobsucheError, Location
from pydantic import BaseModel, ConfigDict

from cover_letter_agent.text import clean_lines

MAX_TEXT_CHARS = 6_000  # as in job-match-mcp


class Job(BaseModel):
    """The parts of a job ad that a letter needs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ref: str  # the BA's reference number
    title: str
    employer: str
    # The place of work, because the BA sends no address of the company. Both are
    # empty if the ad names no place or several, and in a run saved by older code.
    street: str = ""  # with the house number
    city: str = ""  # with the postal code, as in me.toml: "10117 Berlin"
    text: str


class JobError(Exception):
    """The job ad can't be used. The message never holds the BA's URL."""


class JobGoneError(JobError):
    """There is no such job ad, or it is gone."""


class JobBoardError(JobError):
    """The job board gave no usable answer. A second try can help."""


class JobSource(Protocol):
    """Where the ad comes from. ``JobsucheClient`` fits."""

    async def details(self, reference_number: str) -> JobDetails: ...


async def load_job(ref: str, source: JobSource) -> Job:
    """Raises ``JobError``."""
    try:
        details = await source.details(ref)
    except JobsucheError as exc:
        # "from None", because the text of a JobsucheError holds the BA's URL.
        raise _no_ad(ref, exc.status_code) from None
    except ValueError:
        # Bad JSON, bad bytes and missing fields are all ValueErrors.
        raise JobBoardError(
            "the BA job board sent an answer that can't be read"
        ) from None

    text = clean_lines(details.description or "").strip()
    if not text:
        raise JobError(f"the job ad {ref!r} has no text")
    street, city = _street_and_city(details.locations)
    return Job(
        ref=ref,
        title=clean(details.title),
        employer=clean(details.employer),
        street=street,
        city=city,
        text=text[:MAX_TEXT_CHARS],
    )


def _street_and_city(locations: Sequence[Location]) -> tuple[str, str]:
    """Both empty for several locations, because nothing says which one is right."""
    if len(locations) != 1 or (address := locations[0].address) is None:
        return "", ""
    return (
        _joined(address.street, address.house_number),
        _joined(address.postal_code, address.city),
    )


def _joined(*parts: str | None) -> str:
    """The parts that the ad has, in one line."""
    return clean(" ".join(part for part in parts if part)).strip()


def _no_ad(ref: str, status_code: int | None) -> JobError:
    if status_code is None:
        return JobBoardError("the BA job board didn't answer")
    if status_code == 404:
        return JobGoneError(f"there is no job ad {ref!r}")
    return JobBoardError(f"the BA job board answered with HTTP {status_code}")
