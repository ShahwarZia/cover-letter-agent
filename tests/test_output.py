import pytest

from cover_letter_agent.output import format_list, format_status
from cover_letter_agent.workflow.runs import Letter


@pytest.mark.parametrize(
    ("step", "version", "message"),
    [
        ("draft", 1, "the new letter wasn't written, version 1 is still saved"),
        ("check", 2, "the letter wasn't checked, version 2 is saved"),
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
    assert format_status(killed) == (
        "run killed, version 0: unfinished, stopped or still running in another window"
        "\nnext:\n  cover-letter retry killed\n  cover-letter discard killed"
    )
    assert format_list([killed]) == "killed  unfinished  version 0  problems: 0"
