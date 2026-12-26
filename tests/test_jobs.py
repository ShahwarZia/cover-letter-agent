"""``GET /jobs``, asked over HTTP as the web app does it."""

from collections.abc import Iterator

import pytest
from ba import OTHER_REF, REF, FakeBA
from fastapi.testclient import TestClient

from cover_letter_agent.api.app import create_app
from cover_letter_agent.inputs.load import load_sample

PROFILE = load_sample().profile


@pytest.fixture
def ba() -> FakeBA:
    return FakeBA()


@pytest.fixture
def api(ba: FakeBA) -> Iterator[TestClient]:
    with TestClient(create_app(ba.open, lambda: PROFILE)) as client:
        yield client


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


def test_the_answer_names_only_the_search_terms_that_were_used(ba: FakeBA) -> None:
    terms = ("Vue", "Nuxt", "Node.js", "Python", "Java")
    profile = PROFILE.model_copy(update={"search_terms": terms})
    with TestClient(create_app(ba.open, lambda: profile)) as api:
        used = api.get("/jobs").json()["search"]
    assert used["search_terms"] == ["Vue", "Nuxt", "Node.js", "Python"]
    assert [term for term, _, _ in ba.searches] == used["search_terms"]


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


def test_without_a_city_the_request_has_to_name_a_place(ba: FakeBA) -> None:
    profile = PROFILE.model_copy(update={"city": None})
    with TestClient(create_app(ba.open, lambda: profile)) as api:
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


def test_the_schema_names_each_error(api: TestClient) -> None:
    """The web app makes its types from it."""
    schema = api.get("/openapi.json").json()
    responses = schema["paths"]["/jobs"]["get"]["responses"]
    assert sorted(responses) == ["200", "409", "422", "502"]
    for status in ("409", "502"):
        content = responses[status]["content"]["application/json"]
        assert content["schema"] == {"$ref": "#/components/schemas/Problem"}
