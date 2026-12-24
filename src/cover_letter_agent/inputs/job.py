"""The job ad: loaded from the BA job board, cleaned and cut."""

from typing import Protocol

from job_match_agent.output import clean
from jobsuche_client import JobDetails, JobsucheError
from pydantic import BaseModel, ConfigDict

MAX_TEXT_CHARS = 6_000  # as in job-match-mcp


class Job(BaseModel):
    """The parts of a job ad that a letter needs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ref: str  # the BA's reference number
    title: str
    employer: str
    text: str


class JobError(Exception):
    """The job ad can't be used. The message never holds the BA's URL."""


class JobSource(Protocol):
    """Where the ad comes from. ``JobsucheClient`` fits."""

    async def details(self, reference_number: str) -> JobDetails: ...


async def load_job(ref: str, source: JobSource) -> Job:
    """Raises ``JobError``."""
    try:
        details = await source.details(ref)
    except JobsucheError as exc:
        # "from None", because the text of a JobsucheError holds the BA's URL.
        raise JobError(_no_ad(ref, exc.status_code)) from None
    except ValueError:
        # Bad JSON, bad bytes and missing fields are all ValueErrors.
        raise JobError("the BA job board sent an answer that can't be read") from None

    text = _clean_lines(details.description or "").strip()
    if not text:
        raise JobError(f"the job ad {ref!r} has no text")
    return Job(
        ref=ref,
        title=clean(details.title),
        employer=clean(details.employer),
        text=text[:MAX_TEXT_CHARS],
    )


def _no_ad(ref: str, status_code: int | None) -> str:
    if status_code is None:
        return "the BA job board didn't answer"
    if status_code == 404:
        return f"there is no job ad {ref!r}"
    return f"the BA job board answered with HTTP {status_code}"


def _clean_lines(text: str) -> str:
    """Line breaks stay, as ``\\n``. ``clean`` alone would turn them into spaces."""
    return "\n".join(clean(line) for line in text.splitlines())
