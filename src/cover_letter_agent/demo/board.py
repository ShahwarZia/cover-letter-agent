"""The job board of the demo. It needs no network, because its ads are files."""

from job_match_agent.text import normalize
from job_match_agent.tools import job_city
from jobsuche_client import JobDetails, JobsucheError, JobSummary, SearchResult

from cover_letter_agent.claims.technologies import shows
from cover_letter_agent.demo.files import JOBS


class DemoBoard:
    """Answers like ``JobsucheClient``, also with the same error for an unknown number.

    So the rest of the app doesn't notice the difference.
    """

    def __init__(self) -> None:
        ads = [
            JobDetails.model_validate_json(file.read_bytes())
            for file in sorted(JOBS.glob("*.json"))
        ]
        self._ads = {ad.reference_number: ad for ad in ads}

    @property
    def refs(self) -> list[str]:
        """The reference numbers of all jobs."""
        return list(self._ads)

    async def search(
        self,
        what: str | None = None,
        where: str | None = None,
        *,
        radius_km: int | None = None,
        size: int = 25,
    ) -> SearchResult:
        """``radius_km`` counts for nothing. An ad only has to be in the right city."""
        found = [
            # A search gives less of an ad than details(). Pydantic drops the rest.
            JobSummary.model_validate(ad.model_dump())
            for ad in self._ads.values()
            if _has_words(ad, what or "") and _is_in(ad, where)
        ]
        return SearchResult(total=len(found), page=1, size=size, jobs=found[:size])

    async def details(self, reference_number: str) -> JobDetails:
        """Raises ``JobsucheError``."""
        ad = self._ads.get(reference_number)
        if ad is None:
            raise JobsucheError(status_code=404, url="")
        return ad


def _has_words(ad: JobDetails, search_term: str) -> bool:
    """Whether the title or the text has every word of the search term.

    A part of a longer word is enough, so "Entwickler" finds a "Softwareentwickler". And
    "Vue.js" finds "Vue 3", because the check of a letter takes them as the same too.
    """
    text = f"{ad.title}\n{ad.description or ''}"
    # "Frontend-Entwickler" is two words, because many ads write it without the hyphen.
    words = normalize(search_term).replace("-", " ").split()
    return all(word in normalize(text) or shows(text, word) for word in words)


def _is_in(ad: JobDetails, where: str | None) -> bool:
    """``where`` can say more than the city, for example "10115 Berlin"."""
    city = job_city(ad, None) or ""
    return where is None or normalize(city) in normalize(where)
