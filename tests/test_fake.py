from dataclasses import replace

import pytest

from cover_letter_agent.inputs.load import load_sample
from cover_letter_agent.writer.fake import FakeWriter
from cover_letter_agent.writer.types import Draft, LetterRequest, Paragraph

pytestmark = pytest.mark.anyio

SAMPLE = load_sample()
REQUEST = LetterRequest(
    job=SAMPLE.job,
    languages=(),
    facts={"F1": "Ich habe für Werkstätten entwickelt.", "F2": "Ich lerne Rust."},
    places={},
    previous="",
    comment="",
    problems=(),
)
DRAFT = Draft(
    paragraphs=(
        Paragraph(
            facts=("F1",),
            text="dies ist ein Testentwurf für „Softwareentwickler Frontend (m/w/d)“ "
            "(Beispiel Software GmbH).",
        ),
        Paragraph(facts=("F1",), text="Ich habe für Werkstätten entwickelt."),
    ),
    gaps=("Kubernetes",),
)


async def test_the_test_letter_shows_the_inputs() -> None:
    assert await FakeWriter().write(REQUEST) == DRAFT


async def test_the_comment_is_the_last_paragraph() -> None:
    draft = await FakeWriter().write(replace(REQUEST, comment="Bitte kürzer."))
    comment = Paragraph(facts=("F1",), text="[Kommentar: Bitte kürzer.]")
    assert draft.paragraphs == (*DRAFT.paragraphs, comment)


async def test_a_correction_shows_that_it_is_one() -> None:
    draft = await FakeWriter().write(replace(REQUEST, problems=("301 words",)))
    corrected = Paragraph(facts=("F1",), text="[Korrigiert]")
    assert draft.paragraphs == (*DRAFT.paragraphs, corrected)
