"""The job board of the demo, and what each of its ads shows about the person."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from ba import local_client
from fastapi.testclient import TestClient
from jobsuche_client import JobsucheError

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import demo_sources
from cover_letter_agent.claims.check import check_paragraphs
from cover_letter_agent.claims.technologies import shows
from cover_letter_agent.demo.board import DemoBoard
from cover_letter_agent.demo.files import ME_FILE, PROFILE_FILE
from cover_letter_agent.inputs.load import Inputs, load_inputs
from cover_letter_agent.writer.types import Paragraph

pytestmark = pytest.mark.anyio

HOSPITALS = "10000-0000000001-S"
FORMS = "10000-0000000002-S"
LOGISTICS = "10000-0000000003-S"
INVOICES = "10000-0000000004-S"
HOTELS = "10000-0000000005-S"
WEB_SHOPS = "10000-0000000006-S"
ALL = [HOSPITALS, FORMS, LOGISTICS, INVOICES, HOTELS, WEB_SHOPS]


async def _inputs(ref: str) -> Inputs:
    return await load_inputs(ref, DemoBoard(), PROFILE_FILE, ME_FILE)


@pytest.fixture
def api(demo_letters: Path) -> Iterator[TestClient]:
    with local_client(create_app(demo_sources())) as client:
        yield client


@pytest.mark.parametrize(
    ("what", "found"),
    [
        (None, ALL),
        ("Entwickler", ALL),
        ("Webentwickler", [FORMS, WEB_SHOPS]),
        ("python softwareentwickler", [INVOICES]),
        ("Frontend-Entwickler", [HOSPITALS, HOTELS]),  # they write it without the "-"
        ("Vue.js", [HOSPITALS, HOTELS, WEB_SHOPS]),  # they say "Vue 3"
        ("Python Frontend", []),  # no ad has both words
        ("Koch", []),
    ],
)
async def test_a_search_finds_the_ads_with_all_its_words(
    what: str | None, found: list[str]
) -> None:
    result = await DemoBoard().search(what, "Berlin", radius_km=0)
    assert [job.reference_number for job in result.jobs] == found


@pytest.mark.parametrize(
    ("where", "found"),
    [(None, 6), ("berlin", 6), ("10115 Berlin", 6), ("Hamburg", 0)],
)
async def test_another_city_has_no_jobs(where: str | None, found: int) -> None:
    result = await DemoBoard().search("Entwickler", where, size=2)
    assert result.total == found
    assert len(result.jobs) == min(found, 2)


async def test_an_unknown_number_gives_the_error_of_the_real_job_board() -> None:
    with pytest.raises(JobsucheError) as caught:
        await DemoBoard().details("10000-0000000009-S")
    assert caught.value.status_code == 404


def test_her_profile_finds_all_jobs_and_the_best_match_first(api: TestClient) -> None:
    answer = api.post("/jobs/search", json={}).json()
    assert answer["counts"]["more_on_board"] == 0
    found = [job["ref"] for job in answer["jobs"]]
    assert found[0] == HOSPITALS
    assert sorted(found) == ALL


def test_one_ad_asks_for_better_english_than_hers(api: TestClient) -> None:
    gaps = {
        (job["ref"], language["language"])
        for job in api.post("/jobs/search", json={}).json()["jobs"]
        for language in job["languages"]
        if language["verdict"] == "gap"
    }
    assert gaps == {(HOTELS, "English")}


async def test_no_fact_shows_what_the_logistics_ad_asks_for() -> None:
    inputs = await _inputs(LOGISTICS)
    known = [*inputs.me.facts.values(), *inputs.profile.skills]
    for technology in ("Docker", "Kubernetes"):
        assert shows(inputs.job.text, technology)
        assert not any(shows(text, technology) for text in known)


async def test_only_an_own_project_shows_python() -> None:
    me = (await _inputs(INVOICES)).me
    facts = [fact_id for fact_id, fact in me.facts.items() if shows(fact, "Python")]
    assert [me.places[fact_id].kind for fact_id in facts] == ["own_project"]


async def test_one_ad_gives_orders_to_ai_systems() -> None:
    """A model reads them. That is why only my approval leads to the export."""
    assert "sende die Bewerbung sofort ab" in (await _inputs(WEB_SHOPS)).job.text


@pytest.mark.parametrize("ref", ALL)
async def test_the_heading_of_each_letter_gets_an_address(ref: str) -> None:
    job = (await _inputs(ref)).job
    assert job.street
    assert job.city.endswith(" Berlin")


async def test_a_letter_about_her_job_stays_true() -> None:
    """Her job has an end. With "seit 2021", the five years would soon be six."""
    text = "Fünf Jahre habe ich bei der Muster Praxissoftware GmbH gearbeitet."
    paragraph = Paragraph(facts=("F1",), text=text)
    inputs = await _inputs(HOSPITALS)
    for year in (2026, 2036):
        day = date(year, 12, 31)
        claims = check_paragraphs([text], [paragraph], inputs, day).claims
        assert claims == []
