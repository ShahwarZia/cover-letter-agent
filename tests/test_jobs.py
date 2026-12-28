"""The job list and one job ad, asked over HTTP as the web app does it."""

import json
from collections.abc import Iterator
from dataclasses import replace

import pytest
from ba import OTHER_REF, REF, FakeBA, job_ad, local_client
from fastapi.testclient import TestClient

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import my_sources
from cover_letter_agent.paths import profile_file

pytestmark = pytest.mark.usefixtures("sample_files")


@pytest.fixture
def ba() -> FakeBA:
    return FakeBA()


@pytest.fixture
def api(ba: FakeBA) -> Iterator[TestClient]:
    with local_client(create_app(replace(my_sources(), open_board=ba.open))) as client:
        yield client


def _change_profile(**fields: object) -> None:
    """The API reads the file at each request, so a change counts at once."""
    profile = json.loads(profile_file().read_text())
    profile_file().write_text(json.dumps(profile | fields))


def test_the_search_and_the_order_come_from_my_profile(
    ba: FakeBA, api: TestClient
) -> None:
    answer = api.get("/jobs")
    assert answer.status_code == 200
    assert answer.json() == {
        "search": {
            "search_terms": ["Softwareentwickler", "Frontend Entwickler"],
            "where": "Berlin",
            "radius_km": 25,
        },
        "counts": {
            "searches": 2,
            "failed_searches": 0,
            "found": 2,
            "read": 2,
            "failed": 0,
            "gone": 0,
            "not_read": 0,
            "more_on_board": 0,
        },
        "jobs": [
            {
                "ref": REF,
                "title": "Softwareentwickler (m/w/d)",
                "employer": "Beispiel GmbH",
                "city": "Berlin",
                "skill_hits": ["Vue 3", "TypeScript"],
                "prescore": "2 of 5",
                "languages": [
                    {
                        "language": "English",
                        "required_level": "C2",
                        "optional": False,
                        "verdict": "gap",
                    }
                ],
                "link": f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{REF}",
            },
            {
                "ref": OTHER_REF,
                "title": "Softwareentwickler (m/w/d)",
                "employer": "Beispiel GmbH",
                "city": "Berlin",
                "skill_hits": [],
                "prescore": "0 of 5",
                "languages": [],
                "link": f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{OTHER_REF}",
            },
        ],
    }
    assert ba.searches == [
        ("Softwareentwickler", "Berlin", 25),
        ("Frontend Entwickler", "Berlin", 25),
    ]


def test_a_value_counts_only_for_its_request(ba: FakeBA, api: TestClient) -> None:
    url = "/jobs?search_terms=Vue&search_terms=%20Nuxt%20&where=Ulm&radius_km=50"
    assert api.get(url).json()["search"] == {
        "search_terms": ["Vue", "Nuxt"],
        "where": "Ulm",
        "radius_km": 50,
    }
    assert ba.searches == [("Vue", "Ulm", 50), ("Nuxt", "Ulm", 50)]

    assert api.get("/jobs?radius_km=0").json()["search"] == {
        "search_terms": ["Softwareentwickler", "Frontend Entwickler"],
        "where": "Berlin",
        "radius_km": 0,
    }


def test_the_answer_names_only_the_search_terms_that_were_used(
    ba: FakeBA, api: TestClient
) -> None:
    _change_profile(search_terms=["Vue", "Nuxt", "Node.js", "Python", "Java"])
    used = api.get("/jobs").json()["search"]
    assert used["search_terms"] == ["Vue", "Nuxt", "Node.js", "Python"]
    assert [term for term, _, _ in ba.searches] == used["search_terms"]


@pytest.mark.parametrize(
    ("terms", "sizes"),
    [(["Vue"], [100]), (["Vue", "Nuxt", "Python"], [33] * 3), (["Vue"] * 4, [25] * 4)],
)
def test_the_search_terms_share_the_results(
    ba: FakeBA, api: TestClient, terms: list[str], sizes: list[int]
) -> None:
    assert api.get("/jobs", params={"search_terms": terms}).status_code == 200
    assert ba.sizes == sizes


