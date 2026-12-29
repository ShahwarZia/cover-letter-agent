"""Typed facts: what I type that no fact shows, and what stays after a send back."""

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from person import INPUTS, INTRO, JOB, LETTER

from cover_letter_agent.claims.check import Checked, check_paragraphs
from cover_letter_agent.letter import INVITATION, letter_text
from cover_letter_agent.output import format_status
from cover_letter_agent.workflow.runs import (
    ContactDetailsError,
    LetterRuns,
    open_runs,
)
from cover_letter_agent.workflow.state import Decision
from cover_letter_agent.writer.prompt import user_prompt
from cover_letter_agent.writer.types import (
    Draft,
    LetterRequest,
    Paragraph,
    with_typed,
)

TODAY = date(2026, 12, 27)
TEXTS = [paragraph.text for paragraph in LETTER]
SALARY = "Meine Gehaltsvorstellung liegt bei 52.000 Euro."
THANKS = "Vielen Dank für Ihre Zeit."


def _check(
    texts: list[str],
    written: tuple[Paragraph, ...] = LETTER,
    typed: Mapping[str, str] | None = None,
) -> Checked:
    return check_paragraphs(texts, written, INPUTS, TODAY, typed)


def _reasons(checked: Checked) -> tuple[list[str], list[str]]:
    """The claims for the writer, and those about my own words."""
    writers = [claim.reason for claim in checked.claims if not claim.typed]
    return writers, [claim.reason for claim in checked.claims if claim.typed]


def _added(number: int, sentence: str) -> list[str]:
    """The letter with one more sentence at the end of a paragraph."""
    texts = list(TEXTS)
    texts[number - 1] = f"{texts[number - 1]} {sentence}"
    return texts


@pytest.mark.parametrize(
    ("sentence", "hints"),
    [
        (SALARY, ['"52.000" is in none of your facts']),
        (THANKS, []),
        ("Ich habe einen Master in Informatik.", ['"Master" is in none of your facts']),
        (
            "Ich habe auch mit Kubernetes gearbeitet.",
            ['"Kubernetes" is in none of your facts'],
        ),
    ],
)
def test_a_sentence_that_no_fact_shows_is_a_typed_fact(
    sentence: str, hints: list[str]
) -> None:
    checked = _check(_added(4, sentence))
    assert checked.typed == {"T1": sentence}
    assert checked.paragraphs[3].facts[-1] == "T1"
    assert _reasons(checked) == ([], hints)


@pytest.mark.parametrize(
    "texts",
    [
        TEXTS,
        # A fact shows it.
        _added(2, "Ich habe die Anwendung auch mit Docker gebaut."),
        # A sentence of the writer in which I only change a word.
        [TEXTS[0], TEXTS[1].replace("Außerdem", "Zusätzlich"), *TEXTS[2:]],
        # A greeting of my own is no fact.
        [*TEXTS, INVITATION, "Viele Grüße aus Kiel"],
    ],
)
def test_what_is_no_typed_fact(texts: list[str]) -> None:
    assert _check(texts).typed == {}


def test_a_moved_sentence_of_the_writer_is_not_mine() -> None:
    """Otherwise what the writer has made up would look like my own words."""
    sentence = "Ich habe mit Redis gearbeitet."
    written = (INTRO, Paragraph(facts=JOB.facts, text=f"{JOB.text} {sentence}"))
    checked = _check([INTRO.text, JOB.text, sentence], written)
    assert checked.typed == {}


def test_a_sentence_of_mine_stays_mine_after_the_writer_has_kept_it() -> None:
    """I bring my old letter back. The writer must not get my salary to "correct"."""
    first, rest = JOB.text.split(". ", 1)
    mine = [TEXTS[0], f"{first}. {SALARY} {rest}", *TEXTS[2:]]
    typed = _check(mine).typed
    assert typed == {"T1": SALARY}

    kept = Paragraph(facts=("F12", "T1"), text=f"{TEXTS[3]} {SALARY}")
    # The writer's last letter, and then the one before the send back.
    checked = _check(mine, (*LETTER[:3], kept, *LETTER), typed)
    assert checked.typed == typed
    assert checked.paragraphs[1].facts[-1] == "T1"
    assert _reasons(checked) == ([], ['"52.000" is in none of your facts'])


