from datetime import date

import pytest

from cover_letter_agent.claims.times import Length, lengths, lengths_shown, numbers

TODAY = date(2026, 12, 25)


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Ich war vier Jahre dort.", {"vier Jahre": (4, "year")}),
        (
            "Vier Jahre und 4 Jahren",
            {"Vier Jahre": (4, "year"), "4 Jahren": (4, "year")},
        ),
        ("mit zweijähriger Erfahrung", {"zweijähriger": (2, "year")}),
        (
            "Nach einem Jahr und sechs Monaten",
            {
                "einem Jahr": (1, "year"),
                "sechs Monaten": (6, "month"),
            },
        ),
        ("Jedes Jahr zwei Monatsberichte", {}),
        ("1,5 Jahre", {}),  # and not 5 years
        ("e\N{LATIN SMALL LETTER DOTLESS I}n Jahr", {}),  # this must not crash
    ],
)
def test_the_lengths_in_a_text(text: str, found: dict[str, Length]) -> None:
    assert lengths(text) == found


def test_the_numbers_in_a_text() -> None:
    text = "2021 waren es 1.000 Kunden, 24/7 und 1,5 Stunden. Vier Jahre, 3 Jahre, B2B."
    assert numbers(text) == {
        "2021": "2021",
        "1.000": "1000",
        "24": "24",
        "7": "7",
        "1,5": "1,5",
    }


def test_the_day_of_a_date_is_no_number() -> None:
    text = "Ab dem 1. April 2027, bis 30.Sept. 2028, mit Vue 3. Danach 5."
    assert list(numbers(text)) == ["2027", "2028", "3", "5"]


@pytest.mark.parametrize(
    ("fact", "years"),
    [
        ("Von Oktober 2021 bis Dezember 2025 war ich dort.", 4),
        ("Von Januar 2021 bis Dezember 2021 war ich dort.", 1),
        ("Von Feb. 2021 bis Jan. 2023 war ich dort.", 2),
        ("10/2021 bis 08/2025", 3),
        ("Von 2022 bis 2025 war ich dort.", 3),
        ("Von Oktober 2021 bis 2023 war ich dort.", 2),
        ("Seit Januar 2025 bin ich dort.", 2),
        ("Von 2022 bis heute bin ich dort.", 4),
        ("Seit 2022 arbeite ich dort bis zu 40 Stunden.", 4),
        ("Seit 2021 bis 2023 war ich dort.", 2),
        # An end after "seit": the job has ended.
        ("Von 2021 bis 2025 war ich dort, seit 2024 in Vollzeit.", 4),
        ("Seit 2022 war ich dort, bis zum 30. Juni 2024.", 2),
        ("Seit 2022 war ich dort, bis Ende 2024.", 2),
        ("Seit 2022 war ich dort, bis einschließlich Juni 2024.", 2),
        ("Seit 2022 war ich dort, bis zum Sommer 2024.", 2),
        ("Seit 2022 war ich dort, bis 31.12.2024.", 2),
        ("Von April 2020 bis Juni 2024 war ich dort, seit Mai 2022 in Vollzeit.", 4),
        ("Seit dem Studium war ich dort, von 2022 bis 2024.", 2),
        # No end, or only one before "seit": the job still runs.
        ("Seit 2022 bin ich dort und habe es bis auf 1 Sekunde gebracht.", 4),
        ("Von 2020 bis 2022 war ich Werkstudentin, seit 2022 fest angestellt.", 6),
        ("Von 2018 bis 2020 war ich woanders, seit 2022 bin ich dort.", 8),
        ("Das Programm von 2023 läuft noch heute.", 0),
        ("Ich war fünf Jahre dort.", 5),
    ],
)
def test_the_full_years_in_a_fact(fact: str, years: int) -> None:
    assert _years([fact], []) == {0, years}


def test_a_length_in_months() -> None:
    fact = "Von März 2023 bis August 2023 war ich dort."
    assert (6, "month") in lengths_shown([fact], [], TODAY)


def test_the_time_that_two_jobs_share_counts_once() -> None:
    jobs = [
        "Von Januar 2021 bis Dezember 2022 war ich bei Muster Web.",
        "Von Januar 2022 bis Dezember 2023 war ich bei Beispiel Shop.",
    ]
    assert _years(jobs, jobs) == {2, 3}


def test_the_time_between_two_jobs_does_not_count() -> None:
    jobs = ["Von 2015 bis 2017 war ich Koch.", "Seit 2023 bin ich Gärtnerin."]
    assert _years(jobs, jobs) == {2, 3, 5}


def _years(facts: list[str], jobs: list[str]) -> set[int]:
    shown = lengths_shown(facts, jobs, TODAY)
    return {count for count, unit in shown if unit == "year"}