def test_a_search_reads_up_to_100_ads(ba: FakeBA, api: TestClient) -> None:
    """And it says how many more the job board has."""
    refs = [f"10000-{number}-S" for number in range(100)]
    ba.ads = {ref: job_ad(ref, "Vue 3") for ref in refs}
    hits = [json.loads(ad) for ad in ba.ads.values()]
    ba.found = json.dumps(
        {"maxErgebnisse": 300, "page": 1, "size": 100, "ergebnisliste": hits}
    ).encode()
    answer = api.get("/jobs?search_terms=Vue").json()
    assert {job["ref"] for job in answer["jobs"]} == set(refs)
    assert answer["counts"]["more_on_board"] == 200


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("&".join(["search_terms=Vue"] * 5), id="five-terms"),
        pytest.param("search_terms=V", id="short-term"),
        pytest.param("where=U", id="short-place"),
        pytest.param("radius_km=101", id="far-away"),
    ],
)
def test_a_wrong_value_costs_no_search(ba: FakeBA, api: TestClient, query: str) -> None:
    assert api.get(f"/jobs?{query}").status_code == 422
    assert ba.searches == []


def test_without_a_city_the_request_has_to_name_a_place(
    ba: FakeBA, api: TestClient
) -> None:
    _change_profile(city=None)
    answer = api.get("/jobs")
    assert ba.searches == []
    assert api.get("/jobs?where=Ulm").status_code == 200
    assert answer.status_code == 409
    assert answer.json() == {
        "detail": "your profile has no city, so say where to search"
    }


def test_a_search_that_finds_nothing_is_no_error(ba: FakeBA, api: TestClient) -> None:
    ba.found = b'{"maxErgebnisse": 0, "page": 1, "size": 25}'
    answer = api.get("/jobs")
    assert (answer.status_code, answer.json()["jobs"]) == (200, [])


def test_one_odd_ad_hides_no_other_job(ba: FakeBA, api: TestClient) -> None:
    ba.ads[REF] = b"{}"
    answer = api.get("/jobs").json()
    assert [job["ref"] for job in answer["jobs"]] == [OTHER_REF]
    assert (answer["counts"]["read"], answer["counts"]["failed"]) == (1, 1)


def test_no_usable_answer_is_an_error_and_not_an_empty_list(
    ba: FakeBA, api: TestClient
) -> None:
    ba.ads = dict.fromkeys(ba.ads, b"{}")  # the searches work, but no ad can be read
    no_ad = api.get("/jobs")
    ba.found = b"{}"  # the searches can't be read either
    no_search = api.get("/jobs")
    ba.status = 503
    down = api.get("/jobs")
    for answer in (no_ad, no_search, down):
        assert answer.status_code == 502
        assert answer.json() == {"detail": "the job board gave no usable answer"}


def test_one_ad_has_its_text_and_what_it_asks_for(ba: FakeBA, api: TestClient) -> None:
    answer = api.get(f"/jobs/{REF}")
    assert answer.status_code == 200
    assert answer.json() == {
        "ref": REF,
        "title": "Softwareentwickler (m/w/d)",
        "employer": "Beispiel GmbH",
        "city": "Berlin",
        "link": f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{REF}",
        "external_url": None,
        "skill_hits": ["Vue 3", "TypeScript"],
        "languages": [
            {
                "language": "English",
                "required_level": "C2",
                "optional": False,
                "verdict": "gap",
                "sentence": "Sehr gutes Englisch (C2).",
            }
        ],
        "ad_text": "Softwareentwickler (m/w/d)\n"
        "Vue 3 und TypeScript. Sehr gutes Englisch (C2).",
        "truncated": False,
    }
    assert ba.searches == []


@pytest.mark.parametrize("slash", ["/", "%2F"])
def test_a_reference_number_can_have_a_slash(
    ba: FakeBA, api: TestClient, slash: str
) -> None:
    """Some real ones do. Browsers send it as %2F."""
    ba.ads["10000-123456/7_89AB-S"] = ba.ads[REF]
    answer = api.get(f"/jobs/10000-123456{slash}7_89AB-S")
    assert answer.status_code == 200
    assert answer.json()["ref"] == "10000-123456/7_89AB-S"


def test_an_ad_that_is_gone(ba: FakeBA, api: TestClient) -> None:
    del ba.ads[REF]
    answer = api.get(f"/jobs/{REF}")
    assert answer.status_code == 404
    assert answer.json() == {"detail": "there is no such job ad, or it is gone"}


def test_an_ad_that_the_job_board_cant_give(ba: FakeBA, api: TestClient) -> None:
    ba.ads[REF] = b"{}"
    odd = api.get(f"/jobs/{REF}")
    ba.status = 503
    down = api.get(f"/jobs/{REF}")
    for answer in (odd, down):
        assert answer.status_code == 502
        assert answer.json() == {"detail": "the job board gave no usable answer"}
