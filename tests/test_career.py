"""The career from a CV: what the model may write, and what changes with a new CV."""

import json
from collections.abc import Iterator
from dataclasses import replace

import pytest
from ba import FakeBA, local_client
from fastapi.testclient import TestClient
from reader import JOB, STUDIES, VISIBLE, FakeReader

from cover_letter_agent.api.app import create_app
from cover_letter_agent.api.sources import demo_sources, my_sources
from cover_letter_agent.cv.career import extract_career
from cover_letter_agent.cv.compare import gone_stations, new_stations
from cover_letter_agent.interview.career import Career, Station
from cover_letter_agent.llm.client import ServiceError
from cover_letter_agent.paths import career_file

CV = """\
03/2021–06/2026  Softwareentwicklerin
Muster Praxissoftware GmbH, Berlin
• Kalender für Praxen
• PDF-Import mit
  Python
2018 – 2021 B.Sc. Medieninformatik, Hochschule Muster
RezeptRechner, eine App für Rezepte"""
KALENDER = Station(
    kind="work",
    title="Softwareentwicklerin",
    place="Muster Praxissoftware GmbH",
    time="03/2021 – 06/2026",
    lines=("Kalender für Praxen", "PDF-Import mit Python"),
)
DEGREE = Station(kind="education", title="B.Sc. Medieninformatik", time="2018 – 2021")
APP = Station(kind="own_project", title="RezeptRechner")


async def _extract(*stations: object) -> tuple[list[Station], list[str]]:
    reader = FakeReader()
    reader.career = {"stations": stations}
    career, dropped = await extract_career(reader, CV)
    return [*career.stations], [entry.line() for entry in dropped]


def _draft(station: Station, **fields: object) -> dict[str, object]:
    return station.model_dump() | fields


@pytest.mark.anyio
async def test_the_model_only_copies() -> None:
    """Another dash, a line break or a bullet in the CV makes no difference."""
    kalender = _draft(
        KALENDER, lines=["• Kalender für Praxen", "PDF-Import mit Python"]
    )
    # Some models leave out what is empty, or write null.
    app = {"kind": "own_project", "title": "RezeptRechner", "place": None}
    stations, dropped = await _extract(kalender, _draft(DEGREE), app)
    assert stations == [KALENDER, DEGREE, APP]
    assert dropped == []


@pytest.mark.anyio
async def test_what_the_cv_doesnt_show_is_dropped() -> None:
    wrong = _draft(
        KALENDER,
        place="Beispiel AG",
        time="03/2020 – 06/2026",
        lines=["Kalender für Praxen", "Teamleitung", "", "x" * 501, "mara@example.org"],
    )
    stations, dropped = await _extract(
        wrong, _draft(APP, title="WetterApp"), _draft(APP, title=" "), APP.model_dump()
    )
    assert stations == [
        Station(
            kind="work", title="Softwareentwicklerin", lines=("Kalender für Praxen",)
        ),
        APP,
    ]
    assert dropped == [
        'dropped place "Beispiel AG": not in the CV',
        'dropped time "03/2020 – 06/2026": not in the CV',
        'dropped lines "Teamleitung": not in the CV',
        "dropped lines: empty",
        "dropped lines: longer than 500 characters",
        "dropped lines: looks like contact details",
        'dropped title "WetterApp": not in the CV',
        "dropped title: empty",
    ]


