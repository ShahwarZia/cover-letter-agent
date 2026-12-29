"""The time of a station and the gaps. ``test_times.py`` is about the letters."""

from datetime import date

import pytest

from cover_letter_agent.interview.times import (
    Months,
    gaps,
    read_time,
    say_month,
    start_year,
)

TODAY = date(2026, 12, 29)


def _say(time: Months | None) -> str | None:
    """ "~" if a month is missing."""
    if time is None:
        return None
    until = "now" if time.runs else say_month(time.last)
    return f"{say_month(time.first)}..{until}{'' if time.exact else ' ~'}"


@pytest.mark.parametrize(
    ("text", "time"),
    [
        ("03/2021 – 06/2026", "03/2021..06/2026"),
        ("März 2021 bis heute", "03/2021..now"),
        ("2018 – 2021", "01/2018..12/2021 ~"),
        ("2016-2019", "01/2016..12/2019 ~"),
        ("10.2018-03.2021", "10/2018..03/2021"),
        ("01.10.2018 – 31.03.2021", "10/2018..03/2021"),
        ("2019-10 - 2020-03", "10/2019..03/2020"),
        ("2019-10/2020", "01/2019..10/2020 ~"),
        ("03/21 - 06/22", "03/2021..06/2022"),
        ("10/98 - 03/01", "10/1998..03/2001"),
        ("Oct 2018 - Present", "10/2018..now"),
        ("May 2019 to August 2020", "05/2019..08/2020"),
        ("Sept. 2019 bis Dez. 2019", "09/2019..12/2019"),
        ("seit 10/2021", "10/2021..now"),
        ("ab 01.04.2024", "04/2024..now"),
        ("Since 2022", "01/2022..now ~"),
        ("2021 –", "01/2021..now ~"),
        ("Juli 2020 – heute (Teilzeit seit 2022)", "07/2020..now"),
        # The end is planned.
        ("October 2025 – March 2027", "10/2025..12/2026"),
        ("06/2020", None),
        ("2020", None),
        ("06/2022 – 03/2021", None),
        ("", None),
    ],
)
def test_the_time_as_a_cv_writes_it(text: str, time: str | None) -> None:
    assert _say(read_time(text, TODAY)) == time


@pytest.mark.parametrize(
    ("text", "year"),
    [("03/2021 – 06/2026", 2021), ("Mai 2020", 2020), ("2018", 2018), ("", None)],
)
def test_the_year_in_which_a_station_starts(text: str, year: int | None) -> None:
    assert start_year(text) == year


@pytest.mark.parametrize(
    ("times", "found"),
    [
        (
            ["10/2020 – heute", "10/2015 – 09/2018", "10/2018 – 03/2020"],
            ["04/2020..09/2020"],
        ),
        # Something else has filled the time.
        (["10/2015 – 09/2021", "01/2018 – 03/2019", "10/2021 – heute"], []),
        # Without months, a year counts as full.
        (["2015 – 2018", "2019 – 2021", "2023 – heute"], ["01/2022..12/2022"]),
        (["2015 – 2018", "2020 – heute"], ["01/2019..12/2019"]),
        (["2015 – 2019", "2020 – heute"], []),
        # Two months are a normal change of jobs, three aren't.
        (["01/2020 – 03/2020", "06/2020 – heute"], []),
        (["01/2020 – 03/2020", "07/2020 – heute"], ["04/2020..06/2020"]),
        (["01/2020 – 06/2026"], ["07/2026..now"]),
        (["01/2020 – 10/2026"], []),
        ([], []),
    ],
)
def test_the_gaps_between_the_stations(times: list[str], found: list[str]) -> None:
    months = [time for text in times if (time := read_time(text, TODAY))]
    assert [_say(gap) for gap in gaps(months, TODAY)] == found
