"""Which topics an interview has, and what a new CV changes in them."""

from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pytest
from reader import FakeReader

from cover_letter_agent.files import NotSavedError
from cover_letter_agent.inputs.me import Facts, Place
from cover_letter_agent.interview.answers import when_done, when_skipped
from cover_letter_agent.interview.career import Career, Station
from cover_letter_agent.interview.prepare import Known, prepare
from cover_letter_agent.interview.topics import (
    Interview,
    Topic,
    load_interview,
    save_interview,
)
from cover_letter_agent.llm.client import ServiceError

pytestmark = pytest.mark.anyio

TODAY = date(2026, 12, 29)
KALENDER = Station(
    kind="work",
    title="Softwareentwicklerin",
    place="Muster Praxissoftware GmbH, Berlin",
    time="03/2021 – 06/2026",
    lines=("Kalender für 40 Praxen", "PDF-Import mit Python"),
)
SHOP = Station(
    kind="work", title="Aushilfe", place="Beispiel Laden", time="2018 – 03/2020"
)
DEGREE = Station(kind="education", title="B.Sc. Medieninformatik", time="2017")
APP = Station(kind="own_project", title="RezeptRechner")
CAREER = Career(stations=(SHOP, KALENDER, DEGREE, APP))
FACTS = Facts(
    {
        "F1": "Der Import liest 3.000 Rechnungen.",
        "F2": "Ich habe bei der Beispiel AG gearbeitet.",
        "F3": "Ich bin neugierig.",
    },
    {
        "F1": Place(kind="work", employer="Muster Praxissoftware"),
        "F2": Place(kind="work", employer="Beispiel AG"),
        "F3": Place(kind="about_me"),
    },
)
NO_FACTS = Facts({}, {})


@pytest.fixture
def file(tmp_path: Path) -> Path:
    return tmp_path / "interview.json"


def _reader(*questions: Sequence[str]) -> FakeReader:
    """The questions for the first station, for the second one, and so on."""
    reader = FakeReader()
    reader.questions = {
        "stations": [
            {"station": number, "questions": [*some]}
            for number, some in enumerate(questions, start=1)
        ]
    }
    return reader


async def _prepare(
    file: Path,
    reader: FakeReader,
    career: Career = CAREER,
    facts: Facts = NO_FACTS,
    skills: Sequence[str] = (),
) -> Interview:
    interview = await prepare(lambda: reader, Known(career, skills, facts), file, TODAY)
    assert load_interview(file) == interview
    return interview


def _names(interview: Interview) -> list[str]:
    """Each topic in one word, without the one about me."""
    first, *rest = interview.topics
    assert first.kind == "about_me"
    return [
        topic.station.title
        if topic.station
        else f"{topic.gap.start}-{topic.gap.end or ''}"
        if topic.gap
        else topic.kind
        for topic in rest
    ]


def _topic(interview: Interview, title: str) -> Topic:
    return next(t for t in interview.topics if t.station and t.station.title == title)


def _texts(topic: Topic) -> list[str]:
    return [question.text for question in topic.questions]


def _answer(file: Path, topic: Topic, answer: str = "ja") -> None:
    """To the first question of this topic."""
    first, *rest = topic.questions
    answered = first.model_copy(update={"answer": answer})
    changed = topic.model_copy(update={"questions": (answered, *rest)})
    topics = load_interview(file).topics
    new = tuple(changed if old.id == topic.id else old for old in topics)
    save_interview(Interview(topics=new), file)


async def test_a_topic_for_each_station_each_gap_and_the_skills(file: Path) -> None:
    reader = _reader([], ["Wofür war der Import?"])
    interview = await _prepare(
        file, reader, facts=FACTS, skills=["Python", "Docker", "Linux"]
    )
    # The newest one first. The app has no time, so it comes after the others.
    assert _names(interview) == [
        "07/2026-",
        "Softwareentwicklerin",
        "04/2020-02/2021",
        "Aushilfe",
        "B.Sc. Medieninformatik",
        "RezeptRechner",
        "skills",
    ]
    assert [_texts(topic) for topic in interview.topics] == [
        [
            "Introduce yourself in two or three sentences.",
            "What kind of work do you like most, and why?",
            "How do you work? Tell one example.",
        ],
        ["What have you done since 07/2026?"],
        ["Wofür war der Import?"],
        ["What did you do between 04/2020 and 02/2021?"],
        # The model has forgotten these three, and no fact is about them.
        ["What did you do there, and what came out of it?"],
        ["What did you learn there that helps you at work?"],
        ["What is it for, and what did you build yourself?"],
        ["Where did you use Docker and Linux?"],
    ]
    ids = [topic.id for topic in interview.topics]
    assert len({*ids}) == len(ids)


