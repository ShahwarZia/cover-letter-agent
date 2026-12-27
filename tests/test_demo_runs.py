from pathlib import Path

import pytest

from cover_letter_agent.demo.board import DemoBoard
from cover_letter_agent.demo.files import ME_FILE, PROFILE_FILE
from cover_letter_agent.demo.runs import open_demo_runs
from cover_letter_agent.inputs.load import load_inputs
from cover_letter_agent.paths import me_file, profile_file, signature_file
from cover_letter_agent.workflow.state import Decision
from cover_letter_agent.writer.fake import FakeWriter

pytestmark = pytest.mark.anyio


async def test_nothing_of_mine_goes_in_and_nothing_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """My own files are broken here, and an approval doesn't even notice it."""
    for mine in (me_file(), profile_file(), signature_file().with_suffix(".jpg")):
        mine.parent.mkdir(exist_ok=True)
        mine.write_text("broken")
    folder = tmp_path / "temporary"
    folder.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(folder))

    board = DemoBoard()
    inputs = await load_inputs(board.refs[0], board, PROFILE_FILE, ME_FILE)
    async with open_demo_runs(lambda job: FakeWriter(), lambda event: None) as runs:
        run_id = (await runs.start(inputs)).run_id
        letter = await runs.decide(run_id, Decision(action="approve"))
        pdf = Path(letter.path)
        assert pdf.is_file()
        assert folder in pdf.parents
    assert list(folder.iterdir()) == []
