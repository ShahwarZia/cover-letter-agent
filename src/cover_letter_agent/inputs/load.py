"""All inputs of a letter, loaded before its run starts and again at each decision."""

from pathlib import Path

from job_match_agent.profile import Profile, ProfileError, load_profile
from pydantic import BaseModel, ConfigDict

from cover_letter_agent.inputs.job import Job, JobSource, load_job
from cover_letter_agent.inputs.me import Me, load_me

SAMPLES = Path(__file__).parent / "samples"

# The ref in job.json. Never change it: saved sample runs are recognised by it,
# and one that isn't would get your real files.
SAMPLE_REF = "10000-0000000000-S"


class NoProfileError(ProfileError):
    """You have no saved profile yet. Any other ``ProfileError``: it is damaged."""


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
    profile = load_saved_profile(profile_file)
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


def refresh_inputs(inputs: Inputs, profile_file: Path, me_file: Path) -> Inputs:
    """The same job ad, with the two files as they are now.

    A sample stays as it is, so that the fictional ad never gets your real data.
    Raises ``ProfileError`` or ``MeError``.
    """
    if inputs.job.ref == SAMPLE_REF:
        return inputs
    return Inputs(
        job=inputs.job, profile=load_saved_profile(profile_file), me=load_me(me_file)
    )


def load_saved_profile(file: Path) -> Profile:
    """The profile from your CV or from job-match-mcp. Raises ``ProfileError``."""
    # Without this check, load_profile would name a command of job-match-agent, which
    # saves its profile elsewhere.
    if not file.exists():
        raise NoProfileError(
            f"{file}: no profile yet, make one from your CV or save one with "
            "job-match-mcp first"
        )
    return load_profile(file)