@pytest.mark.anyio
async def test_only_a_line_may_look_a_little_different() -> None:
    title = _draft(KALENDER, title="Software-Entwicklerin")
    changed = _draft(
        KALENDER,
        place="Muster Praxis-Software GmbH",
        time="03/2021 06/2026",
        lines=["Kalender für Praxen, PDF-Import mit Python."],
    )
    stations, dropped = await _extract(title, changed)
    assert stations == [
        Station(
            kind="work",
            title="Softwareentwicklerin",
            lines=("Kalender für Praxen, PDF-Import mit Python.",),
        )
    ]
    assert dropped == [
        'dropped title "Software-Entwicklerin": not in the CV',
        'dropped place "Muster Praxis-Software GmbH": not in the CV',
        'dropped time "03/2021 06/2026": not in the CV',
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("line", "kept"),
    [
        ("Teamleitung: Einarbeitung, Code-Reviews", None),
        ("Teamleitung: o Einarbeitung o Code-Reviews", None),
        ("o Einarbeitung", "Einarbeitung"),
        ("- o Code-Reviews.", "Code-Reviews."),
    ],
)
async def test_word_writes_a_bullet_as_the_letter_o(
    line: str, kept: str | None
) -> None:
    """The model leaves it out, or it copies it."""
    reader = FakeReader()
    reader.career = {"stations": [_draft(APP, lines=[line])]}
    cv = "RezeptRechner\n• Teamleitung:\no   Einarbeitung\no\tCode-Reviews"
    career, dropped = await extract_career(reader, cv)
    assert career.stations[0].lines == (kept or line,)
    assert dropped == ()


@pytest.mark.anyio
async def test_a_career_has_limits() -> None:
    words = CV.split()
    names = [" ".join(words[:end]) for end in range(1, 10)]
    stations, dropped = await _extract(
        _draft(APP, lines=[*names, names[0]]), _draft(APP, lines=names[:8])
    )
    assert stations == [APP.model_copy(update={"lines": tuple(names[:8])})]
    assert dropped == ["dropped lines: more than 8", "dropped station: repeated"]

    titles = [
        " ".join(words[start:end])
        for start in range(5)
        for end in range(start + 1, start + 6)
    ]
    many = [_draft(APP, title=title) for title in dict.fromkeys(titles)]
    stations, dropped = await _extract(*many[:21])
    assert len(stations) == 20
    assert dropped == ["dropped station: more than 20"]


@pytest.mark.anyio
async def test_an_answer_in_another_form_is_an_error_without_its_text() -> None:
    with pytest.raises(ServiceError) as caught:
        await _extract({"kind": "Geheim", "title": "Geheim"})
    assert str(caught.value) == (
        "the model's answer has the wrong form: stations.0.kind: Input should be "
        "'work', 'own_project' or 'education'"
    )


def _career(*stations: Station) -> Career:
    return Career(stations=stations)


def _changed(station: Station, **fields: object) -> Station:
    return station.model_copy(update=fields)


@pytest.mark.parametrize(
    "fields",
    [
        {"time": "03/2021 – heute"},  # it has ended
        {"lines": ("Kalender für Praxen",)},  # the CV says more about it
        {"place": "Muster Praxissoftware"},
    ],
)
def test_a_job_in_another_form_replaces_the_old_one(fields: dict[str, object]) -> None:
    """Otherwise I would have the same job twice."""
    old = _changed(KALENDER, **fields)
    saved, found = _career(old, DEGREE), _career(KALENDER, DEGREE)
    assert new_stations(saved, found) == (KALENDER,)
    assert gone_stations(saved, found, CV) == (old,)


@pytest.mark.parametrize(
    "lines",
    [
        # The model has divided the same text in another way.
        ("Kalender für Praxen PDF-Import mit  python",),
        ("Kalender für Praxen.", "PDF-Im-port mit Python."),
    ],
)
def test_the_same_career_has_nothing_new(lines: tuple[str, ...]) -> None:
    same = _changed(KALENDER, lines=lines)
    saved, found = _career(KALENDER), _career(same)
    assert new_stations(saved, found) == gone_stations(saved, found, CV) == ()


def test_only_what_the_cv_doesnt_show_is_gone() -> None:
    """The model sometimes forgets a station."""
    mine = _changed(DEGREE, lines=("Das habe ich selbst geschrieben.",))
    left = Station(kind="work", title="Kellnerin", time="2017 – 2018")
    saved = _career(KALENDER, mine, APP, left)
    assert gone_stations(saved, _career(), CV) == (left,)
    assert new_stations(saved, _career()) == ()


