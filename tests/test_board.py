import traceback

import httpx
import pytest
from jobsuche_client import JobsucheClient, JobsucheError

from cover_letter_agent.api.board import SafeBoard

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(b"<html>Beispiel GmbH", id="bad-json"),
        pytest.param(b'{"firma": "Beispiel GmbH \xff"}', id="bad-bytes"),
        pytest.param(b'{"firma": "Beispiel GmbH"}', id="missing-fields"),
    ],
)
async def test_an_answer_that_cant_be_read(
    answer: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    """It becomes the one error that ``find_jobs`` expects. Nothing quotes the ad."""
    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=answer))
    async with JobsucheClient(transport=transport) as client:
        board = SafeBoard(client)
        for call in (board.search("Vue", "Ulm"), board.details("10000-1234567890-S")):
            with pytest.raises(JobsucheError) as caught:
                await call
            assert caught.value.status_code is None
            assert "Beispiel" not in "".join(traceback.format_exception(caught.value))
    assert caplog.messages == ["the job board sent an answer that can't be read"] * 2
    assert "Beispiel" not in caplog.text
