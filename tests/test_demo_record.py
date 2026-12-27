"""The recording of the letters for the demo, with a fake model."""

from functools import partial
from pathlib import Path

import httpx
import pytest

from cover_letter_agent.demo.board import DemoBoard
from cover_letter_agent.demo.letters import (
    RecordedLetters,
    load_letters,
    save_letters,
)
from cover_letter_agent.demo.record import main, record
from cover_letter_agent.llm.client import OpenAIChat
from cover_letter_agent.workflow.runs import StepError
from cover_letter_agent.writer.types import (
    Draft,
    LetterRequest,
    Paragraph,
    WriterError,
)

pytestmark = pytest.mark.anyio

type Capsys = pytest.CaptureFixture[str]


def _draft(text: str) -> Draft:
    return Draft(paragraphs=(Paragraph(facts=("F1",), text=text),), gaps=("Docker",))


REFS = DemoBoard().refs
RIGHT = _draft("Von 2021 bis 2026 habe ich für Ärzte entwickelt.")
WRONG = _draft("Von 2019 bis 2026 habe ich für Ärzte entwickelt.")
SHORTER = _draft("Ich habe für Ärzte entwickelt.")
PROBLEM = "paragraph 1: the number 2019 is not in any fact of Muster Praxissoftware"


class FakeModel:
    """For each job it gives the answers in ``answers``, one after the other."""

    def __init__(self) -> None:
        self.answers: dict[str, list[Draft | Exception]] = {
            ref: [RIGHT, SHORTER] for ref in REFS
        }
        self.requests: list[LetterRequest] = []

    async def write(self, request: LetterRequest) -> Draft:
        self.requests.append(request)
        answer = self.answers[request.job.ref].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def model() -> FakeModel:
    return FakeModel()


@pytest.fixture(autouse=True)
def file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """For every test, so that none writes into the file of the demo."""
    file = tmp_path / "letters.json"
    monkeypatch.setattr("cover_letter_agent.demo.record.LETTERS_FILE", file)
    return file


@pytest.fixture(autouse=True)
def pauses(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The pauses in seconds. No test really waits."""
    pauses: list[float] = []

    async def sleep(seconds: float) -> None:
        pauses.append(seconds)

    monkeypatch.setattr("cover_letter_agent.demo.record.sleep", sleep)
    return pauses


async def test_each_job_gets_a_first_letter_and_a_shorter_one(
    model: FakeModel, file: Path, pauses: list[float]
) -> None:
    await record(model, file)
    assert pauses == [12.0] * len(model.requests)  # at most 5 requests a minute

    letters = RecordedLetters(first=RIGHT, shorter=SHORTER)
    assert load_letters(file) == dict.fromkeys(REFS, letters)
    assert "Ärzte" in file.read_text(encoding="utf-8")  # I read this file too

    first, second = model.requests[:2]
    assert (first.previous, first.comment) == ("", "")
    assert second.previous == "von 2021 bis 2026 habe ich für Ärzte entwickelt."
    assert second.comment == "Bitte kürzer."


@pytest.mark.parametrize(
    ("answers", "letters"),
    [
        pytest.param(
            [WRONG, RIGHT, SHORTER],
            RecordedLetters(first=WRONG, corrected=RIGHT, shorter=SHORTER),
            id="first",
        ),
        # The demo shows one correction. So the shorter letter only has to be right.
        pytest.param(
            [RIGHT, WRONG, SHORTER],
            RecordedLetters(first=RIGHT, shorter=SHORTER),
            id="shorter",
        ),
    ],
)
async def test_a_mistake_of_the_model_and_its_correction(
    answers: list[Draft | Exception],
    letters: RecordedLetters,
    model: FakeModel,
    file: Path,
) -> None:
    model.answers[REFS[2]] = answers
    await record(model, file)
    assert load_letters(file)[REFS[2]] == letters


@pytest.mark.parametrize("answers", [[WRONG, WRONG], [RIGHT, WRONG, WRONG]])
async def test_a_letter_that_stays_wrong_is_printed_and_not_saved(
    answers: list[Draft | Exception], model: FakeModel, file: Path, capsys: Capsys
) -> None:
    model.answers[REFS[0]] = answers
    await record(model, file)
    assert list(load_letters(file)) == REFS[1:]
    out = capsys.readouterr().out
    assert f"  not saved, the check still finds:\n  {PROBLEM}\n" in out
    assert "\n  von 2019 bis 2026 habe ich für Ärzte entwickelt.\n" in out


async def test_the_next_start_goes_on_where_the_last_one_has_stopped(
    model: FakeModel, file: Path, capsys: Capsys
) -> None:
    limit = WriterError("HTTP 429")
    model.answers[REFS[2]] = [RIGHT, limit, RIGHT, SHORTER]
    with pytest.raises(StepError, match="HTTP 429"):
        await record(model, file)
    assert list(load_letters(file)) == REFS[:2]

    model.requests.clear()
    capsys.readouterr()
    await record(model, file)
    assert list(load_letters(file)) == REFS
    assert {request.job.ref for request in model.requests} == {*REFS[2:]}
    assert capsys.readouterr().out.count("recorded already") == 2


async def test_a_job_that_i_delete_is_recorded_again_at_its_place(file: Path) -> None:
    """Otherwise git would show the letters of all jobs below it as changed."""
    await record(FakeModel(), file)
    before = file.read_bytes()
    letters = load_letters(file)
    del letters[REFS[1]]
    save_letters(letters, file)
    assert file.read_bytes() != before

    await record(FakeModel(), file)
    assert file.read_bytes() == before


@pytest.fixture
def status(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The settings are there, and the service with the model answers with this."""
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example/v1")
    monkeypatch.setenv("LLM_MODEL", "first")
    monkeypatch.setenv("LLM_API_KEY", "xq7-Zw93")
    status = [200]

    def answer(request: httpx.Request) -> httpx.Response:
        choice = {"message": {"content": RIGHT.model_dump_json()}}
        return httpx.Response(status[0], json={"choices": [choice]})

    client = partial(OpenAIChat, transport=httpx.MockTransport(answer))
    monkeypatch.setattr("cover_letter_agent.my_runs.OpenAIChat", client)
    return status


def test_the_script_asks_the_model_in_my_settings(
    status: list[int], file: Path, capsys: Capsys
) -> None:
    assert main() == 0
    assert list(load_letters(file)) == REFS
    assert capsys.readouterr().out.startswith(
        "Frontend Entwickler (m/w/d) Vue und TypeScript, Beispiel Kliniksoftware GmbH\n"
        "  waiting 12 s ...\n"
        "  asking first ...\n"
        "  waiting 12 s ...\n"
        "  asking first ...\n"
        "  saved\n"
    )


def test_if_the_model_gives_no_letter_i_can_start_the_script_again(
    status: list[int], file: Path, capsys: Capsys
) -> None:
    status[0] = 403
    assert main() == 1
    err = capsys.readouterr().err
    assert err.startswith("record_demo: error: first: HTTP 403")
    assert err.endswith("What is saved stays, so you can start it again\n")
    assert not file.exists()


def test_without_settings_the_script_says_which_one_is_missing(capsys: Capsys) -> None:
    assert main() == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert "LLM_API_KEY: Field required" in err
