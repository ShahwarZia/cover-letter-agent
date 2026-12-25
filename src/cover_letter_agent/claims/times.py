"""Numbers and lengths of time in a text."""

import re
from collections.abc import Sequence
from datetime import date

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

# These two are for normalized text, so for small letters.
_MONTHS = "jan feb mär apr mai jun jul aug sep okt nov dez".split()
# "oktober 2021", "okt. 2021", "10/2021", "2021"
_DATE = re.compile(
    rf"(?<!\w)(?:({'|'.join(_MONTHS)})[a-z]*\.? |(\d\d?)[./])?((?:19|20)\d\d)(?!\w)"
)
# "von 2022 bis heute" and "seit 2022", but not "seit 2022 bis 2025"
_UNTIL_TODAY = re.compile(r"\bbis (?:heute|jetzt)\b|\bseit\b(?!.*\bbis (?!zu\b))")


def lengths(text: str) -> dict[str, Length]:
    """By their words in the text: "vier Jahren" is 4 years."""
    return {
        match.group(): (_count(match.group(1)), "year" if match["year"] else "month")
        for match in _LENGTH.finditer(text)
    }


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


def numbers(text: str) -> list[str]:
    """Without the lengths of time. 1.000 and 1000 are the same number."""
    rest = _LENGTH.sub(" ", text)
    rest = re.sub(r"(?<=\d)\.(?=\d{3}(?!\d))", "", rest)
    return re.findall(r"(?<!\w)\d+(?:,\d+)?(?!\w)", rest)


def _count(word: str) -> int:
    return int(word) if word.isdigit() else _COUNTS[word]


def _months(fact: str, today: date) -> range:
    """From the first to the last date in a fact, counted from year 0.

    If a date has no month, only the years count: 2022 to 2025 is 3 years.
    """
    plain = normalize(fact)
    dates = [
        (int(year), _MONTHS.index(name) + 1 if name else int(number or 0))
        for name, number, year in _DATE.findall(plain)
    ]
    if _UNTIL_TODAY.search(plain):
        dates.append((today.year, today.month))
    if len(dates) < 2:
        return range(0)
    (first_year, first_month), (last_year, last_month) = min(dates), max(dates)
    if any(month == 0 for _, month in dates):
        return range(first_year * 12, last_year * 12)
    # The last month counts too: January to December is a whole year.
    return range(first_year * 12 + first_month, last_year * 12 + last_month + 1)
