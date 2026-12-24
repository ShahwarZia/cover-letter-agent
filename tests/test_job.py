import json
import traceback

import pytest
from jobsuche_client import JobDetails, JobsucheError

from cover_letter_agent.inputs.job import Job, JobError, load_job

pytestmark = pytest.mark.anyio

REF = "10000-1234567890-S"
URL = "https://rest.arbeitsagentur.de/jobdetails/MTAwMDA="


class FakeSource:
    """Reads its answer as ``JobsucheClient`` does, so the errors are the real ones."""

    def __init__(self, answer: bytes | JobsucheError) -> None:
        self._answer = answer

    async def details(self, reference_number: str) -> JobDetails:
        assert reference_number == REF
        if isinstance(self._answer, JobsucheError):
            raise self._answer
        return JobDetails.model_validate(json.loads(self._answer))


def _ad(**changes: str | None) -> bytes:
    """An ad as the BA sends it."""
    ad: dict[str, str | None] = {
        "referenznummer": REF,
        "stellenangebotsTitel": "Softwareentwickler (m/w/d)",
        "firma": "Beispiel GmbH",
        "stellenangebotsart": "ARBEIT",
        "stellenangebotsBeschreibung": "Wir suchen Verstärkung.",
    }
    return json.dumps(ad | changes).encode()


async def test_the_ad_is_cleaned_and_keeps_its_line_breaks() -> None:
    ad = _ad(
        stellenangebotsTitel="Softwareentwickler\t(m/w/d)\x1b",
        firma="Beispiel\u202e GmbH",
        stellenangebotsBeschreibung="\r\nAufgaben:\x07\r\n\r\n- Vue 3\n- Git\u2066\n",
    )
    assert await load_job(REF, FakeSource(ad)) == Job(
        ref=REF,
        title="Softwareentwickler (m/w/d)",
        employer="Beispiel GmbH",
        text="Aufgaben:\n\n- Vue 3\n- Git",
    )


async def test_a_long_text_is_cut_once_it_is_cleaned() -> None:
    ad = _ad(stellenangebotsBeschreibung="\x07" + "a" * 6_000 + "b")
    job = await load_job(REF, FakeSource(ad))
    assert job.text == "a" * 6_000


UNREADABLE = "the BA job board sent an answer that can't be read"
NO_TEXT = f"the job ad '{REF}' has no text"


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        pytest.param(
            JobsucheError(404, URL), f"there is no job ad '{REF}'", id="no-such-ad"
        ),
        pytest.param(
            JobsucheError(None, URL), "the BA job board didn't answer", id="no-answer"
        ),
        pytest.param(
            JobsucheError(503, URL),
            "the BA job board answered with HTTP 503",
            id="other-status",
        ),
        pytest.param(b"<html>", UNREADABLE, id="bad-json"),
        pytest.param(b'{"firma": "\xff"}', UNREADABLE, id="bad-bytes"),
        pytest.param(b"{}", UNREADABLE, id="missing-fields"),
        pytest.param(_ad(stellenangebotsBeschreibung=None), NO_TEXT, id="no-text"),
        pytest.param(
            _ad(stellenangebotsBeschreibung=" \r\n\x07"), NO_TEXT, id="blank-text"
        ),
    ],
)
async def test_an_ad_that_cant_be_used(
    answer: bytes | JobsucheError, message: str
) -> None:
    with pytest.raises(JobError) as caught:
        await load_job(REF, FakeSource(answer))
    assert str(caught.value) == message
    # Not even a traceback shows the URL.
    assert URL not in "".join(traceback.format_exception(caught.value))
