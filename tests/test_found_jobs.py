"""Which jobs are new, and which ones I don't want."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from job_match_mcp.results import Counts, FoundJob

from cover_letter_agent.found_jobs import FoundJobs, UsedSearch

BERLIN = UsedSearch(search_terms=["Vue", "Nuxt"], where="Berlin", radius_km=25)
HAMBURG = BERLIN.model_copy(update={"where": "Hamburg"})


@pytest.fixture
def last(tmp_path: Path) -> Path:
    return tmp_path / "data" / "found-jobs.json"


@pytest.fixture
def known(tmp_path: Path) -> Path:
    return tmp_path / "data" / "known-jobs.json"


@pytest.fixture
def jobs(last: Path, known: Path) -> FoundJobs:
    return FoundJobs(last, known)


def _search(
    jobs: FoundJobs, search: UsedSearch, *refs: str, failed_searches: int = 0
) -> None:
    counts = Counts(
        searches=2,
        failed_searches=failed_searches,
        found=len(refs),
        read=len(refs),
        failed=0,
        gone=0,
        not_read=0,
        more_on_board=0,
    )
    found = [
        FoundJob(
            ref=ref,
            title="Entwickler (m/w/d)",
            employer="Beispiel GmbH",
            city=None,
            skill_hits=[],
            prescore="0 of 5",
            languages=[],
            link="https://example.com",
        )
        for ref in refs
    ]
    jobs.save(search, counts, found)


def _new(jobs: FoundJobs) -> list[str]:
    return [job.ref for job in jobs.get().jobs if job.is_new]


def _hidden(jobs: FoundJobs) -> list[str]:
    return [job.ref for job in jobs.get().jobs if job.is_hidden]


def _wait(known: Path, hours: float) -> None:
    """Makes all saved times older, as if so much time had passed."""
    saved = json.loads(known.read_text())
    for times in (saved["first_found"], saved["first_run"]):
        for name, time in times.items():
            earlier = datetime.fromisoformat(time) - timedelta(hours=hours)
            times[name] = earlier.isoformat()
    known.write_text(json.dumps(saved))


def test_a_job_is_new_for_24_hours(jobs: FoundJobs, known: Path) -> None:
    _search(jobs, BERLIN, "A", "B")
    assert _new(jobs) == []  # the first run

    _wait(known, 48)
    _search(jobs, BERLIN, "A", "B", "C")
    assert _new(jobs) == ["C"]

    _wait(known, 23)
    _search(jobs, BERLIN, "C", "A", "D")  # searching again changes nothing for C
    assert _new(jobs) == ["C", "D"]

    _wait(known, 2)
    assert _new(jobs) == ["D"]  # also without a search


def test_each_search_has_a_first_run_of_its_own(jobs: FoundJobs, known: Path) -> None:
    _search(jobs, BERLIN, "A")
    _wait(known, 48)
    _search(jobs, HAMBURG, "H")
    assert _new(jobs) == []
    _search(jobs, HAMBURG, "H", "I")
    assert _new(jobs) == ["I"]
    _search(jobs, BERLIN, "A", "B")
    assert _new(jobs) == ["B"]


@pytest.mark.parametrize(
    ("change", "is_same"),
    [
        ({"search_terms": ["nuxt", "Vue"]}, True),
        ({"where": "berlin"}, True),
        ({"is_own": True}, True),
        ({"search_terms": ["Vue"]}, False),
        ({"radius_km": 50}, False),
    ],
)
def test_the_same_words_and_place_are_the_same_search(
    jobs: FoundJobs, change: dict[str, object], is_same: bool
) -> None:
    _search(jobs, BERLIN, "A")
    _search(jobs, BERLIN.model_copy(update=change), "A", "B")
    assert _new(jobs) == (["B"] if is_same else [])


def test_a_half_failed_search_is_no_first_run(jobs: FoundJobs) -> None:
    """Otherwise all jobs of the other half would be new the next time."""
    _search(jobs, BERLIN, "A", failed_searches=1)
    assert _new(jobs) == []
    _search(jobs, BERLIN, "A", "B")
    assert _new(jobs) == []
    _search(jobs, BERLIN, "A", "B", "C")
    assert _new(jobs) == ["C"]


def test_no_later_search_brings_a_hidden_job_back(
    jobs: FoundJobs, last: Path, known: Path
) -> None:
    _search(jobs, BERLIN, "A", "B")
    for _ in range(2):  # a second click changes nothing
        jobs.hide("A", hidden=True)
    assert _hidden(jobs) == ["A"]
    _search(jobs, HAMBURG, "H")
    assert _hidden(jobs) == []  # it isn't in this list
    last.write_text("damaged")
    _search(jobs, BERLIN, "B", "A")
    assert _hidden(FoundJobs(last, known)) == ["A"]  # also after a restart

    for _ in range(2):
        jobs.hide("A", hidden=False)
    assert _hidden(jobs) == []


def test_a_damaged_file_with_my_decisions_is_kept(
    jobs: FoundJobs, known: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _search(jobs, BERLIN, "A")
    known.write_text('{"hidden": ["A"')
    assert _hidden(jobs) == []
    jobs.hide("B", hidden=True)  # it would replace the file
    assert known.with_suffix(".broken").read_text() == '{"hidden": ["A"'
    [message] = caplog.messages
    assert message.startswith(f"{known}: ")
    assert message.endswith(
        "It is known-jobs.broken now, and the jobs that you have hidden are back"
    )
    assert _new(jobs) == []
