"""Reads the time of a station as it stands in a CV, and finds the gaps between them.

The code does this and not the model, because a model often miscounts months.
"""

import re
from collections.abc import Sequence
from datetime import date
from typing import NamedTuple

GAP = 2  # months. Up to this, nobody asks: it is a normal change of jobs

_NAMES = {
    name: number
    for number, names in enumerate(
        (
            "jan",
            "feb",
            "mär mar mrz",
            "apr",
            "mai may",
            "jun",
            "jul",
            "aug",
            "sep",
            "okt oct",
            "nov",
            "dez dec",
        ),
        start=1,
    )
    for name in names.split()
}
_YEAR = r"(?:19|20)\d\d"
_DATE = re.compile(
    # 2019-10. It comes first, or the "10" would belong to the next date.
    rf"(?i)(?<!\d)(?P<iso>{_YEAR})-(?P<iso_month>0[1-9]|1[0-2])(?!\d|[/.]\d)"
    # 03/2021, 3.2021 and 01.03.2021
    rf"|(?<!\d)(?:\d{{1,2}}\.)?(?P<number>0?[1-9]|1[0-2])\s?[./-]\s?(?P<of>{_YEAR})(?!\d)"
    rf"|\b(?P<name>{'|'.join(_NAMES)})[a-zä]*\.?\s*(?P<in>{_YEAR})(?!\d)"
    rf"|(?<!\d)(?P<short>0[1-9]|1[0-2])/(?P<two>\d\d)(?![\d/])"
    rf"|(?<!\d)(?P<year>{_YEAR})(?!\d)"
)
_NOW = re.compile(
    r"(?i)\b(?:heute|jetzt|aktuell|laufend|today|present|now|current|ongoing)\b"
)
_SINCE = re.compile(r"(?i)^\W*(?:seit|since|ab|from)\b")
_OPEN = re.compile(r"[–—-]\s*$")  # "2021 –"


class Months(NamedTuple):
    """Counted from the year 0, so that one can calculate with them."""

    first: int
    last: int
    exact: bool = True  # False if one of the dates has no month
    runs: bool = False  # until today


def read_time(text: str, today: date) -> Months | None:
    """None if it says no start and end, for example only "2020" for a degree."""
    dates = _dates(text)
    now = _now(today)
    runs = bool(
        _NOW.search(text)
        or _OPEN.search(text)
        or (_SINCE.search(text) and len(dates) == 1)
    )
    if not dates or (len(dates) == 1 and not runs):
        return None
    (year, month), (end_year, end_month) = dates[0], dates[-1]
    first = year * 12 + (month or 1) - 1
    last = now if runs else end_year * 12 + (end_month or 12) - 1
    exact = month is not None and (runs or end_month is not None)
    return Months(first, min(last, now), exact, runs) if first <= last else None


def start_year(text: str) -> int | None:
    """The first year in it, also if it says no end."""
    dates = _dates(text)
    return dates[0][0] if dates else None


def gaps(times: Sequence[Months], today: date) -> list[Months]:
    """Between two stations, and from the last one until today.

    Without months, a year counts as full. So 2018 to 2019 and then 2020 is no gap: we
    don't know it, and a wrong question is worse than none.
    """
    found: list[Months] = []
    now = _now(today)
    end: int | None = None
    for time in sorted(times):
        if end is not None and time.first - end - 1 > GAP:
            found.append(Months(end + 1, time.first - 1))
        end = time.last if end is None else max(end, time.last)
    if end is not None and now - end > GAP:
        found.append(Months(end + 1, now, runs=True))
    return found


def say_month(months: int) -> str:
    return f"{months % 12 + 1:02}/{months // 12}"


def _now(today: date) -> int:
    return today.year * 12 + today.month - 1


def _dates(text: str) -> list[tuple[int, int | None]]:
    return [_date(found) for found in _DATE.finditer(text)]


def _date(found: re.Match[str]) -> tuple[int, int | None]:
    """Year and month."""
    if found["iso"]:
        return int(found["iso"]), int(found["iso_month"])
    if found["of"]:
        return int(found["of"]), int(found["number"])
    if found["in"]:
        return int(found["in"]), _NAMES[found["name"].lower()]
    if found["two"]:
        two = int(found["two"])
        return two + (1900 if two > 50 else 2000), int(found["short"])
    return int(found["year"]), None
