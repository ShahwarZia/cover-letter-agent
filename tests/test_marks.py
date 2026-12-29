"""What the model has added to my answers. They are typed quickly, in any language."""

from datetime import date

import pytest

from cover_letter_agent.inputs.load import load_sample
from cover_letter_agent.inputs.me import Place
from cover_letter_agent.interview.career import Station
from cover_letter_agent.interview.check import find_marks

TODAY = date(2026, 12, 29)
PROFILE = load_sample().profile
JOB = Station(
    kind="work",
    title="Softwareentwicklerin",
    place="Muster Praxissoftware GmbH",
    time="03/2021 – 06/2026",
    lines=("Kalender für Praxen", "PDF-Import mit Python", "Seit 2023 ein Chat"),
)
SAID = (
    "hab da so ein Tool gemacht, das liest Rechnungen aus PDFs, spart viel Zeit",
    "we were 3 people, i did the import, around 200 invoices a month",
    "used by two offices for two years, 1,500 users",
)


def _marks(
    sentence: str, station: Station | None = JOB, said: tuple[str, ...] = SAID
) -> list[tuple[str, str]]:
    if station is None:
        place = Place(kind="about_me")
    elif station.kind == "work":
        place = Place(kind="work", employer=station.employer)
    else:
        place = Place(kind=station.kind)
    marks = find_marks(sentence, said, station, place, PROFILE, TODAY)
    assert all(mark.words in sentence for mark in marks)
    return [(mark.words, mark.reason) for mark in marks]


@pytest.mark.parametrize(
    "sentence",
    [
        "Ich habe ein Programm geschrieben, das Rechnungen aus PDFs liest (Python).",
        "Das Programm liest etwa 200 Rechnungen im Monat.",
        "Zwei Praxen benutzen es seit zwei Jahren.",
        "2 Praxen und 1.500 Personen benutzen es.",
        "Wir waren 3 Personen, und ich habe den Import gebaut.",
        "Von 2021 bis 2026 habe ich als Softwareentwicklerin bei der Muster "
        "Praxissoftware GmbH gearbeitet.",
        "Von 03/2021 bis 06/2026 war ich dort, also von März 2021 bis Juni 2026.",
        "Ich habe fünf Jahre lang Python benutzt.",
        "Seit 2023 gibt es einen Chat.",
    ],
)
def test_what_i_have_said_gets_no_mark(sentence: str) -> None:
    assert _marks(sentence) == []


@pytest.mark.parametrize(
    ("sentence", "marks"),
    [
        ("Damit sparen die Praxen 50 % Zeit.", {"50": "50 is not in your answers"}),
        (
            "Ich habe den Import mit Docker und FastAPI gebaut.",
            {
                "Docker": "Docker is not in your answers",
                "FastAPI": "FastAPI is not in your answers",
            },
        ),
        ("Seit 2019 arbeite ich dort.", {"2019": "2019 is not in your answers"}),
        ("Ich habe einen Master.", {"Master": "Master is not in your answers"}),
        (
            "Ich habe acht Jahre lang Python benutzt.",
            {"acht Jahre": '"acht Jahre" doesn\'t follow from your answers'},
        ),
        # Each number stands in the CV, but not together.
        (
            "Ich war von März 2021 bis Juni 2021 dort.",
            {"Juni 2021": "Juni 2021 is not in your answers"},
        ),
        (
            "Ich war von 04/2021 bis 06/2026 dort.",
            {"04/2021": "04/2021 is not in your answers"},
        ),
        (
            "Ich war von Juni 2021 bis März 2026 dort.",
            {
                "Juni 2021": "Juni 2021 is not in your answers",
                "März 2026": "März 2026 is not in your answers",
            },
        ),
    ],
)
def test_what_the_model_has_added_gets_a_mark(
    sentence: str, marks: dict[str, str]
) -> None:
    assert _marks(sentence) == [*marks.items()]