def test_a_date_with_another_month_is_a_typed_fact() -> None:
    """A fact says "Mai 2027". The year alone doesn't show my date in June."""
    sentence = "Ich kann ab dem 1. Juni 2027 anfangen."
    assert _check(_added(4, sentence)).typed == {"T1": sentence}
    assert _check(_added(4, sentence.replace("Juni", "Mai"))).typed == {}
    # In small letters, the check of the words doesn't find the month.
    small = "Ich kann ab juni 2027 anfangen."
    assert _check(_added(4, small)).typed == {"T1": small}


def test_a_changed_invitation_is_a_sentence_of_mine() -> None:
    mine = "Ich freue mich auf Ihre Antwort."
    checked = _check([*TEXTS, mine, "Mit freundlichen Grüßen"])
    assert checked.typed == {"T1": mine}


NEW = (
    INTRO,
    JOB,
    Paragraph(
        facts=("F12", "T1"),
        text="Im Mai 2027 gebe ich meine Masterarbeit ab, und mein Gehaltswunsch "
        "liegt bei 52.000 Euro.",
    ),
)


def _new(old: str = "", new: str = "") -> list[str]:
    texts = [paragraph.text for paragraph in NEW]
    return [*texts[:2], texts[2].replace(old, new)]


def test_a_typed_fact_that_the_writer_names_stays_a_hint_for_me() -> None:
    checked = _check(_new(), NEW, {"T1": SALARY})
    assert checked.paragraphs[2].facts == ("F12", "T1")
    assert _reasons(checked) == ([], ['"52.000" is in none of your facts'])


def test_a_changed_number_no_longer_counts_for_the_old_sentence() -> None:
    """Otherwise the writer would get both salaries."""
    checked = _check(_new("52.000", "55.000"), NEW, {"T1": SALARY})
    assert checked.paragraphs[2].facts == ("F12", "T2")
    assert _reasons(checked) == ([], ['"55.000" is in none of your facts'])


def test_what_the_writer_invents_stays_its_mistake() -> None:
    bad = Paragraph(facts=("F12", "T1"), text=f"{NEW[2].text} Ich kenne Redis.")
    written = (INTRO, JOB, bad)
    checked = _check([part.text for part in written], written, {"T1": SALARY})
    writers, hints = _reasons(checked)
    assert [reason.split()[0] for reason in writers] == ["Redis"]
    assert hints == ['"52.000" is in none of your facts']


def test_the_same_sentence_gets_the_same_id_again() -> None:
    typed = {"T1": THANKS, "T2": SALARY}
    assert _check(_added(4, SALARY), typed=typed).paragraphs[3].facts[-1] == "T2"


def test_the_writers_with_fixed_letters_put_my_sentences_at_the_end() -> None:
    draft = Draft(paragraphs=(INTRO, JOB), gaps=())
    assert with_typed(draft, {}) == draft
    last = with_typed(draft, {"T1": SALARY}).paragraphs[1]
    assert (last.facts, last.text) == ((*JOB.facts, "T1"), f"{JOB.text} {SALARY}")


class Writer:
    """Writes the letter of ``person.py``. It keeps my sentences, unless told not to."""

    def __init__(self) -> None:
        self.requests: list[LetterRequest] = []
        self.keeps = True

    async def write(self, request: LetterRequest) -> Draft:
        self.requests.append(request)
        draft = Draft(paragraphs=LETTER, gaps=())
        return with_typed(draft, request.typed if self.keeps else {})


@pytest.fixture
def writer() -> Writer:
    return Writer()


