from dataclasses import replace

import pytest

from cover_letter_agent.demo.letters import RecordedLetters
from cover_letter_agent.demo.writer import RecordedWriter
from cover_letter_agent.inputs.load import load_sample
from cover_letter_agent.writer.types import (
    Draft,
    LetterRequest,
    Paragraph,
    WriterError,
)

pytestmark = pytest.mark.anyio

NEW = LetterRequest(
    job=load_sample().job,
    languages=(),
    facts={},
    places={},
    previous="",
    comment="",
    problems=(),
)
CORRECTION = replace(NEW, problems=("the letter needs 2 pages",))
SEND_BACK = replace(NEW, comment="Schreib mehr über Python.")

FIRST, CORRECTED, SHORTER = (
    Draft(paragraphs=(Paragraph(facts=("F1",), text=text),), gaps=())
    for text in ("first", "corrected", "shorter")
)


@pytest.fixture(autouse=True)
def pauses(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The pauses in seconds. No test really waits."""
    pauses: list[float] = []

    async def sleep(seconds: float) -> None:
        pauses.append(seconds)

    monkeypatch.setattr("cover_letter_agent.demo.writer.sleep", sleep)
    return pauses


@pytest.mark.parametrize(
    ("asked", "letter"),
    [(NEW, FIRST), (CORRECTION, CORRECTED), (SEND_BACK, SHORTER)],
)
async def test_each_letter_takes_long_enough_to_see_it_on_the_page(
    asked: LetterRequest, letter: Draft, pauses: list[float]
) -> None:
    letters = RecordedLetters(first=FIRST, corrected=CORRECTED, shorter=SHORTER)
    assert await RecordedWriter(letters).write(asked) == letter
    assert pauses == [5.0]


async def test_without_a_correction_it_gives_up_like_a_model() -> None:
    """Then I review the letter with its problem, and the server goes on."""
    letters = RecordedLetters(first=FIRST, shorter=SHORTER)
    with pytest.raises(WriterError, match="the demo has no correction"):
        await RecordedWriter(letters).write(CORRECTION)
