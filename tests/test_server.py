"""``test_cli.py`` starts the real server."""

import logging

import pytest

from cover_letter_agent.api.server import needs_a_line


@pytest.mark.parametrize(
    ("request_line", "status", "expected"),
    [
        ("GET /letters", 200, False),
        ("GET /letters/0123456789ab", 200, False),
        ("GET /letters", 500, True),
        ("GET /letters/0123456789ab", 404, True),
        ("GET /letters/0123456789ab/file", 200, True),
        ("POST /letters", 202, True),
        ("GET /jobs", 200, True),
        ("GET /jobs/letters", 200, True),
    ],
)
def test_the_requests_of_a_waiting_page_need_no_line(
    request_line: str, status: int, expected: bool
) -> None:
    method, path = request_line.split()
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname="",
        lineno=0,
        msg='%s - "%s %s HTTP/%s" %d',  # as uvicorn writes it
        args=("127.0.0.1:50000", method, path, "1.1", status),
        exc_info=None,
    )
    assert needs_a_line(record) == expected
