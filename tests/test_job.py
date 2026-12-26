import json
import traceback

import pytest
from jobsuche_client import JobDetails, JobsucheError

from cover_letter_agent.inputs.job import (
    Job,
    JobBoardError,
    JobError,
    JobGoneError,
    load_job,
)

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


def _ad(**changes: object) -> bytes:
    """An ad as the BA sends it."""
    ad: dict[str, object] = {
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
        stellenlokationen=[
            {"adresse": {"strasse": "Am\tPark\x1b", "hausnummer": "5", "ort": "Ulm\n"}}
        ],
        stellenangebotsBeschreibung="\r\nAufgaben:\x07\r\n\r\n- Vue 3\n- Git\u2066\n",
    )
    assert await load_job(REF, FakeSource(ad)) == Job(
        ref=REF,
        title="Softwareentwickler (m/w/d)",
        employer="Beispiel GmbH",
        street="Am Park 5",
        city="Ulm",
        text="Aufgaben:\n\n- Vue 3\n- Git",
    )


BERLIN = {
    "strasse": "Beispielallee",
    "hausnummer": "5",
    "plz": "10117",
    "ort": "Berlin",
    "region": "BERLIN",
    "land": "DEUTSCHLAND",
}
POTSDAM = {"plz": "14467", "ort": "Potsdam"}
# Some ads have the number in the street, and some lack the postal code.
OTHER_FORM = {"strasse": "Beispielallee 5", "ort": "Berlin"}


@pytest.mark.parametrize(
    ("addresses", "street", "city"),
    [
        pytest.param([BERLIN], "Beispielallee 5", "10117 Berlin", id="complete"),
        pytest.param([POTSDAM], "", "14467 Potsdam", id="no-street"),
        pytest.param([OTHER_FORM], "Beispielallee 5", "Berlin", id="other-form"),
        pytest.param([{"strasse": " ", "ort": None}], "", "", id="blank"),
        pytest.param([None], "", "", id="no-address"),
        pytest.param([], "", "", id="no-location"),
        pytest.param([BERLIN, POTSDAM], "", "", id="two-locations"),
    ],
)
async def test_the_address_is_the_only_location_of_the_ad(
    addresses: list[dict[str, str | None] | None], street: str, city: str
) -> None:
    ad = _ad(stellenlokationen=[{"adresse": address} for address in addresses])
    job = await load_job(REF, FakeSource(ad))
    assert (job.street, job.city) == (street, city)


async def test_a_long_text_is_cut_once_it_is_cleaned() -> None:
    ad = _ad(stellenangebotsBeschreibung="\x07" + "a" * 6_000 + "b")
    job = await load_job(REF, FakeSource(ad))
    assert job.text == "a" * 6_000


GONE = JobGoneError(f"there is no job ad '{REF}'")
NO_ANSWER = JobBoardError("the BA job board didn't answer")
HTTP_503 = JobBoardError("the BA job board answered with HTTP 503")
UNREADABLE = JobBoardError("the BA job board sent an answer that can't be read")
NO_TEXT = JobError(f"the job ad '{REF}' has no text")


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        pytest.param(JobsucheError(404, URL), GONE, id="no-such-ad"),
        pytest.param(JobsucheError(None, URL), NO_ANSWER, id="no-answer"),
        pytest.param(JobsucheError(503, URL), HTTP_503, id="other-status"),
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
    answer: bytes | JobsucheError, error: JobError
) -> None:
    with pytest.raises(JobError) as caught:
        await load_job(REF, FakeSource(answer))
    assert type(caught.value) is type(error)
    assert str(caught.value) == str(error)
    # Not even a traceback shows the URL.
    assert URL not in "".join(traceback.format_exception(caught.value))
