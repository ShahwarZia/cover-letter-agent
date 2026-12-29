"""From my answers to sentences: what the model gets, and what stays of its answer."""

from datetime import date

import pytest
from reader import FakeReader

from cover_letter_agent.inputs.load import load_sample
from cover_letter_agent.inputs.me import Facts, Place
from cover_letter_agent.interview.answers import (
    OtherQuestionsError,
    with_answers,
    with_sentences,
)
from cover_letter_agent.interview.career import Station
from cover_letter_agent.interview.sentences import Context, Written, write_sentences
from cover_letter_agent.interview.topics import (
    Gap,
    Interview,
    Question,
    Sentence,
    Topic,
    TopicKind,
)
from cover_letter_agent.llm.client import ServiceError

TODAY = date(2026, 12, 29)
PROFILE = load_sample().profile
STATION = Station(
    kind="work",
    title="Softwareentwicklerin",
    place="Muster Praxissoftware GmbH, Berlin",
    time="03/2021 – 06/2026",
    lines=("PDF-Import mit Python",),
)
QUESTIONS = (
    Question(text="What was the import for?", answer="reads 200 invoices"),
    Question(text="Who used it?"),
    Question(text="Who built it?", answer="me and 1 other"),
)
TOPIC = Topic(kind="station", station=STATION, questions=QUESTIONS)
WORK = Place(kind="work", employer="Muster Praxissoftware")
FACTS = Facts(
    {"F1": "Ich nutze Git.", "F2": "Ich bin neugierig.", "F3": "Ich habe gebacken."},
    {
        "F1": WORK,
        "F2": Place(kind="about_me"),
        "F3": Place(kind="work", employer="Beispiel Laden"),
    },
)
NO_FACTS = Facts({}, {})
HERE = "Muster Praxissoftware (employer)"


def _fact(text: str, *answers: int, place: str = HERE) -> dict[str, object]:
    return {"text": text, "answers": answers, "place": place}


async def _write(
    reader: FakeReader, topic: Topic = TOPIC, facts: Facts = FACTS
) -> Written:
    others = Topic(kind="station", station=STATION)
    project = Topic(
        kind="station", station=Station(kind="own_project", title="RezeptRechner")
    )
    context = Context(Interview(topics=(topic, others, project)), PROFILE, facts)
    return await write_sentences(reader, topic, context, TODAY)


def _answered(kind: TopicKind, gap: Gap | None = None) -> Topic:
    question = Question(text="Where did you use Docker?", answer="at home")
    return Topic(kind=kind, gap=gap, questions=(question,))


@pytest.mark.anyio
async def test_each_sentence_knows_where_it_comes_from() -> None:
    reader = FakeReader()
    reader.sentences = {
        "facts": [
            _fact("Der Import liest 200\nRechnungen.", 1),
            _fact("Das spart 50 % Zeit.", 3, 1),
            _fact("Der Import liest 200 Rechnungen.", 3),  # twice
            _fact("Ich nutze Git."),  # a fact says this already
            _fact(" "),
            # The second question has no answer, and there is no ninth one.
            _fact("Von 2021 bis 2026 war ich dort.", 2, 9, place="Beispiel Laden"),
        ]
    }
    sentences, follow_ups = await _write(reader)
    assert [(s.text, s.questions, s.place) for s in sentences] == [
        ("Der Import liest 200 Rechnungen.", (1,), WORK),
        ("Das spart 50 % Zeit.", (1, 3), WORK),
        ("Von 2021 bis 2026 war ich dort.", (), WORK),
    ]
    assert [[mark.words for mark in s.marks] for s in sentences] == [[], ["50"], []]
    assert follow_ups == ()


@pytest.mark.anyio
async def test_what_the_model_gets() -> None:
    reader = FakeReader()
    await _write(reader)
    [asked] = reader.asked
    assert "- PDF-Import mit Python\n</cv>" in asked
    assert "<known_facts>\n- Ich nutze Git.\n</known_facts>" in asked
    assert (
        '<question number="3">\nWho built it?\nThe person\'s answer: me and 1 other'
    ) in asked
    assert "Who used it?" not in asked  # it has no answer
    assert f"<places>\n- {HERE}\n</places>" in asked
    assert "{level}" not in asked
    assert "{follow_up}" not in asked
    assert "ask nothing now" not in asked


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("topic", "facts", "places"),
    [
        (_answered("about_me"), NO_FACTS, ["About the applicant"]),
        (
            _answered("gap", Gap(start="04/2020", end="02/2021")),
            NO_FACTS,
            ["Own projects (no employer)", "Education", "About the applicant"],
        ),
        # Each employer once, with the name that my facts have.
        (
            _answered("skills"),
            FACTS,
            [
                HERE,
                "Beispiel Laden (employer)",
                "Own projects (no employer)",
                "Education",
                "About the applicant",
            ],
        ),
        (
            TOPIC.model_copy(
                update={"station": Station(kind="education", title="B.Sc.")}
            ),
            FACTS,
            ["Education"],
        ),
        # Without a company, the title stands in its place.
        (
            TOPIC.model_copy(
                update={"station": Station(kind="work", title="Freelancer")}
            ),
            FACTS,
            ["Freelancer (employer)"],
        ),
    ],
)
async def test_the_places_of_a_topic(
    topic: Topic, facts: Facts, places: list[str]
) -> None:
    reader = FakeReader()
    reader.sentences = {"facts": [_fact("Ich nutze Docker.", 1, place="elsewhere")]}
    [sentence], _ = await _write(reader, topic, facts)
    listed = "\n".join(f"- {place}" for place in places)
    assert f"<places>\n{listed}\n</places>" in reader.asked[0]
    if topic.station is None:
        assert sentence.place == Place(kind="about_me")


