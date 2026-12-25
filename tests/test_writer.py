from dataclasses import replace

import pytest

from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.me import Place
from cover_letter_agent.writer import FakeWriter, LetterRequest

pytestmark = pytest.mark.anyio

REQUEST = LetterRequest(
    job=Job(
        ref="10000-1234567890-S",
        title="Softwareentwickler (m/w/d)",
        employer="Beispiel GmbH",
        text="Wir suchen Verstärkung.",
    ),
    skills=("Vue 3", "TypeScript", "Node.js", "Git"),
    languages=(),
    facts={"F1": "Ich habe für Werkstätten entwickelt.", "F2": "Ich lerne Rust."},
    places={
        "F1": Place(kind="work", employer="Muster Web GmbH"),
        "F2": Place(kind="own_project"),
    },
    comment="",
)
LETTER = """\
Sehr geehrte Damen und Herren,

dies ist ein Testentwurf für die Stelle „Softwareentwickler (m/w/d)“ (Beispiel GmbH).

Ich habe für Werkstätten entwickelt.

Meine Kenntnisse: Vue 3, TypeScript, Node.js.

Mit freundlichen Grüßen"""


async def test_the_test_letter_shows_the_inputs() -> None:
    assert await FakeWriter().write(REQUEST) == LETTER


async def test_the_comment_stands_above_the_closing() -> None:
    """The export adds the name below the closing."""
    letter = await FakeWriter().write(replace(REQUEST, comment="Bitte kürzer."))
    assert letter == LETTER.replace("Mit fr", "[Kommentar: Bitte kürzer.]\n\nMit fr")