def test_another_job_with_the_same_title_and_year_replaces_nothing() -> None:
    first = Station(kind="work", title="Werkstudentin", place="A", time="2019 – 2020")
    second = _changed(first, place="B")
    cv = "2019 – 2020 Werkstudentin, A\n2019 – 2020 Werkstudentin, B"
    # The model has forgotten the first one, but the second one hasn't changed.
    assert gone_stations(_career(first, second), _career(second), cv) == ()


@pytest.fixture
def reader() -> FakeReader:
    return FakeReader()


@pytest.fixture
def api(reader: FakeReader) -> Iterator[TestClient]:
    sources = replace(
        my_sources(), open_board=FakeBA().open, pick_reader=lambda: reader
    )
    with local_client(create_app(sources)) as client:
        yield client


def test_a_saved_career_is_compared_with_the_next_cv(api: TestClient) -> None:
    missing = api.get("/career")
    assert missing.status_code == 409
    assert missing.json() == {
        "detail": "there is no career yet, make one from your CV first"
    }
    old = {"stations": [JOB | {"time": "2022 – heute"}, STUDIES]}
    answer = api.put("/career", json=old)
    assert (answer.status_code, answer.json()) == (200, old)
    assert api.get("/career").json() == json.loads(career_file().read_bytes()) == old

    draft = api.post("/profile/draft", json={"text": VISIBLE}).json()["career"]
    assert draft == {
        "career": old,
        "new": [JOB],
        "gone": [old["stations"][0]],
        "left_out": [],
    }
    assert api.get("/career").json() == old  # a draft saves nothing


def test_without_a_career_i_still_get_my_profile(
    api: TestClient, reader: FakeReader, caplog: pytest.LogCaptureFixture
) -> None:
    """My saved career has to stay too, so this isn't an empty one."""
    reader.career = {"stations": "Geheim"}
    answer = api.post("/profile/draft", json={"text": VISIBLE})
    assert answer.status_code == 200
    assert answer.json()["profile"]["skills"] == ["Vue 3", "Rust"]
    assert answer.json()["career"] is None
    [message] = caplog.messages
    assert message.startswith("no career: the model's answer has the wrong form: ")
    assert "Geheim" not in message


def test_a_damaged_career_stops_nothing_and_is_kept(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    career_file().write_text('{"stations": [{"kind": "Geheim"')
    draft = api.post("/profile/draft", json={"text": VISIBLE}).json()["career"]
    assert draft["career"]["stations"] == [JOB, STUDIES]
    assert (draft["new"], draft["gone"]) == ([], [])
    assert career_file().with_suffix(".broken").exists()
    [message] = caplog.messages
    assert message.startswith(f"{career_file()}: ")
    assert message.endswith("It is career.broken now, so read your CV again")
    assert "Geheim" not in message


def test_a_career_that_cant_be_written_says_so(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    career_file().mkdir()  # nothing can be written over a folder
    answer = api.put("/career", json={"stations": []})
    assert answer.status_code == 500
    assert answer.json() == {
        "detail": "your career can't be saved, the terminal says why"
    }
    [message] = caplog.messages
    assert message.startswith(f"{career_file()}: cannot write the file (")
    # Not even the first half of the new file stays.
    assert [file.name for file in career_file().parent.glob("career*")] == [
        "career.json"
    ]


def test_a_wrong_career_is_not_repeated_in_the_error(api: TestClient) -> None:
    answer = api.put("/career", json={"stations": [JOB | {"title": "Geheim" * 20}]})
    assert answer.status_code == 422
    assert "Geheim" not in answer.text
    assert not career_file().exists()


@pytest.mark.usefixtures("demo_letters")
def test_the_demo_has_a_career_file_of_its_own() -> None:
    app = create_app(demo_sources())
    with local_client(app) as api:
        assert api.put("/career", json={"stations": [JOB]}).status_code == 200
        assert api.get("/career").json() == {"stations": [JOB]}
        assert app.state.files.career.exists()
    assert not career_file().exists()
    assert not app.state.files.career.exists()