async def test_the_model_gets_my_facts_of_each_station(file: Path) -> None:
    """So it doesn't ask for them again. But not those from elsewhere."""
    reader = _reader()
    await _prepare(file, reader, facts=FACTS)
    [asked] = reader.asked
    assert (
        '<station number="2">\nSoftwareentwicklerin\n'
        "Muster Praxissoftware GmbH, Berlin\n03/2021 – 06/2026\n"
        "- Kalender für 40 Praxen\n- PDF-Import mit Python\n</station>"
    ) in asked
    assert (
        "<facts>\nMuster Praxissoftware (employer):\n"
        "- Der Import liest 3.000 Rechnungen.\n</facts>"
    ) in asked
    assert "Beispiel AG" not in asked
    assert "neugierig" not in asked


async def test_a_question_never_brings_a_number_of_its_own(file: Path) -> None:
    questions = [
        "Did it save 50 % of the time?",
        "What did the 40 offices do with it?",
        "Who sends the 3000 invoices?",
        "  What did the 40 offices\ndo with it? ",
        "What did you do from 3/2021?",
        "x" * 301,
        "",
        "Who tested it?",
    ]
    interview = await _prepare(file, _reader([], questions), facts=FACTS)
    # Three at most.
    assert _texts(_topic(interview, KALENDER.title)) == [
        "What did the 40 offices do with it?",
        "Who sends the 3000 invoices?",
        "What did you do from 3/2021?",
    ]


async def test_a_station_can_need_no_question(file: Path) -> None:
    """Then its topic is empty, and the model isn't asked again."""
    reader = _reader()
    interview = await _prepare(file, reader, facts=FACTS)
    assert _texts(_topic(interview, KALENDER.title)) == []
    assert await _prepare(file, reader, facts=FACTS) == interview
    assert len(reader.asked) == 1


async def test_many_skills_are_several_questions(file: Path) -> None:
    skills = ["A1", "B1", "C1", "D1", "E1", "F1"]
    interview = await _prepare(file, _reader(), skills=skills)
    assert _texts(interview.topics[-1]) == [
        "Where did you use A1, B1, C1, D1 and E1?",
        "Where did you use F1?",
    ]
    _answer(file, interview.topics[-1])
    # B1 stands in a station now, and G1 is new. My answer stays with its question.
    career = Career(stations=(APP.model_copy(update={"lines": ("mit B1 und F1",)}),))
    interview = await _prepare(file, _reader(), career, skills=[*skills, "G1"])
    assert _texts(interview.topics[-1]) == [
        "Where did you use A1, B1, C1, D1 and E1?",
        "Where did you use G1?",
    ]


async def test_skills_that_a_fact_shows_need_no_topic(file: Path) -> None:
    interview = await _prepare(file, _reader(), skills=["Docker"])
    assert interview.topics[-1].kind == "skills"
    facts = Facts({"F1": "Ich nutze Docker."}, {"F1": Place(kind="own_project")})
    interview = await _prepare(file, _reader(), facts=facts, skills=["Docker"])
    assert "skills" not in _names(interview)


async def test_a_new_cv_only_adds_what_is_new(file: Path) -> None:
    before = await _prepare(file, _reader([], ["Wofür?", "Mit wem?"]))
    _answer(file, _topic(before, KALENDER.title))
    before = load_interview(file)

    # The job still runs, it has a new line, and there is a new station.
    longer = KALENDER.model_copy(
        update={
            "time": "03/2021 – heute",
            "lines": ("Kalender für 40", "Praxen", "PDF-Import mit Python", "Chat"),
        }
    )
    course = Station(kind="education", title="Kurs", time="05/2020 – 07/2020")
    career = Career(stations=(longer, course, SHOP, DEGREE, APP))
    reader = _reader(["Wofür war der Chat?"], ["Was hast du gelernt?"])
    after = await _prepare(file, reader, career)

    [asked] = reader.asked
    assert '<station number="1">\nSoftwareentwicklerin' in asked
    assert "- Chat" in asked
    # Not again what it has asked already.
    assert "- PDF-Import" not in asked
    assert "Aushilfe" not in asked
    # No gap until today any more, and the other one begins later.
    assert _names(after) == [
        "Softwareentwicklerin",
        "08/2020-02/2021",
        "Kurs",
        "Aushilfe",
        "B.Sc. Medieninformatik",
        "RezeptRechner",
    ]
    old, new = (_topic(interview, KALENDER.title) for interview in (before, after))
    assert (old.id, new.station) == (new.id, longer)
    assert _texts(new) == ["Wofür?", "Mit wem?", "Wofür war der Chat?"]
    assert new.questions[0].answer == "ja"
    for title in (SHOP.title, DEGREE.title, APP.title):
        assert _topic(after, title) == _topic(before, title)


