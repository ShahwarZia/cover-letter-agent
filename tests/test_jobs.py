"""The job list and one job ad, asked over HTTP as the web app does it."""

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from ba import OTHER_REF, REF, FakeBA, job_ad, local_client
from fastapi.testclient import TestClient
from httpx2 import Response  # the answers of TestClient

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import my_sources
from cover_letter_agent.paths import found_jobs_file, profile_file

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


def _search(api: TestClient, **values: object) -> Response:
    return api.post("/jobs/search", json=values)


def test_before_the_first_search_the_list_is_empty(ba: FakeBA, api: TestClient) -> None:
    assert api.get("/jobs").json() == {
        "searched_at": None,
        "search": None,
        "counts": None,
        "jobs": [],
    }
    assert ba.searches == []


def test_the_search_and_the_order_come_from_my_profile(
    ba: FakeBA, api: TestClient
) -> None:
    before = datetime.now(UTC)
    answer = _search(api)
    assert answer.status_code == 200
    searched_at = answer.json()["searched_at"]
    assert before <= datetime.fromisoformat(searched_at) <= datetime.now(UTC)
    assert answer.json() == {
        "searched_at": searched_at,
        "search": {
            "search_terms": ["Softwareentwickler", "Frontend Entwickler"],
            "where": "Berlin",
            "radius_km": 25,
            "is_own": False,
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
                "is_new": False,
                "is_hidden": False,
                "title": "Softwareentwickler (m/w/d)",
                "short_title": "Softwareentwickler",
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
                "is_new": False,
                "is_hidden": False,
                "title": "Softwareentwickler (m/w/d)",
                "short_title": "Softwareentwickler",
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


def test_the_list_is_there_without_a_search_also_after_a_restart(
    ba: FakeBA, api: TestClient
) -> None:
    found = _search(api).json()
    asked = list(ba.searches)
    profile_file().unlink()  # a saved list needs no profile either
    assert api.get("/jobs").json() == found
    with local_client(create_app(replace(my_sources(), open_board=ba.open))) as again:
        assert again.get("/jobs").json() == found
    assert ba.searches == asked


def test_a_value_counts_only_for_its_search(ba: FakeBA, api: TestClient) -> None:
    used = _search(api, search_terms=["Vue", " Nuxt "], where="Ulm", radius_km=50)
    assert used.json()["search"] == {
        "search_terms": ["Vue", "Nuxt"],
        "where": "Ulm",
        "radius_km": 50,
        "is_own": True,
    }
    assert ba.searches == [("Vue", "Ulm", 50), ("Nuxt", "Ulm", 50)]

    assert _search(api, radius_km=0).json()["search"] == {
        "search_terms": ["Softwareentwickler", "Frontend Entwickler"],
        "where": "Berlin",
        "radius_km": 0,
        "is_own": True,
    }


@pytest.mark.parametrize(
    ("values", "is_own"),
    [
        # The form sends all its fields, also if I have changed none of them.
        (
            {
                "search_terms": ["frontend entwickler", "Softwareentwickler"],
                "where": "berlin",
                "radius_km": 25,
            },
            False,
        ),
        ({"search_terms": ["Softwareentwickler"]}, True),
        ({"where": "Ulm"}, True),
        ({"radius_km": 50}, True),
    ],
)
def test_a_search_is_my_own_if_it_differs_from_my_profile(
    api: TestClient, values: dict[str, object], is_own: bool
) -> None:
    assert _search(api, **values).json()["search"]["is_own"] is is_own


def test_the_answer_names_only_the_search_terms_that_were_used(
    ba: FakeBA, api: TestClient
) -> None:
    _change_profile(search_terms=["Vue", "Nuxt", "Node.js", "Python", "Java"])
    used = _search(api).json()["search"]
    assert used["is_own"] is False
    assert used["search_terms"] == ["Vue", "Nuxt", "Node.js", "Python"]
    assert [term for term, _, _ in ba.searches] == used["search_terms"]


@pytest.mark.parametrize(
    ("terms", "sizes"),
    [(["Vue"], [100]), (["Vue", "Nuxt", "Python"], [33] * 3), (["Vue"] * 4, [25] * 4)],
)
def test_the_search_terms_share_the_results(
    ba: FakeBA, api: TestClient, terms: list[str], sizes: list[int]
) -> None:
    assert _search(api, search_terms=terms).status_code == 200
    assert ba.sizes == sizes


def test_a_search_reads_up_to_100_ads(ba: FakeBA, api: TestClient) -> None:
    """And it says how many more the job board has."""
    refs = [f"10000-{number}-S" for number in range(100)]
    ba.ads = {ref: job_ad(ref, "Vue 3") for ref in refs}
    hits = [json.loads(ad) for ad in ba.ads.values()]
    ba.found = json.dumps(
        {"maxErgebnisse": 300, "page": 1, "size": 100, "ergebnisliste": hits}
    ).encode()
    answer = _search(api, search_terms=["Vue"]).json()
    assert {job["ref"] for job in answer["jobs"]} == set(refs)
    assert answer["counts"]["more_on_board"] == 200


@pytest.mark.parametrize(
    "values",
    [
        pytest.param({"search_terms": ["Vue"] * 5}, id="five-terms"),
        pytest.param({"search_terms": ["V"]}, id="short-term"),
        pytest.param({"where": "U"}, id="short-place"),
        pytest.param({"radius_km": 101}, id="far-away"),
    ],
)
def test_a_wrong_value_costs_no_search(
    ba: FakeBA, api: TestClient, values: dict[str, object]
) -> None:
    assert _search(api, **values).status_code == 422
    assert ba.searches == []


def test_without_a_city_the_request_has_to_name_a_place(
    ba: FakeBA, api: TestClient
) -> None:
    _change_profile(city=None)
    answer = _search(api)
    assert ba.searches == []
    assert _search(api, where="Ulm").json()["search"]["is_own"] is True
    assert answer.status_code == 409
    assert answer.json() == {
        "detail": "your profile has no city, so say where to search"
    }


NOTHING = b'{"maxErgebnisse": 0, "page": 1, "size": 25}'


def test_a_search_that_finds_nothing_is_no_error(ba: FakeBA, api: TestClient) -> None:
    _search(api)
    ba.found = NOTHING
    answer = _search(api)
    assert (answer.status_code, answer.json()["jobs"]) == (200, [])
    assert api.get("/jobs").json() == answer.json()


def test_one_odd_ad_hides_no_other_job(ba: FakeBA, api: TestClient) -> None:
    ba.ads[REF] = b"{}"
    answer = _search(api).json()
    assert [job["ref"] for job in answer["jobs"]] == [OTHER_REF]
    assert (answer["counts"]["read"], answer["counts"]["failed"]) == (1, 1)


def test_no_usable_answer_is_an_error_and_not_an_empty_list(
    ba: FakeBA, api: TestClient
) -> None:
    """And the jobs of the last search stay."""
    last = _search(api).json()
    ba.ads = dict.fromkeys(ba.ads, b"{}")  # the searches work, but no ad can be read
    no_ad = _search(api)
    ba.found = b"{}"  # the searches can't be read either
    no_search = _search(api)
    ba.found, ba.broken_term = NOTHING, "Vue"  # nothing for "Cobol", an error for "Vue"
    half = _search(api, search_terms=["Vue", "Cobol"])
    ba.status = 503
    down = _search(api)
    for answer in (no_ad, no_search, half, down):
        assert answer.status_code == 502
        assert answer.json() == {"detail": "the job board gave no usable answer"}
    assert api.get("/jobs").json() == last


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b'{"jobs": [', "Invalid JSON"),
        (b'{"jobs": [{"ref": "10000-1-S"}]}', "jobs.0.title: Field required"),
    ],
)
def test_a_damaged_file_costs_only_a_new_search(
    api: TestClient, caplog: pytest.LogCaptureFixture, content: bytes, reason: str
) -> None:
    """For example after an update of job-match-mcp that has changed a job."""
    empty = api.get("/jobs").json()
    found_jobs_file().write_bytes(content)
    assert api.get("/jobs").json() == empty
    [message] = caplog.messages  # only the terminal says why
    assert message.startswith(f"{found_jobs_file()}: ")
    assert reason in message
    found = _search(api).json()
    assert len(found["jobs"]) == 2
    assert api.get("/jobs").json() == found