def _runs(tmp_path: Path, writer: Writer) -> AbstractAsyncContextManager[LetterRuns]:
    return open_runs(
        tmp_path / "runs.db",
        tmp_path / "letters",
        lambda job: writer,
        lambda job: None,
        lambda inputs: inputs,
        lambda event: None,
    )


MINE = "Sehr geehrte Frau Schmidt,"


async def _with_my_salary(runs: LetterRuns) -> str:
    """A run whose letter has my salutation, my salary and my greeting."""
    run_id = (await runs.start(INPUTS)).run_id
    text = "\n\n".join([MINE, *_added(4, SALARY), INVITATION, "Viele Grüße"])
    await runs.decide(run_id, Decision(action="edit", text=text))
    return run_id


SHORTER = Decision(action="send_back", text="Bitte kürzer.")


@pytest.mark.anyio
async def test_what_i_type_stays_after_a_send_back(
    tmp_path: Path, writer: Writer
) -> None:
    async with _runs(tmp_path, writer) as runs:
        letter = await runs.decide(await _with_my_salary(runs), SHORTER)

    request = writer.requests[-1]
    assert request.typed == {"T1": SALARY}
    # The writer gets my text without the lines that stay as they are.
    assert request.previous == "\n\n".join(_added(4, SALARY))
    assert letter.text.startswith(f"{MINE}\n\n")
    assert letter.text.endswith(f"{SALARY}\n\n{INVITATION}\n\nViele Grüße")
    assert letter.left_out == ()
    # It is a hint for me, and no problem that the writer has to correct.
    assert len(writer.requests) == 2
    assert [claim.typed for claim in letter.claims] == [True]


@pytest.mark.anyio
async def test_the_review_shows_what_the_writer_has_left_out(
    tmp_path: Path, writer: Writer
) -> None:
    async with _runs(tmp_path, writer) as runs:
        run_id = await _with_my_salary(runs)
        writer.keeps = False
        letter = await runs.decide(run_id, SHORTER)
        assert letter.left_out == (SALARY,)
        assert f"left out by the writer: {SALARY}" in format_status(letter)
        assert letter.problems == ()

        # An edit of something else doesn't bring it back.
        edit = Decision(action="edit", text=letter.text.replace("Außerdem", "Und"))
        assert (await runs.decide(run_id, edit)).left_out == (SALARY,)
        # But once I have typed it again, it isn't missing any more.
        text = letter_text([*_added(4, SALARY)])
        edited = await runs.decide(run_id, Decision(action="edit", text=text))
        assert edited.left_out == ()


@pytest.mark.anyio
async def test_a_sentence_that_i_have_deleted_does_not_come_back(
    tmp_path: Path, writer: Writer
) -> None:
    async with _runs(tmp_path, writer) as runs:
        run_id = await _with_my_salary(runs)
        text = (await runs.get(run_id)).text.replace(f" {SALARY}", "")
        await runs.decide(run_id, Decision(action="edit", text=text))
        await runs.decide(run_id, SHORTER)
    assert writer.requests[-1].typed == {}


@pytest.mark.anyio
async def test_a_typed_sentence_with_my_contact_details_is_not_sent(
    tmp_path: Path, writer: Writer
) -> None:
    street = INPUTS.me.contact.street
    async with _runs(tmp_path, writer) as runs:
        run_id = (await runs.start(INPUTS)).run_id
        text = letter_text(_added(4, f"Ich wohne in der {street}."))
        await runs.decide(run_id, Decision(action="edit", text=text))
        with pytest.raises(ContactDetailsError):
            await runs.decide(run_id, SHORTER)
    assert len(writer.requests) == 1


def test_the_model_gets_my_sentences_under_a_heading_of_their_own() -> None:
    request = LetterRequest(
        job=INPUTS.job,
        languages=(),
        facts={"F1": "Ich lerne Rust."},
        places={},
        previous="",
        comment="",
        problems=(),
    )
    assert "Written by" not in user_prompt(request)
    prompt = user_prompt(replace(request, typed={"T1": SALARY}))
    assert f"Written by the applicant:\nT1: {SALARY}\n</facts>" in prompt
