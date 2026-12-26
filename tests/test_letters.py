"""The letters, asked over HTTP as the web app does it."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from ba import OTHER_REF, REF, FakeBA, job_ad
from jobsuche_client import JobsucheClient
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from writing import DRAFT, FALSE_DRAFT, WaitingWriter, open_test_runs

from cover_letter_agent.api.app import create_app
from cover_letter_agent.paths import data_folder, me_file, profile_file, runs_db
from cover_letter_agent.workflow.state import Decision
from cover_letter_agent.writer.types import WriterError

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("sample_files")]

FACT = (
    "Von 2022 bis 2025 habe ich bei der Muster Web GmbH als Softwareentwicklerin "
    "gearbeitet (Vue 3, TypeScript)."
)


@pytest.fixture
def ba() -> FakeBA:
    return FakeBA()


@pytest.fixture
def writer() -> WaitingWriter:
    return WaitingWriter()


@asynccontextmanager
async def _server(
    ba: FakeBA, writer: WaitingWriter
) -> AsyncIterator[httpx.AsyncClient]:
    """Runs the API, and stops it at the end.

    Not with ``TestClient``: that one runs the API in another thread, and from there a
    test can't tell the writer when to go on.
    """
    app = create_app(
        ba.open,
        open_runs=lambda report: open_test_runs(
            data_folder(), lambda job: writer, report
        ),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://localhost"
        ) as api,
    ):
        yield api


@pytest.fixture
async def api(ba: FakeBA, writer: WaitingWriter) -> AsyncIterator[httpx.AsyncClient]:
    async with _server(ba, writer) as client:
        yield client


async def _start(api: httpx.AsyncClient, ref: str = REF) -> str:
    """Clicks "Create letter". Returns the ID of the run."""
    answer = await api.post("/letters", json={"ref": ref})
    assert answer.status_code == 202
    run_id = answer.json()["run_id"]
    assert isinstance(run_id, str)
    return run_id


async def _states(api: httpx.AsyncClient) -> dict[str, dict[str, object]]:
    """The state of each letter in the list, in the same order."""
    letters = (await api.get("/letters")).json()
    return {letter["run_id"]: letter["state"] for letter in letters}


async def _until(api: httpx.AsyncClient, run_id: str, kind: str) -> None:
    """Asks for the letter again and again, until it has this state."""
    for _ in range(500):
        state = (await api.get(f"/letters/{run_id}")).json()["state"]
        if state["kind"] == kind:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"the letter is still {state}")


async def test_a_letter_from_the_click_to_the_review(
    api: httpx.AsyncClient, writer: WaitingWriter
) -> None:
    start = datetime.now(UTC)
    answer = await api.post("/letters", json={"ref": f" {REF} "})
    assert answer.status_code == 202
    new = answer.json()
    since = new["state"]["since"]
    assert start <= datetime.fromisoformat(since) <= datetime.now(UTC)
    assert new == {
        "run_id": new["run_id"],
        "job": {
            "ref": REF,
            "title": "Softwareentwickler (m/w/d)",
            "employer": "Beispiel GmbH",
        },
        "version": 0,
        "state": {"kind": "writing", "since": since, "step": None},
        "changed": [],
        "recipient": ["Beispiel GmbH", "Berlin"],
        "subject": [
            "Bewerbung als Softwareentwickler",
            f"Ihre Anzeige bei der Arbeitsagentur, Referenznummer {REF}",
        ],
        "has_address_from_ad": True,
        "text": "",
        "paragraphs": [],
        "facts": {},
        "gaps": [],
        "problems": [],
    }
    assert (await api.get(f"/letters/{new['run_id']}")).json() == new

    writer.answers.put_nowait(DRAFT)
    await _until(api, new["run_id"], "review")
    assert (await api.get(f"/letters/{new['run_id']}")).json() == new | {
        "version": 1,
        "state": {"kind": "review"},
        "text": "Sehr geehrte Damen und Herren,\n\n"
        "seit 2022 baue ich Webanwendungen.\n\n"
        "Über eine Einladung zu einem Gespräch freue ich mich.\n\n"
        "Mit freundlichen Grüßen",
        "paragraphs": [{"facts": ["F1"], "text": "Seit 2022 baue ich Webanwendungen."}],
        "facts": {
            "F1": {
                "text": FACT,
                "place": {"kind": "work", "employer": "Muster Web GmbH"},
            }
        },
        "gaps": ["Kubernetes"],
    }


async def test_the_page_can_show_what_happens(
    api: httpx.AsyncClient, writer: WaitingWriter
) -> None:
    first, second = await _start(api), await _start(api, OTHER_REF)
    assert (await _states(api))[second] == {"kind": "queued", "before": 1}

    await writer.asked.get()
    writer.answers.put_nowait(FALSE_DRAFT)
    await writer.asked.get()  # now it corrects the letter
    problem = "paragraph 1: the number 2018 is not in any fact of Muster Web"
    assert (await _states(api))[first]["step"] == {
        "kind": "corrects",
        "version": 1,
        "problems": [problem],
    }

    writer.answers.put_nowait(FALSE_DRAFT)
    await _until(api, first, "review")
    assert (await api.get(f"/letters/{first}")).json()["problems"] == [problem]
    assert (await _states(api))[second]["kind"] == "writing"


async def test_two_clicks_at_the_same_time_give_one_letter(
    api: httpx.AsyncClient,
) -> None:
    first, second = await asyncio.gather(_start(api), _start(api))
    assert first == second
    assert list(await _states(api)) == [first]


async def test_a_second_click_gives_the_same_letter_until_it_is_exported(
    api: httpx.AsyncClient, ba: FakeBA, writer: WaitingWriter
) -> None:
    old = await _start(api)
    writer.answers.put_nowait(DRAFT)
    await _until(api, old, "review")
    ad = ba.ads.pop(REF)
    assert await _start(api) == old  # it doesn't need the ad any more

    async with open_test_runs(data_folder(), lambda job: writer, print) as terminal:
        await terminal.decide(old, Decision(action="approve"))
    ba.ads[REF] = ad
    new = await _start(api)
    states = await _states(api)
    assert list(states) == [new, old]  # the last changed one comes first
    assert states[new]["kind"] == "writing"
    assert states[old] == {"kind": "exported"}


async def test_a_slow_job_board_stops_no_other_request(writer: WaitingWriter) -> None:
    asked, may_answer = asyncio.Event(), asyncio.Event()

    class SlowBA(FakeBA):
        def open(self) -> JobsucheClient:
            transport = httpx.MockTransport(self._answer_later)
            return JobsucheClient(transport=transport, max_retries=0)

        async def _answer_later(self, request: httpx.Request) -> httpx.Response:
            asked.set()
            await may_answer.wait()
            return self._answer(request)

    async with _server(SlowBA(), writer) as api:
        starting = asyncio.create_task(_start(api))
        await asked.wait()
        async with asyncio.timeout(5):
            assert await _states(api) == {}
        may_answer.set()
        assert list(await _states(api)) == [await starting]


async def test_a_failed_and_a_stopped_letter_after_a_restart(
    ba: FakeBA, writer: WaitingWriter
) -> None:
    async with _server(ba, writer) as api:
        failed, stopped = await _start(api), await _start(api, OTHER_REF)
        writer.answers.put_nowait(WriterError("no model gave a usable answer"))
        await _until(api, stopped, "writing")
        assert (await _states(api))[failed] == {
            "kind": "failed",
            "failed_step": "draft",
            "reason": "no model gave a usable answer",
        }

    async with _server(ba, writer) as api:
        assert await _states(api) == {
            # Only the server knew the reason. No run saves it.
            failed: {"kind": "failed", "failed_step": "draft", "reason": None},
            stopped: {"kind": "stopped"},
        }


async def test_an_old_run_without_any_values(api: httpx.AsyncClient) -> None:
    """Older code was killed right after its first save. Not even the job is known."""
    async with AsyncSqliteSaver.from_conn_string(str(runs_db())) as saver:
        await saver.aput(
            {"configurable": {"thread_id": "killed", "checkpoint_ns": ""}},
            empty_checkpoint(),
            {"source": "input", "step": -1},
            {},
        )
    short = {
        "run_id": "killed",
        "job": None,
        "version": 0,
        "state": {"kind": "stopped"},
    }
    assert (await api.get("/letters")).json() == [short]
    details = (await api.get("/letters/killed")).json()
    assert details == details | short


async def test_an_unknown_letter(api: httpx.AsyncClient) -> None:
    answer = await api.get("/letters/nope")
    assert answer.status_code == 404
    assert answer.json() == {"detail": "there is no such letter"}


async def test_the_settings_come_first(
    api: httpx.AsyncClient,
    ba: FakeBA,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Everything else is missing too, but only the settings are reported."""
    monkeypatch.delenv("LLM_MODEL")
    me_file().unlink()
    ba.ads.clear()
    answer = await api.post("/letters", json={"ref": REF})
    assert answer.status_code == 409
    assert answer.json() == {
        "detail": "the settings for the model can't be used, the terminal says why"
    }
    assert caplog.messages == [
        "LLM_MODEL: Field required. "
        f"Copy .env.example to {tmp_path / '.env'} and fill it in"
    ]