def test_a_file_that_cant_be_opened_stops_nothing(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    found_jobs_file().mkdir()
    assert api.get("/jobs").json()["jobs"] == []
    assert caplog.messages == [
        f"{found_jobs_file()}: Is a directory. Search again to replace it"
    ]


def test_a_crash_while_saving_leaves_the_last_list(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    last = _search(api).json()

    def crash(new: Path, file: Path) -> None:
        raise RuntimeError

    with monkeypatch.context() as patch:
        patch.setattr("os.replace", crash)
        with pytest.raises(RuntimeError):
            _search(api, where="Ulm")
    assert api.get("/jobs").json() == last


def test_i_can_take_a_job_off_the_list_and_bring_it_back(
    ba: FakeBA, api: TestClient
) -> None:
    ref = "10000-123456/7_89AB-S"  # some real ones have a slash
    ba.ads[ref] = job_ad(ref, "Vue 3")
    hits = [json.loads(ad) for ad in ba.ads.values()]
    ba.found = json.dumps(
        {"maxErgebnisse": 3, "page": 1, "size": 25, "ergebnisliste": hits}
    ).encode()
    before = _search(api).json()
    asked = list(ba.searches)

    without = api.post("/jobs/hidden", json={"ref": ref, "hidden": True})
    assert without.status_code == 200
    hidden = {job["ref"]: job["is_hidden"] for job in without.json()["jobs"]}
    assert hidden == {REF: False, OTHER_REF: False, ref: True}
    assert api.get("/jobs").json() == without.json()

    again = api.post("/jobs/hidden", json={"ref": ref, "hidden": False})
    assert again.json() == before
    assert ba.searches == asked


def test_a_job_to_hide_needs_both_fields(api: TestClient) -> None:
    for body in ({"ref": REF}, {"hidden": True}, {"ref": " ", "hidden": True}):
        assert api.post("/jobs/hidden", json=body).status_code == 422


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
