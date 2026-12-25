import pytest

from cover_letter_agent.output import format_letter, format_list, format_status
from cover_letter_agent.workflow.runs import Letter
from cover_letter_agent.writer.types import Paragraph

WITH_FACTS = Paragraph(facts=("F13", "F15"), text="Text")
WITHOUT_FACTS = Paragraph(facts=(), text="Text")


@pytest.mark.parametrize(
    ("paragraphs", "gaps", "lines"),
    [
        (
            (WITH_FACTS, WITHOUT_FACTS),
            ("NestJS", "React"),
            "facts: paragraph 1: F13, F15 | paragraph 2: none\n"
            "not in your facts: NestJS, React\n",
        ),
        (
            (WITH_FACTS,),
            (),
            "facts: paragraph 1: F13, F15\nnot in your facts: nothing\n",
        ),
        ((), (), ""),  # the text is mine, or the run is an old one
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