async def test_other_lines_without_an_answer_give_other_questions(file: Path) -> None:
    before = await _prepare(file, _reader(["Wofür?"]), Career(stations=(KALENDER,)))
    changed = KALENDER.model_copy(update={"lines": ("Kalender für 40 Praxen",)})
    reader = _reader(["Wer nutzt den Kalender?"])
    after = await _prepare(file, reader, Career(stations=(changed,)))
    assert _texts(_topic(after, KALENDER.title)) == ["Wer nutzt den Kalender?"]
    assert _topic(after, KALENDER.title).id == _topic(before, KALENDER.title).id

    # After an answer, a line less changes nothing.
    _answer(file, _topic(after, KALENDER.title))
    none = Career(stations=(changed.model_copy(update={"lines": ()}),))
    after = await _prepare(file, reader, none)
    assert _texts(_topic(after, KALENDER.title)) == ["Wer nutzt den Kalender?"]
    assert len(reader.asked) == 1


async def test_only_what_i_have_answered_stays_after_its_station(file: Path) -> None:
    before = await _prepare(file, _reader())
    _answer(file, _topic(before, SHOP.title))
    [gap] = [t for t in before.topics if t.gap and t.gap.end]
    _answer(file, gap)
    after = await _prepare(file, _reader(), Career(stations=(DEGREE,)))
    # No time counts for the degree, so there is no gap until today either.
    assert _names(after) == ["04/2020-02/2021", SHOP.title, DEGREE.title]


async def test_a_gap_that_has_an_end_now(file: Path) -> None:
    first = Career(stations=(KALENDER,))
    new_job = Station(kind="work", title="Neu", time="seit 11/2026")
    both = Career(stations=(KALENDER, new_job))
    [_, gap, _] = (await _prepare(file, _reader(), first)).topics
    [_, _, closed, _] = (await _prepare(file, _reader(), both)).topics
    assert closed.id == gap.id
    assert _texts(closed) == ["What did you do between 07/2026 and 10/2026?"]

    # But the question that I have answered stays with my answer.
    _answer(file, gap)
    [_, _, closed, _] = (await _prepare(file, _reader(), both)).topics
    assert closed.gap is not None
    assert closed.gap.end == "10/2026"
    assert _texts(closed) == ["What have you done since 07/2026?"]


def _finish(file: Path, topic: Topic) -> None:
    """As an approval does it."""
    interview = load_interview(file)
    save_interview(interview.replace(when_done(interview.topic(topic.id))), file)


async def test_nobody_asks_again_what_is_done(file: Path) -> None:
    career = Career(stations=(SHOP, KALENDER))
    before = await _prepare(file, _reader(["A?"], ["B?"]), career, skills=["Docker"])
    for topic in before.topics:
        _finish(file, topic)
    done = load_interview(file)
    assert {topic.state for topic in done.topics} == {"done"}
    reader = _reader()
    assert await _prepare(file, reader, career, skills=["Docker"]) == done

    # A line less is nothing new either, and a gap that has an end now stays done.
    less = KALENDER.model_copy(update={"lines": KALENDER.lines[:1]})
    new_job = Station(kind="work", title="Neu", time="seit 11/2026")
    career = Career(stations=(SHOP, less, new_job))
    after = await _prepare(file, reader, career, skills=["Docker"])
    states = {topic.id: topic.state for topic in after.topics}
    assert all(states[topic.id] == "done" for topic in done.topics)
    [asked] = reader.asked
    assert KALENDER.title not in asked


async def test_a_new_line_opens_a_topic_again(file: Path) -> None:
    before = await _prepare(file, _reader(["Wofür?"]), Career(stations=(KALENDER,)))
    topic = _topic(before, KALENDER.title)
    _finish(file, topic)
    longer = KALENDER.model_copy(update={"lines": (*KALENDER.lines, "Chat")})

    # The model has no question about it, so there is nothing to do.
    career = Career(stations=(longer,))
    after = await _prepare(file, _reader(), career)
    assert _topic(after, KALENDER.title).state == "done"

    career = Career(
        stations=(longer.model_copy(update={"lines": (*longer.lines, "Suche")}),)
    )
    reader = _reader(["Wofür war die Suche?"])
    opened = _topic(await _prepare(file, reader, career), KALENDER.title)
    assert (opened.id, opened.state) == (topic.id, "open")
    # What I have approved is a fact now, so its question doesn't come back.
    assert _texts(opened) == ["Wofür war die Suche?"]
    [asked] = reader.asked
    assert "- Suche" in asked
    assert "- Chat" not in asked


