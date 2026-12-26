import json

import pytest
from pydantic import ValidationError

from cover_letter_agent.inputs.load import Inputs, load_sample
from cover_letter_agent.workflow.state import Decision, LetterState, new_state


def test_new_state_sets_every_field() -> None:
    assert new_state("run-1").keys() == LetterState.__annotations__.keys()


def test_a_new_state_holds_the_inputs_and_the_heading_as_plain_values() -> None:
    sample = load_sample()
    state = new_state("run-1", sample)
    assert json.loads(json.dumps(state)) == state
    assert Inputs.model_validate(state["inputs"]) == sample
    assert state["recipient"] == [
        "Beispiel Software GmbH",
        "Beispielallee 5",
        "10117 Berlin",
    ]
    assert state["subject"][0] == "Bewerbung als Softwareentwickler Frontend"


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ({"action": "approve", "text": "Text"}, "approve takes no text"),
        ({"action": "approve", "subject": ("Neu",)}, "approve takes no heading"),
        ({"action": "edit", "text": " \n"}, "edit needs a text or a heading"),
        ({"action": "edit", "text": "Text", "subject": ()}, "the subject is empty"),
        ({"action": "edit", "subject": ("", " \n")}, "the subject is empty"),
        ({"action": "send_back"}, "send_back needs a text"),
        (
            {"action": "send_back", "text": "Text", "recipient": ()},
            "send_back takes no heading",
        ),
    ],
)
def test_the_parts_must_fit_the_action(answer: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Decision.model_validate(answer)


def test_a_new_heading_loses_its_empty_lines() -> None:
    """In the terminal, all below an empty line would count as the text."""
    decision = Decision(
        action="edit",
        recipient=("Neu AG", "", " Neuer Weg 1\n\n53111 Bonn"),
        subject=("Bewerbung als Entwickler", " "),
    )
    assert decision.recipient == ("Neu AG", "Neuer Weg 1", "53111 Bonn")
    assert decision.subject == ("Bewerbung als Entwickler",)
