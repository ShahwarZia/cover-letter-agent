"""All inputs of a letter, loaded and checked before its run starts."""

from pathlib import Path

from job_match_agent.profile import Profile, ProfileError, load_profile
from pydantic import BaseModel, ConfigDict

from cover_letter_agent.inputs.job import Job, JobSource, load_job
from cover_letter_agent.inputs.me import Me, load_me

SAMPLES = Path(__file__).parent / "samples"


class Inputs(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    job: Job
    profile: Profile
    me: Me


async def load_inputs(
    ref: str, source: JobSource, profile_file: Path, me_file: Path
) -> Inputs:
    """Raises ``ProfileError``, ``MeError`` or ``JobError``.

    The two files come first, so that a typo in them costs no request.
    """
    profile = _load_profile(profile_file)
    me = load_me(me_file)
    job = await load_job(ref, source)
    return Inputs(job=job, profile=profile, me=me)


def load_sample() -> Inputs:
    """A fictional person and ad. Needs no network and none of your files."""
    return Inputs(
        job=Job.model_validate_json((SAMPLES / "job.json").read_bytes()),
        profile=load_profile(SAMPLES / "profile.json"),
        me=load_me(SAMPLES / "me.toml"),
    )


def _load_profile(file: Path) -> Profile:
    # Without this check, load_profile would name a command of job-match-agent,
    # but this profile comes from job-match-mcp.
    if not file.exists():
        raise ProfileError(f"{file}: no profile yet, save one with job-match-mcp first")
    return load_profile(file)
