import json

import pytest
from pydantic import ValidationError

from cover_letter_agent.inputs.load import Inputs, load_sample
from cover_letter_agent.workflow.state import Decision, LetterState, new_state


def test_new_state_sets_every_field() -> None:
    assert new_state("run-1").keys() == LetterState.__annotations__.keys()


def test_the_state_holds_all_inputs_as_plain_values() -> None:
    sample = load_sample()
    saved = new_state("run-1", sample)["inputs"]
    assert json.loads(json.dumps(saved)) == saved
    assert Inputs.model_validate(saved) == sample


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ({"action": "approve", "text": "Text"}, "approve takes no text"),
        ({"action": "edit", "text": " \n"}, "edit needs a text"),
        ({"action": "send_back"}, "send_back needs a text"),
    ],
)
def test_the_text_must_fit_the_action(answer: dict[str, str], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Decision.model_validate(answer)