@pytest.mark.parametrize(
    ("file", "detail"),
    [
        (me_file, "your me.toml can't be used, the terminal says why"),
        (
            profile_file,
            "there is no profile that can be used, save one with job-match-mcp",
        ),
    ],
)
async def test_only_the_terminal_says_where_my_files_are(
    file: Callable[[], Path],
    detail: str,
    api: httpx.AsyncClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    file().unlink()
    answer = await api.post("/letters", json={"ref": REF})
    assert (answer.status_code, answer.json()) == (409, {"detail": detail})
    [message] = caplog.messages
    assert message.startswith(f"{file()}: ")
    assert await _states(api) == {}


@pytest.mark.parametrize(
    ("ad", "status", "detail"),
    [
        pytest.param(None, 404, "there is no such job ad, or it is gone", id="gone"),
        pytest.param(b"{}", 502, "the job board gave no usable answer", id="odd"),
        pytest.param(
            job_ad(REF, " "),
            409,
            "this job ad has no text, so no letter can answer it",
            id="no-text",
        ),
    ],
)
async def test_an_ad_that_cant_be_used(
    ad: bytes | None, status: int, detail: str, api: httpx.AsyncClient, ba: FakeBA
) -> None:
    if ad is None:
        del ba.ads[REF]
    else:
        ba.ads[REF] = ad
    answer = await api.post("/letters", json={"ref": REF})
    assert (answer.status_code, answer.json()) == (status, {"detail": detail})
    assert await _states(api) == {}


@pytest.mark.parametrize("body", [{}, {"ref": " "}, {"ref": "1" * 41}])
async def test_a_click_without_a_usable_reference_number(
    body: dict[str, str], api: httpx.AsyncClient
) -> None:
    assert (await api.post("/letters", json=body)).status_code == 422
    assert await _states(api) == {}
