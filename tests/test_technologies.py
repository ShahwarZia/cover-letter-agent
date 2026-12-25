import pytest

from cover_letter_agent.claims.technologies import Technologies, shows


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Mit Vue 3.4, Node.js 20 und LLMs.", ["Vue", "Node.js", "LLMs"]),
        ("Mit C#, .NET 8 und HTML5.", ["C#", ".NET", "HTML"]),
        ("Mit AWS S3 und ES2022.", ["AWS", "S3", "ES2022"]),
        ("Mit KI, PDFs und APIs bei der Muster GmbH.", []),
        ("Den Rest mache ich i. d. R. schnell.", []),
        ("Im Moment lerne ich Moment.js.", []),
        ("Ich baue eine CI/CD-Pipeline.", ["CI"]),
    ],
)
def test_the_technologies_in_a_text(text: str, found: list[str]) -> None:
    assert Technologies([], ["REST", "R", "KI"]).take_out(text)[0] == found


def test_my_facts_and_skills_name_technologies_too() -> None:
    facts = [
        "Ich habe Seiten gebaut (TYPO3, Fluid und SQL Server mit Docker, 12 Kunden).",
        "Ich habe das Büro betreut (Briefe, Rechnungen).",
    ]
    text = "Fluid, Keycloak, SQL Server, Docker, 12 Kunden, Seiten und Briefe"
    found, _ = Technologies(facts, ["Keycloak"]).take_out(text)
    assert found == ["Fluid", "Keycloak", "SQL Server", "Docker"]


@pytest.mark.parametrize(
    ("name", "is_sure"),
    [("Python", True), ("VueJS", True), ("PHP", True), ("FHX", False)],
)
def test_a_name_in_capitals_can_also_be_a_school(name: str, is_sure: bool) -> None:
    """Unless it is a skill, like PHP here."""
    technologies = Technologies(
        ["Ich habe an der FHX studiert (FHX, Python)."], ["PHP"]
    )
    assert technologies.take_out(name)[0] == [name]
    assert technologies.is_sure(name) == is_sure


def test_a_version_is_no_number_of_the_text_but_a_year_is() -> None:
    _, rest = Technologies([], []).take_out("Mit Vue 3 und Python 2023 für 40 Kunden")
    assert rest.split() == ["Mit", "und", "2023", "für", "40", "Kunden"]


@pytest.mark.parametrize("technology", ["Vue", "Vue.js", "VueJS", "Vue 2", "vue3"])
@pytest.mark.parametrize("fact", ["(Vue 3)", "(Vue.js)", "mit Vue2 gebaut"])
def test_every_vue_is_the_same(fact: str, technology: str) -> None:
    assert shows(fact, technology)


@pytest.mark.parametrize(
    ("fact", "technology"),
    [
        ("mit einem LLM", "LLMs"),
        ("mit LLMs", "LLM"),
        ("mit einem Sprachmodell", "LLM"),
        ("mit KI-Sprachmodellen", "LLMs"),
        ("mit CI", "CI/CD"),
        ("(GitLab CI, Docker)", "CI/CD"),
        ("mit CI/CD", "CI"),
    ],
)
def test_two_names_for_the_same(fact: str, technology: str) -> None:
    assert shows(fact, technology)


@pytest.mark.parametrize(
    ("fact", "technology"),
    [("(Vuetify)", "Vue"), ("(JavaScript)", "Java"), ("(S4)", "S3")],
)
def test_another_technology_is_not_shown(fact: str, technology: str) -> None:
    assert not shows(fact, technology)
