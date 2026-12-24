from cover_letter_agent.output import format_list, format_status
from cover_letter_agent.workflow.runs import Letter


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
        "run killed, version 0: unfinished, a step failed or is still running"
    )
    assert format_list([killed]) == "killed  version 0  problems: 0"
