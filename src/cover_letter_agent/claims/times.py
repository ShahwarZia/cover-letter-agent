"""Numbers and lengths of time in a text."""

import re
from collections.abc import Sequence
from datetime import date
from functools import lru_cache

from job_match_agent.text import normalize

type Length = tuple[int, str]  # (4, "year")

_FROM_TWO = "zwei drei vier fünf sechs sieben acht neun zehn elf zwölf".split()
_COUNTS = {"ein": 1, "einem": 1, "eines": 1} | {
    word: count for count, word in enumerate(_FROM_TWO, start=2)
}
_COUNTS |= {word.capitalize(): count for word, count in _COUNTS.items()}
# "vier Jahre", "4 Jahren", "vierjährige", "Sechs Monate"
_LENGTH = re.compile(
    rf"(?<![\w,])(\d+|{'|'.join(_COUNTS)})[ -]?"
    r"(?:(?P<year>Jahr(?:e|en|es|s)?|jährig\w*)|[Mm]onat(?:e|en|s|ig\w*)?)\b"
)

MONTH_NAME = (
    r"(?:(?:Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November"
    r"|Dezember)(?!\w)|(?:Jan|Feb|Mär|Apr|Aug|Sept?|Okt|Nov|Dez)\.)"
)
# The day in "ab dem 1. April 2027"
_DAY = re.compile(rf"\b\d\d?\. ?(?={MONTH_NAME})")

# All below is for normalized text, so for small letters and "ss" instead of "ß".
_MONTHS = "jan feb mär apr mai jun jul aug sep okt nov dez".split()
# "oktober 2021", "okt. 2021", "10/2021", "2021"
_DATE_PARTS = rf"(?:({'|'.join(_MONTHS)})[a-z]*\.? |(\d\d?)[./])?((?:19|20)\d\d)(?!\w)"
_DATE = re.compile(rf"(?<!\w){_DATE_PARTS}")
# What can stand in front of the date: "bis zum 30. Juni 2024", "bis Ende 2024"
_BEFORE_A_DATE = (
    r"(?:(?:zum|zur|dem|den|das|des|der|ende|anfang|mitte|einschliesslich|einschl\."
    r"|inklusive|inkl\.|frühjahr|frühling|sommer|herbst|winter|jahr|jahres"
    r"|jahresende|voraussichtlich) )*"
    r"(?:\d\d?\. ?(?=\d\d?\.|[a-z]))?"  # the day
)
# The same in a text as you read it, not normalized.
_WITH_MONTH = re.compile(
    rf"(?<!\w)(?:{MONTH_NAME} ?|(?:0?[1-9]|1[0-2])[./])(?:19|20)\d\d(?!\w)"
)
# The "06." in "06.2021", and the "01.06." in "01.06.2021"
_MONTH_NUMBER = re.compile(
    r"(?<!\w)(?:\d\d?\.)?(?:0?[1-9]|1[0-2])[./](?=(?:19|20)\d\d(?!\w))"
)
_SINCE = re.compile(r"\bseit\b")
_SINCE_DATE = re.compile(rf"\bseit {_BEFORE_A_DATE}{_DATE_PARTS}")
# Only with a date: "bis auf eine Sekunde" is no end of a job.
_END_DATE = re.compile(rf"\bbis {_BEFORE_A_DATE}{_DATE_PARTS}")
_UNTIL_TODAY = re.compile(r"\bbis (?:heute|jetzt)\b")


def lengths(text: str) -> dict[str, Length]:
    """By their words in the text: "vier Jahren" is 4 years."""
    return dict(_lengths(text))


# The caches return tuples, because everybody who asks gets the same object.
@lru_cache(maxsize=5_000)
def _lengths(text: str) -> tuple[tuple[str, Length], ...]:
    return tuple(
        (match.group(), (_count(match.group(1)), "year" if match["year"] else "month"))
        for match in _LENGTH.finditer(text)
    )