async def test_a_line_with_another_full_stop_is_not_asked_about_again(
    file: Path,
) -> None:
    before = await _prepare(file, _reader(["Wofür?"]), Career(stations=(KALENDER,)))
    _finish(file, _topic(before, KALENDER.title))
    lines = tuple(f"{line}." for line in KALENDER.lines)
    same = KALENDER.model_copy(update={"lines": lines})
    reader = _reader()
    await _prepare(file, reader, Career(stations=(same,)))
    assert reader.asked == []

    # Another number is another line.
    more = same.model_copy(update={"lines": (*lines, "Kalender für 4 Praxen")})
    await _prepare(file, reader, Career(stations=(more,)))
    [asked] = reader.asked
    assert "- Kalender für 4 Praxen" in asked
    assert "- Kalender für 40 Praxen" not in asked
    assert "- PDF-Import" not in asked


async def test_a_new_skill_opens_the_skills_again(file: Path) -> None:
    before = await _prepare(file, _reader(), skills=["Docker", "Linux"])
    _finish(file, before.topics[-1])
    after = await _prepare(file, _reader(), skills=["Docker", "Linux", "Redis"])
    assert after.topics[-1].state == "open"
    assert _texts(after.topics[-1]) == ["Where did you use Redis?"]


async def test_a_topic_that_i_skip_stays_skipped(file: Path) -> None:
    before = await _prepare(file, _reader())
    topic = when_skipped(_topic(before, APP.title), skipped=True)
    save_interview(before.replace(topic), file)
    after = await _prepare(file, _reader())
    assert _topic(after, APP.title) == topic


async def test_two_stations_with_the_same_title_keep_their_own_topic(
    file: Path,
) -> None:
    first = Station(kind="work", title="Praktikum", place="A")
    second = Station(kind="work", title="Praktikum", place="B")
    stations = (first, second, second)
    before = await _prepare(
        file, _reader(["Was bei A?"], ["Was bei B?"]), Career(stations=stations)
    )
    assert _names(before) == ["Praktikum", "Praktikum"]
    reader = _reader()
    after = await _prepare(file, reader, Career(stations=(second, first)))
    assert reader.asked == []
    found = {topic.station: _texts(topic) for topic in after.topics[1:]}
    assert found == {first: ["Was bei A?"], second: ["Was bei B?"]}


async def test_an_answer_that_i_type_meanwhile_stays(file: Path) -> None:
    before = await _prepare(file, _reader(["Wofür?"]), Career(stations=(KALENDER,)))
    changed = KALENDER.model_copy(update={"lines": ("Chat",)})
    reader = _reader(["Wofür war der Chat?"])
    reader.meanwhile = lambda: _answer(file, _topic(before, KALENDER.title))
    after = await _prepare(file, reader, Career(stations=(changed,)))
    questions = _topic(after, KALENDER.title).questions
    assert [(q.text, q.answer) for q in questions] == [
        ("Wofür?", "ja"),
        ("Wofür war der Chat?", ""),
    ]


async def test_a_useless_answer_of_the_model_changes_nothing(file: Path) -> None:
    before = await _prepare(file, _reader(), Career(stations=(DEGREE,)))
    reader = _reader()
    reader.questions = {"stations": "geheim"}
    with pytest.raises(ServiceError) as caught:
        await _prepare(file, reader)
    assert "geheim" not in str(caught.value)
    assert load_interview(file) == before


async def test_a_damaged_file_is_kept(
    file: Path, caplog: pytest.LogCaptureFixture
) -> None:
    file.write_text('{"topics": "geheim"}')
    assert (await _prepare(file, _reader())).topics
    assert file.with_suffix(".broken").read_text() == '{"topics": "geheim"}'
    [message] = caplog.messages
    assert "geheim" not in message
    assert message.endswith("Your answers are still in that file")


async def test_an_interview_that_cant_be_saved(tmp_path: Path) -> None:
    (tmp_path / "folder").write_text("a file where the folder should be")
    with pytest.raises(NotSavedError):
        save_interview(Interview(), tmp_path / "folder" / "interview.json")
