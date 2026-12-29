"""What the model has added to your answers: a number, a technology, a degree, a time.

The same check as for a letter. Your answers and the lines of your CV stand in the
place of your facts. It can't find a wrong claim without such a word, for example
"geleitet" for "mitgearbeitet". So the page shows your own words next to each sentence.
"""

import re
from collections.abc import Iterator, Sequence
from datetime import date

from job_match_agent.profile import Profile

from cover_letter_agent.claims.compare import Comparison, Found
from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.load import Inputs
from cover_letter_agent.inputs.me import MAX_FACT, Contact, Me, Place
from cover_letter_agent.interview.career import Station
from cover_letter_agent.interview.times import read_time, say_month
from cover_letter_agent.interview.topics import Mark
from cover_letter_agent.writer.types import Paragraph

_SMALL = "one two three four five six seven eight nine ten eleven twelve".split()
_GERMAN = "ein zwei drei vier fünf sechs sieben acht neun zehn elf zwölf".split()
_COUNTS = {
    word: number
    for words in (_SMALL, _GERMAN)
    for number, word in enumerate(words, start=1)
}
_COUNT = re.compile(rf"(?i)\b({'|'.join(_COUNTS)})\b")
_ENGLISH_LENGTH = re.compile(r"(?i)\b(\d+)[ -](year|month)s?\b")
# The other months begin with the same three letters in both languages.
_ENGLISH_MONTHS = {"mar": "März", "may": "Mai", "oct": "Oktober", "dec": "Dezember"}
_ENGLISH_MONTH = re.compile(
    r"(?i)\b(mar(?:ch)?|may|oct(?:ober)?|dec(?:ember)?)\b\.?(?= (?:19|20)\d\d)"
)
_SHORT_DEGREES = {
    "Bachelor": re.compile(r"\bB\. ?(?:Sc|A|Eng|Ed)\b\.?|\b(?:BSc|BEng)\b"),
    "Master": re.compile(r"\bM\. ?(?:Sc|A|Eng|Ed)\b\.?|\b(?:MSc|MEng)\b"),
    "Diplom": re.compile(r"\bDipl\."),
}
_DEGREE = re.compile(r"(?i)(?<!scrum )\b(?:bachelor|master|diplom|promotion)")
# The check of the letters wants both, but it reads neither for this.
_NO_JOB = Job.model_construct(ref="", title="", employer="", text="")
_NOBODY = Contact.model_construct(name="", street="", city="", email="", phone="")


def find_marks(
    sentence: str,
    said: Sequence[str],
    station: Station | None,
    place: Place,
    profile: Profile,
    today: date,
) -> tuple[Mark, ...]:
    """``said``: your answers of this topic, and what else counts as said by you."""
    texts = [*map(in_german, said), *(_from_cv(station, today) if station else ())]
    facts = {f"F{number}": text for number, text in enumerate(texts, start=1)}
    # model_construct() skips the validation, because an answer can be longer than a
    # fact. Your skills only say which words are technologies. They don't show that you
    # have used one here.
    me = Me.model_construct(
        contact=_NOBODY, facts=facts, places=dict.fromkeys(facts, place)
    )
    skills = profile.model_copy(update={"languages": ()})
    inputs = Inputs.model_construct(job=_NO_JOB, profile=skills, me=me)
    found = Comparison(inputs, today).claims(
        Paragraph(facts=tuple(facts), text=sentence), is_first=False, is_yours=True
    )
    marks = [mark for one in found if (mark := _mark(one)) is not None]
    if len(sentence) > MAX_FACT:
        reason = f"it is longer than {MAX_FACT} characters, so it can't be a fact"
        marks.append(Mark(reason=reason))
    return tuple(dict.fromkeys(marks))


def _mark(found: Found) -> Mark | None:
    """With a reason of its own: those of the letters name facts that nobody knows."""
    match found.kind:
        case "technology" | "number" | "date" | "degree":
            reason = f"{found.words} is not in your answers"
        case "time":
            reason = f'"{found.words}" doesn\'t follow from your answers'
        case "part":
            reason = f'it says "{found.words}", but you said "mitentwickelt"'
        case "" if found.words:
            reason = f'it says "{found.words}", but this job has an end'
        case _:
            # About the place. You see that one above the sentence.
            return None
    return Mark(words=found.words, reason=reason)


def in_german(text: str) -> str:
    """An answer, and once more in words that the check knows.

    It is made for German facts. So without this, "two years" and "1,000 invoices"
    would show nothing, and each true sentence would get a mark.
    """
    digits = _COUNT.sub(lambda found: str(_COUNTS[found[1].lower()]), text)
    digits = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", ".", digits)
    for name, short in _SHORT_DEGREES.items():
        digits = short.sub(name, digits)
    digits = _ENGLISH_MONTH.sub(
        lambda found: _ENGLISH_MONTHS[found[1][:3].lower()], digits
    )
    digits = _DEGREE.sub(lambda found: found.group().capitalize(), digits)
    # You type "5 jahre", and the check knows only "5 Jahre".
    digits = re.sub(r"\bjahr(?=e?n?\b)", "Jahr", digits)
    names = {"year": "Jahre", "month": "Monate"}
    digits = _ENGLISH_LENGTH.sub(
        lambda found: f"{found[1]} {names[found[2].lower()]}", digits
    )
    return text if digits == text else f"{text}\n{digits}"


def _from_cv(station: Station, today: date) -> Iterator[str]:
    """Each line of its own: two dates in one text would be a length of time."""
    title = in_german(station.title)
    months = read_time(station.time, today)
    if station.kind == "education" and months and months.runs:
        title = f"derzeit {title}".replace("\n", "\nderzeit ")
    time = station.time
    if months:
        first, last = (
            say_month(month) if months.exact else str(month // 12)
            for month in (months.first, months.last)
        )
        # The check finds an end only after "bis", and a CV writes "03/2021 – 06/2026".
        time += f", seit {first}" if months.runs else f", von {first} bis {last}"
    yield title
    yield station.place
    yield time
    yield from map(in_german, station.lines)