def lengths_shown(
    facts: Sequence[str], jobs: Sequence[str], today: date
) -> set[Length]:
    """In words, or counted from the dates of one fact or of all jobs together."""
    shown = {length for fact in facts for length in lengths(fact).values()}
    # In a set, the time that two jobs share counts once.
    all_jobs = {month for job in jobs for month in _months(job, today)}
    for months in (all_jobs, *(_months(fact, today) for fact in facts)):
        shown |= {(len(months), "month"), (len(months) // 12, "year")}
    return shown


def month_dates(text: str) -> set[tuple[int, int]]:
    """Year and month of each date that names a month: "Juni 2027", "06/2027"."""
    dates = (_when(*parts) for parts in _DATE.findall(normalize(text)))
    return {(year, month) for year, month in dates if month}


def dates_with_month(text: str) -> list[str]:
    """As they stand in the text: "Juni 2021", "06/2021"."""
    return [match.group() for match in _WITH_MONTH.finditer(text)]


def without_months(text: str) -> str:
    """ "06/2021" becomes "2021", so that the 06 is no number of its own."""
    return _MONTH_NUMBER.sub("", text)


def has_period(fact: str, today: date) -> bool:
    """It says from when to when."""
    return len(_months(fact, today)) > 0


def has_end(fact: str, today: date) -> bool:
    """It says when it ended, and that was before today."""
    plain = normalize(fact)
    ends = [_when(*match.groups()) for match in _END_DATE.finditer(plain)]
    if not ends or _until_today(plain):
        return False
    return max(ends) < (today.year, today.month)  # without a month it is 0


def numbers(text: str) -> dict[str, str]:
    """By their words in the text: "1.000" is the number 1000.

    Without the lengths of time, and without the day of a date.
    """
    return {words: words.replace(".", "") for words in _numbers(text)}


@lru_cache(maxsize=5_000)
def _numbers(text: str) -> tuple[str, ...]:
    rest = _DAY.sub(" ", _LENGTH.sub(" ", text))
    return tuple(re.findall(r"(?<!\w)\d+(?:\.\d{3}(?!\d))*(?:,\d+)?(?!\w)", rest))


def _count(word: str) -> int:
    return int(word) if word.isdigit() else _COUNTS[word]


def _when(name: str, number: str, year: str) -> tuple[int, int]:
    """The year and the month of a date. The month is 0 if the date has none."""
    return int(year), _MONTHS.index(name) + 1 if name else int(number or 0)


def _until_today(plain: str) -> bool:
    """ "seit 2022" counts until today, but not if the text names a later end.

    "von 2021 bis 2025, seit 2024 in Vollzeit" has ended. In "bis 2021, seit 2021 fest
    angestellt" the second job still runs.
    """
    if _UNTIL_TODAY.search(plain):
        return True
    if not _SINCE.search(plain):
        return False
    ends = [_when(*match.groups()) for match in _END_DATE.finditer(plain)]
    if not ends:
        return True
    starts = [_when(*match.groups()) for match in _SINCE_DATE.finditer(plain)]
    if not starts:
        return False  # "seit dem Studium, bis 2024": nothing to compare the end with
    (end_year, end_month), (year, month) = max(ends), max(starts)
    return end_year < year or (end_year == year and not 0 < month < end_month)


@lru_cache(maxsize=5_000)
def _months(fact: str, today: date) -> range:
    """From the first to the last date in a fact, counted from year 0.

    If a date has no month, only the years count: 2022 to 2025 is 3 years.
    """
    plain = normalize(fact)
    dates = [_when(*parts) for parts in _DATE.findall(plain)]
    if _until_today(plain):
        dates.append((today.year, today.month))
    if len(dates) < 2:
        return range(0)
    (first_year, first_month), (last_year, last_month) = min(dates), max(dates)
    if any(month == 0 for _, month in dates):
        return range(first_year * 12, last_year * 12)
    # The last month counts too: January to December is a whole year.
    return range(first_year * 12 + first_month, last_year * 12 + last_month + 1)