@pytest.mark.parametrize("typed", ["5 jahre", "fünf jahre", "seit 5 jahren"])
def test_a_length_of_time_in_small_letters(typed: str) -> None:
    said = (f"{typed} erfahrung",)
    assert _marks("Ich habe fünf Jahre Erfahrung.", None, said) == []
    [(words, _)] = _marks("Ich habe sieben Jahre Erfahrung.", None, said)
    assert words == "sieben Jahre"


@pytest.mark.parametrize(
    ("typed", "month"),
    [
        ("im mai 2024", "Mai"),
        ("in may 2024", "Mai"),
        ("March 2024", "März"),
        ("since june 2024", "Juni"),
        ("oct 2024", "Oktober"),
        ("in dec. 2024", "Dezember"),
    ],
)
def test_a_month_in_german_or_english(typed: str, month: str) -> None:
    said = (f"built it {typed}",)
    assert _marks(f"Im {month} 2024 habe ich es gebaut.", None, said) == []
    [(words, _)] = _marks("Im August 2024 habe ich es gebaut.", None, said)
    assert words == "August 2024"


@pytest.mark.parametrize("time", ["01.10.2018 - 31.03.2020", "Oct 2018 - March 2020"])
def test_the_months_of_a_cv(time: str) -> None:
    station = JOB.model_copy(update={"time": time})
    assert _marks("Von Oktober 2018 bis März 2020 war ich dort.", station) == []


def test_what_i_did_with_others() -> None:
    [mark] = _marks("Ich habe den Chat entwickelt.", said=("den chat mitentwickelt",))
    reason = 'it says "entwickelt", but you said "mitentwickelt"'
    assert mark == ("entwickelt", reason)


def test_a_job_that_has_ended() -> None:
    sentence = "Zurzeit arbeite ich als Entwicklerin."
    ended = JOB.model_copy(update={"lines": ()})
    [mark] = _marks(sentence, ended, ("war gut",))
    words = "Zurzeit arbeite ich"
    assert mark == (words, f'it says "{words}", but this job has an end')
    runs = ended.model_copy(update={"time": "03/2021 – heute"})
    assert _marks(sentence, runs, ("war gut",)) == []
    # Without a month, the check counts the years.
    years = ended.model_copy(update={"time": "2021 – 2025"})
    assert len(_marks(sentence, years, ("war gut",))) == 1
    assert _marks("Ich war dort vier Jahre.", years, ("war gut",)) == []


def test_my_degrees() -> None:
    done = Station(
        kind="education", title="B.Sc. Informatik", place="FHX", time="2018 – 2021"
    )
    has_one = "Ich habe einen Bachelor in Informatik an der FHX gemacht."
    assert _marks(has_one, done, ("war gut",)) == []

    runs = Station(kind="education", title="M.Sc. Informatik", time="seit 10/2025")
    assert _marks("Ich mache derzeit meinen Master.", runs, ("ok",)) == []
    # It isn't finished yet.
    [(words, _)] = _marks("Ich habe einen Master.", runs, ("ok",))
    assert words == "Master"
    # In small letters, because it is typed quickly.
    assert _marks("Ich habe einen Bachelor.", runs, ("hab 2019 bachelor",)) == []
    assert len(_marks("Ich habe einen Master.", None, ("bin scrum master",))) == 1


def test_a_skill_of_mine_is_only_a_name_here() -> None:
    """My profile doesn't say that I have used it in this job."""
    profile = PROFILE.model_copy(update={"skills": ("Handarbeit",)})
    place = Place(kind="about_me")
    sentence = "Ich habe das mit Handarbeit gemacht."
    [mark] = find_marks(sentence, ["mit der Hand"], None, place, profile, TODAY)
    assert mark.words == "Handarbeit"


def test_an_own_project_says_so_above_the_sentence() -> None:
    app = Station(kind="own_project", title="RezeptRechner")
    assert _marks("Ich habe eine App gebaut (Vue 3).", app, ("with vue",)) == []


def test_a_sentence_that_is_too_long_for_a_fact() -> None:
    assert _marks("x" * 400) == []
    reason = "it is longer than 400 characters, so it can't be a fact"
    assert _marks("x" * 401) == [("", reason)]
