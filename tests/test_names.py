import pytest

from cover_letter_agent.claims.names import has_name, short_name, without_names


@pytest.mark.parametrize(
    ("company", "short"),
    [
        ("Muster Web", "Muster Web"),
        ("Muster Web, Berlin", "Muster Web"),
        ("Muster Web GmbH, Berlin", "Muster Web"),
        ("Muster Web GmbH & Co. KG (Berlin)", "Muster Web"),
        ("MUSTER WEB GMBH", "MUSTER WEB"),
        ("Muster e. V.", "Muster"),
        ("Haus am See", "Haus am See"),
        ("(Berlin)", "(Berlin)"),  # an empty name would be in every text
        ("", ""),
    ],
)
def test_the_short_name_has_no_city_and_no_legal_form(company: str, short: str) -> None:
    assert short_name(company) == short


@pytest.mark.parametrize(
    ("name", "is_there"),
    [("Muster Web", True), ("MUSTER WEB", True), ("Muster", True), ("Mus", False)],
)
def test_a_text_names_a_company(name: str, is_there: bool) -> None:
    assert has_name("Bei der Muster Web GmbH war ich gern.", name) == is_there


def test_an_ad_without_the_name_of_a_company() -> None:
    text = "Mit C++."
    assert not has_name(text, "")
    assert without_names(text, [""]) == text


def test_a_text_without_the_names() -> None:
    text = without_names("Bei 1&1 und im BMW-Team", ["1&1", "bmw"])
    assert text.split() == ["Bei", "und", "im", "-Team"]
