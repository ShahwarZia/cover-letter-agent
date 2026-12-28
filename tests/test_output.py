import pytest

from cover_letter_agent.events import (
    AsksModel,
    AsksOnceMore,
    Corrects,
    Event,
    NoAnswer,
    NoSchema,
    NotCorrected,
)
from cover_letter_agent.inputs.job import Job
from cover_letter_agent.output import (
    format_event,
    format_letter,
    format_list,
    format_status,
)
from cover_letter_agent.workflow.runs import Letter
from cover_letter_agent.writer.types import Paragraph

WITH_FACTS = Paragraph(facts=("F13", "F15"), text="Text")
WITHOUT_FACTS = Paragraph(facts=(), text="Text")


@pytest.mark.parametrize(
    ("event", "text"),
    [
        (AsksModel("first"), "asking first ..."),
        (NoAnswer("first", "HTTP 503", "second"), "first: HTTP 503, next: second"),
        (NoAnswer("second", "HTTP 503", None), "second: HTTP 503"),
        (AsksOnceMore(("first", "second"), 10.0), "once more in 10 s: first, second"),
        (NoSchema("first"), "first: takes no JSON schema, once more without it"),
        (
            Corrects(1, ("the letter needs 2 pages", "paragraph 1: ...")),
            "the check found problems in version 1, now correcting them:\n"
            "  the letter needs 2 pages\n"
            "  paragraph 1: ...",
        ),
        (NotCorrected(1, "HTTP 503"), "version 1 stays as it is: HTTP 503"),
    ],
)
def test_what_i_see_while_i_wait_for_a_letter(event: Event, text: str) -> None:
    assert format_event(event) == text


@pytest.mark.parametrize(
    ("paragraphs", "gaps", "lines"),
    [
        (
            (WITH_FACTS, WITHOUT_FACTS),
            ("NestJS", "React"),
            "facts: paragraph 1: F13, F15\nnot in your facts: NestJS, React\n",
        ),
        ((WITHOUT_FACTS,), (), "facts: none\nnot in your facts: nothing\n"),
        (
            (WITH_FACTS,),
            (),
            "facts: paragraph 1: F13, F15\nnot in your facts: nothing\n",
        ),
        ((), (), ""),  # the run is an old one
    ],
)
def test_a_review_shows_the_facts_and_the_gaps(
    paragraphs: tuple[Paragraph, ...], gaps: tuple[str, ...], lines: str
) -> None:
    waiting = Letter(
        run_id="abc",
        job=None,
        status="waiting",
        version=1,
        text="Text",
        problems=(),
        path="",
        paragraphs=paragraphs,
        gaps=gaps,
    )
    status = format_status(waiting)
    assert status.startswith(
        f"run abc, version 1: waiting for your decision\n{lines}problems: none\nnext:"
    )


@pytest.mark.parametrize(
    ("street", "city", "recipient", "shown"),
    [
        ("Weg 1", "10117 Berlin", ("Muster AG", "Weg 1", "10117 Berlin"), True),
        ("", "10117 Berlin", ("Muster AG", "10117 Berlin"), True),
        ("", "10117 Berlin", ("Muster AG", "80331 München"), False),
        ("", "10117 Berlin", (), False),
        ("", "", ("Muster AG",), False),  # nothing to check
    ],
)
def test_a_review_asks_me_to_check_an_address_from_the_ad(
    street: str, city: str, recipient: tuple[str, ...], shown: bool
) -> None:
    job = Job(
        ref="1", title="T", employer="Muster AG", street=street, city=city, text="Text"
    )
    waiting = Letter(
        run_id="abc",
        job=job,
        status="waiting",
        version=1,
        text="Text",
        problems=(),
        path="",
        recipient=recipient,
    )
    line = "address: the place of work from the ad, so check if the company is there\n"
    status = format_status(waiting)
    assert f"\njob: T, Muster AG\n{line if shown else ''}problems:" in status


@pytest.mark.parametrize(
    ("step", "version", "message"),
    [
        ("draft", 1, "the new letter wasn't written, version 1 is still saved"),
        ("check", 2, "the letter wasn't checked, version 2 is saved"),
        ("fix", 1, "the letter wasn't corrected, version 1 is still saved"),
        ("export", 1, "the letter wasn't exported, version 1 is still saved"),
    ],
)
def test_a_failed_run_with_a_letter(step: str, version: int, message: str) -> None:
    failed = Letter(
        run_id="abc",
        job=None,
        status="failed",
        version=version,
        text="Text",
        problems=(),
        path="",
        failed_step=step,
    )
    assert format_status(failed) == (
        f"run abc, version {version}: failed\n"
        f"{message}\n"
        "next:\n"
        "  cover-letter retry abc\n"
        "  cover-letter approve abc\n"
        "  cover-letter edit abc FILE\n"
        '  cover-letter send-back abc "COMMENT"\n'
        "  cover-letter discard abc"
    )


def test_a_run_without_a_job() -> None:
    """It was killed before its first step. test_cli.py shows the other runs."""
    killed = Letter(
        run_id="killed",
        job=None,
        status="unfinished",
        version=0,
        text="",
        problems=(),
        path="",
    )
    assert format_letter(killed) == ""
    assert format_status(killed) == (
        "run killed, version 0: unfinished, stopped or still running in another window"
        "\nnext:\n  cover-letter retry killed\n  cover-letter discard killed"
    )
    assert format_list([killed]) == "killed  unfinished  version 0  problems: 0"
