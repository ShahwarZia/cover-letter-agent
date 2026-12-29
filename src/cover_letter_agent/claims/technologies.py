"""The names of technologies in a text. Vue.js, VueJS, Vue 2 and Vue 3 are all Vue."""

import re
from collections.abc import Iterable, Iterator
from functools import lru_cache

from job_match_agent.text import normalize, phrase_pattern

# Their spelling doesn't show that they are technologies. Add one if it is missing.
_WELL_KNOWN = frozenset(
    """
    Android Angular Ansible Azure Bash Bootstrap C# C++ Confluence Contao Copilot
    Cypress Dataverse Django Docker Drupal Dynamics Elasticsearch Excel Express
    Figma Firebase Flask Flutter Git Golang Grafana Hibernate Java Jenkins Jest Jira
    Kafka Kanban Kotlin Kubernetes Laravel Linux Magento Maven .NET Nginx Nuxt Ollama
    Oracle Pandas Perl Pinia Playwright Postgres Prisma Prometheus Pydantic Python
    React Redis Redux Ruby Rust Salesforce Sass Scala Scrum Selenium Serverless
    Shopify Shopware Spring Storybook Supabase Svelte Swift Symfony Tailwind
    Terraform Vite Vitest Vue Vuetify Vuex Webpack Windows
    """.split()
)
# These are spelled like one, but they don't say what you can do. Two are here for
# another reason: without its ".js", "Moment.js" would be found in "im Moment", and
# from "CI/CD" the "CI" is enough.
_GENERAL = frozenset(
    """
    AG AI API APIs B2B B2C CD CV DevTools eG EU FH GbR gGmbH GmbH HR IHK IT KG KGaA KI
    KMU LLC mbH Moment.js OHG PC PDF PDFs SaaS SE TH TU UG UI USA UX
    """.split()
)

_WORD = re.compile(r"(?<!\w)[A-Za-z][\w.+#]*\w")
_SPELLED_LIKE_ONE = re.compile(r"\w[A-Z0-9]|\.js$")  # NestJS, OAuth2, Next.js
# One or two digits, because in "Mit Vue 2023 ..." the number is a year.
_VERSION = r"[ -]?\d{1,2}(?:\.\d+)*(?!\w)"


class Technologies:
    """Also knows your skills, and the names in the brackets of your facts."""

    def __init__(self, facts: Iterable[str], skills: Iterable[str]) -> None:
        in_brackets = (name for fact in facts for name in _in_brackets(fact))
        self._sure = {*_WELL_KNOWN, *skills}
        self._known = {*self._sure, *in_brackets} - _GENERAL

    def is_sure(self, name: str) -> bool:
        """Otherwise it is only spelled like one, and "FHX" can also be a school."""
        return any(shows(known, name) for known in self._sure)

    def take_out(self, text: str) -> tuple[list[str], str]:
        """The names without a version, and the text without the names.

        Without them, because the 3 in "Vue 3" is no number that a fact has to show.
        """
        names = map(_one_spelling, self._known.union(_spelled_like_one(text)))
        # The longest name first, or "SQL Server" would be found as "SQL". And no
        # single letter: the "R" in "i. d. R." is no technology.
        longest_first = sorted({n for n in names if len(n) > 1}, key=len, reverse=True)
        any_name = "|".join(map(_pattern, longest_first))
        pattern = re.compile(
            rf"(?<!\w)((?:{any_name})(?:\.?[jJ][sS]|s)?)(?:{_VERSION})?(?!\w)"
        )
        return pattern.findall(text), pattern.sub(" ", text)


@lru_cache(maxsize=20_000)
def shows(fact: str, technology: str) -> bool:
    name = phrase_pattern(_one_name(technology))
    return name.search(normalize(_one_name(fact))) is not None


def _one_name(text: str) -> str:
    """Because an ad says "LLM" and "CI/CD", and a fact "Sprachmodell" and "CI"."""
    text = re.sub(r"\bSprachmodell(?:e|en|s)?\b", "LLM", text)
    return _one_spelling(text.replace("CI/CD", "CI"))


def _in_brackets(fact: str) -> Iterator[str]:
    """Only if one of the names is surely a technology: not from "(Listen, Briefe)"."""
    for bracket in re.findall(r"\(([^)]*)\)", fact):
        words = _WORD.findall(bracket)
        if _WELL_KNOWN.intersection(words) or _spelled_like_one(bracket):
            names = re.split(r"\s*[,;/&]\s*| und | mit ", bracket)
            # Not "jeden Monat" or "12 Kunden"
            yield from (name for name in names if re.match(r"\S*[A-Z]", name))


def _spelled_like_one(text: str) -> list[str]:
    return [
        word
        for word in _WORD.findall(text)
        if _SPELLED_LIKE_ONE.search(word) and word not in _GENERAL
    ]


@lru_cache(maxsize=20_000)
def _one_spelling(text: str) -> str:
    """Without ".js", a version and the "s" of "LLMs", for a name or a whole text.

    A name needs three letters to lose its version. Otherwise "S3" would be "S".
    """
    text = re.sub(r"(?<=\w)\.?[jJ][sS]\b|(?<=[A-Z]{2})s\b", "", text)
    return re.sub(rf"(?<=[^\W\d_]{{3}}){_VERSION}", "", text)


def _pattern(name: str) -> str:
    """In capitals if the name is: "REST" is a technology, "Rest" a German word."""
    return re.escape(name) if name.isupper() else f"(?i:{re.escape(name)})"