@pytest.mark.anyio
async def test_a_topic_without_a_station() -> None:
    reader = FakeReader()
    reader.sentences = {
        "facts": [
            _fact("Ich nutze Docker.", 1, place="Education"),
            _fact("Ich bin fleißig.", place="Education"),
        ]
    }
    [docker, diligent], _ = await _write(reader, _answered("skills"))
    # Docker stands in the question, and I don't repeat it.
    assert docker.marks == ()
    assert docker.place == Place(kind="education")
    [mark] = diligent.marks
    assert mark.reason == "the model doesn't say which answer it uses"

    [docker, _], _ = await _write(reader, _answered("about_me"))
    assert [mark.words for mark in docker.marks] == ["Docker"]


@pytest.mark.anyio
async def test_the_time_of_a_gap_is_nothing_that_i_have_said() -> None:
    """I did the course only in a part of it."""
    reader = FakeReader()
    question = "What did you learn from 04/2020 to 02/2021?"
    reader.sentences = {
        "facts": [
            _fact("Von 2020 bis 2021 war ich hier.", 1),
            _fact("Ich habe zehn Monate lang geübt.", 1),
        ],
        "questions": [question],
    }
    gap = _answered("gap", Gap(start="04/2020", end="02/2021"))
    [dates, length], follow_ups = await _write(reader, gap)
    assert [mark.words for mark in dates.marks] == ["2020", "2021"]
    assert [mark.words for mark in length.marks] == ["zehn Monate"]
    assert "Nothing for this time: von 04/2020 bis 02/2021" in reader.asked[-1]
    # But the model may name it when it asks back.
    assert follow_ups == (question,)

    typed = Question(text="What did you do?", answer="kurs von 2020 bis 2021")
    said = gap.model_copy(update={"questions": (typed,)})
    [dates, _], _ = await _write(reader, said)
    assert dates.marks == ()


@pytest.mark.anyio
async def test_the_model_may_ask_back_once() -> None:
    reader = FakeReader()
    reader.sentences = {
        "facts": [],
        "questions": [
            "Who used it?",  # it stands there already
            "Did it save 50 % of the time?",
            "What did they do before?",
            "Who reads the 200 invoices?",
            "Anything else?",
        ],
    }
    written = await _write(reader)
    assert written.follow_ups == (
        "What did they do before?",
        "Who reads the 200 invoices?",
    )
    topic = with_sentences(TOPIC, TOPIC, written)
    assert topic.asked_back
    assert [q.text for q in topic.questions[3:]] == [*written.follow_ups]

    again = await _write(reader, topic)
    assert "so ask nothing now" in reader.asked[-1]
    assert again.follow_ups == ()
    assert with_sentences(topic, topic, again).asked_back


@pytest.mark.anyio
async def test_a_useless_answer_never_stands_in_the_error() -> None:
    reader = FakeReader()
    reader.sentences = {"facts": "geheim"}
    with pytest.raises(ServiceError) as caught:
        await _write(reader)
    assert "geheim" not in str(caught.value)


def _sentence(*questions: int) -> Sentence:
    return Sentence(text=f"Aus {questions}", questions=questions, place=WORK)


def test_another_answer_takes_its_sentences_away() -> None:
    topic = TOPIC.model_copy(
        update={"sentences": (_sentence(1), _sentence(1, 3), _sentence())}
    )
    same = with_answers(topic, ["reads 200 invoices", "nobody", "me and 1 other"])
    assert same.sentences == topic.sentences
    assert same.questions[1].answer == "nobody"
    changed = with_answers(topic, ["reads 200 invoices", "", "only me"])
    assert changed.sentences == (_sentence(1), _sentence())
    with pytest.raises(OtherQuestionsError):
        with_answers(topic, ["reads 200 invoices"])


def test_an_answer_that_i_change_while_the_model_writes() -> None:
    now = with_answers(TOPIC, ["reads 200 invoices", "nobody", "only me"])
    written = Written((_sentence(1), _sentence(1, 3)), ("Wer?",))
    topic = with_sentences(now, TOPIC, written)
    assert topic.sentences == (_sentence(1),)
    assert [q.answer for q in topic.questions] == [
        "reads 200 invoices",
        "nobody",
        "only me",
        "",
    ]
