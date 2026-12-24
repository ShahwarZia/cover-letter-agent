from pathlib import Path

import pytest
from job_match_agent.profile import ProfileError
from jobsuche_client import JobDetails

from cover_letter_agent.inputs.job import Job
from cover_letter_agent.inputs.load import SAMPLES, load_inputs, load_sample
from cover_letter_agent.inputs.me import MeError

pytestmark = pytest.mark.anyio

REF = "10000-1234567890-S"


class FakeSource:
    """The same ad for every reference number. Records the requests."""

    def __init__(self) -> None:
        self.requests: list[str] = []

    async def details(self, reference_number: str) -> JobDetails:
        self.requests.append(reference_number)
        return JobDetails.model_validate(
            {
                "referenznummer": REF,
                "stellenangebotsTitel": "Softwareentwickler (m/w/d)",
                "firma": "Beispiel GmbH",
                "stellenangebotsart": "ARBEIT",
                "stellenangebotsBeschreibung": "Wir suchen Verstärkung.",
            }
        )


@pytest.fixture
def source() -> FakeSource:
    return FakeSource()


@pytest.fixture
def profile_file(tmp_path: Path) -> Path:
    return (SAMPLES / "profile.json").copy_into(tmp_path)


@pytest.fixture
def me_file(tmp_path: Path) -> Path:
    return (SAMPLES / "me.toml").copy_into(tmp_path)


async def test_the_inputs_are_the_ad_and_both_files(
    source: FakeSource, profile_file: Path, me_file: Path
) -> None:
    """The samples stand in for the real files, so their format must be the same."""
    inputs = await load_inputs(REF, source, profile_file, me_file)

    assert inputs.job == Job(
        ref=REF,
        title="Softwareentwickler (m/w/d)",
        employer="Beispiel GmbH",
        text="Wir suchen Verstärkung.",
    )
    assert inputs.profile == load_sample().profile
    assert inputs.me == load_sample().me
    assert source.requests == [REF]


async def test_a_missing_profile_costs_no_request(
    source: FakeSource, profile_file: Path, me_file: Path
) -> None:
    profile_file.unlink()
    with pytest.raises(ProfileError) as caught:
        await load_inputs(REF, source, profile_file, me_file)
    assert str(caught.value) == (
        f"{profile_file}: no profile yet, save one with job-match-mcp first"
    )
    assert source.requests == []


async def test_a_wrong_me_toml_costs_no_request(
    source: FakeSource, profile_file: Path, me_file: Path
) -> None:
    me_file.write_text("[contact]\n", encoding="utf-8")
    with pytest.raises(MeError, match="contact.name: Field required"):
        await load_inputs(REF, source, profile_file, me_file)
    assert source.requests == []


def test_the_sample_person_lacks_a_skill_that_the_sample_ad_asks_for() -> None:
    sample = load_sample()
    assert "Kubernetes" in sample.job.text
    assert "Kubernetes" not in f"{sample.profile} {sample.me}"
