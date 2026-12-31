import traceback
from pathlib import Path

import pytest

from cover_letter_agent.inputs.me import (
    Contact,
    Me,
    MeError,
    NoContactError,
    NoFactsError,
    Place,
    load_contact,
    load_facts,
    load_me,
)

WORK = '[facts.work."Muster Web GmbH"]'
ME = f"""\
[contact]
name = "Mara Beispiel"
street = "Musterweg 1"
city = "10115 Berlin"
email = "mara.beispiel@example.org"
phone = "030 23125001"

{WORK}
F1 = "Ich habe drei Jahre mit Vue 3 gearbeitet."
F2 = "Ich habe für Werkstätten entwickelt."

[facts.own_projects]
F3 = "Ich habe eine App für Rezepte gebaut."

[facts.education]
F4 = "Ich habe einen Bachelor in Medieninformatik."

[facts.about_me]
F5 = "Ich frage gern die Leute, die ein Programm benutzen."
"""
CONTACT = Contact(
    name="Mara Beispiel",
    street="Musterweg 1",
    city="10115 Berlin",
    email="mara.beispiel@example.org",
    phone="030 23125001",
)


@pytest.fixture
def file(tmp_path: Path) -> Path:
    return tmp_path / "me.toml"


def _me(old: str, new: str) -> bytes:
    """The valid file with one change."""
    assert old in ME
    return ME.replace(old, new).encode()


def _facts(count: int, chars: int) -> str:
    """The last IDs up to F99, each with a text of ``chars`` characters."""
    ids = range(100 - count, 100)
    return "\n".join(f'F{number} = "{"x" * chars}"' for number in ids)


def test_a_file_from_a_windows_editor(file: Path) -> None:
    text = ME.replace('"Mara Beispiel"', '" Mara Beispiel "')
    file.write_bytes(b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode())

    assert load_me(file) == Me(
        contact=CONTACT,
        facts={
            "F1": "Ich habe drei Jahre mit Vue 3 gearbeitet.",
            "F2": "Ich habe für Werkstätten entwickelt.",
            "F3": "Ich habe eine App für Rezepte gebaut.",
            "F4": "Ich habe einen Bachelor in Medieninformatik.",
            "F5": "Ich frage gern die Leute, die ein Programm benutzen.",
        },
        places={
            "F1": Place(kind="work", employer="Muster Web GmbH"),
            "F2": Place(kind="work", employer="Muster Web GmbH"),
            "F3": Place(kind="own_project"),
            "F4": Place(kind="education"),
            "F5": Place(kind="about_me"),
        },
    )


@pytest.mark.parametrize(
    ("text", "fields"),
    [
        ("Mit freundlichen Grüßen\n\nMara\nBeispiel", ["name"]),
        ("MUSTERWEG 1, 10115  Berlin", ["street", "city"]),
        ("Schreiben Sie an Mara.Beispiel@example.org.", ["email"]),
        ("Meine Nummer ist 030 23125001.", ["phone"]),
        ("Meine Nummer ist 030/231 25-001.", ["phone"]),
        ("Meine Nummer ist +49 30 23125001.", ["phone"]),
        ("Seit 2022 wohne ich in Berlin, nicht weit vom Musterweg 12.", []),
    ],
)
def test_contact_details_are_found_however_they_are_written(
    text: str, fields: list[str]
) -> None:
    assert CONTACT.found_in(text) == fields


def test_a_city_without_its_postal_code_is_no_contact_detail() -> None:
    contact = CONTACT.model_copy(update={"city": "Berlin"})
    text = "Ich habe bei der Muster Web GmbH in Berlin gearbeitet."
    assert contact.found_in(text) == []
    assert contact.found_in(f"{text} Ich wohne im Musterweg 1, Berlin.") == ["street"]


def test_a_phone_without_a_number_is_not_in_every_text() -> None:
    contact = CONTACT.model_copy(update={"phone": "auf Anfrage"})
    assert contact.found_in("Seit 2022 baue ich Webanwendungen.") == []


def test_a_space_in_the_name_of_an_employer_loses_no_fact(file: Path) -> None:
    again = '[facts.work."Muster Web GmbH "]'
    file.write_bytes(_me("[facts.own_projects]", again))

    me = load_me(file)
    assert me.places["F1"] == me.places["F3"]
    assert me.facts.keys() == me.places.keys() == {"F1", "F2", "F3", "F4", "F5"}


def test_the_limits_themselves_are_fine(file: Path) -> None:
    contact, _ = ME.split(WORK)
    contact = contact.replace("Mara Beispiel", "x" * 100)
    file.write_text(f"{contact}{WORK}\n{_facts(60, 400)}", encoding="utf-8")

    me = load_me(file)
    assert len(me.contact.name) == 100
    assert len(me.facts) == 60


def test_without_facts_it_is_no_damaged_file(file: Path) -> None:
    """The web app makes such a file from the contact details of a new user."""
    contact, _ = ME.split(WORK)
    for text in (contact, f"{contact}{WORK}\n", f"{contact}[facts]\n"):
        file.write_text(text, encoding="utf-8")
        assert load_contact(file) == CONTACT
        assert load_facts(file) == ({}, {})
        with pytest.raises(NoFactsError) as caught:
            load_me(file)
        assert str(caught.value) == f"{file}: there are no facts yet"


def test_a_mistake_in_a_fact_doesnt_hide_the_contact_details(file: Path) -> None:
    file.write_bytes(_me("Ich habe für Werkstätten entwickelt.", ""))
    assert load_contact(file) == CONTACT
    with pytest.raises(MeError, match="facts.F2: is empty"):
        load_facts(file)


def test_a_mistake_in_the_contact_details(file: Path) -> None:
    file.write_bytes(_me("Mara Beispiel", ""))
    with pytest.raises(MeError) as caught:
        load_contact(file)
    assert str(caught.value) == f"{file}: contact.name: is empty"


@pytest.mark.parametrize("content", [None, "", "[facts.education]\nF1 = 'x'"])
def test_no_contact_details_are_no_mistake_either(
    content: str | None, file: Path
) -> None:
    if content is not None:
        file.write_text(content)
    with pytest.raises(NoContactError) as caught:
        load_contact(file)
    assert str(caught.value) == f"{file}: there are no contact details yet"


WRONG_ID = "[key]: String should match pattern '^F[1-9][0-9]{0,2}$'"
NO_PLACE = (
    'facts: each fact must be a text under [facts.work."EMPLOYER"], '
    "[facts.own_projects], [facts.education] or [facts.about_me]"
)


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        pytest.param(None, "No such file or directory", id="missing-file"),
        pytest.param(b"Gr\xfc\xdfe", "not a UTF-8 text file", id="not-utf-8"),
        pytest.param(
            _me('"Mara Beispiel"', "Mara Beispiel"),
            "Invalid value (at line 2, column 8)",
            id="broken-toml",
        ),
        pytest.param(
            _me("email", "emial"),
            "contact.email: Field required; "
            "contact.emial: Extra inputs are not permitted",
            id="typo-in-a-key",
        ),
        pytest.param(
            _me("030 23125001", " "), "contact.phone: is empty", id="empty-field"
        ),
        pytest.param(
            _me("Ich habe für Werkstätten entwickelt.", ""),
            "facts.F2: is empty",
            id="empty-fact",
        ),
        pytest.param(
            _me("Mara Beispiel", "x" * 101),
            "contact.name: String should have at most 100 characters",
            id="long-field",
        ),
        pytest.param(_me("F2", "Fact2"), f"facts.Fact2.{WRONG_ID}", id="wrong-id"),
        pytest.param(_me("F2", "F0"), f"facts.F0.{WRONG_ID}", id="id-below-f1"),
        pytest.param(_me("F2", "F1000"), f"facts.F1000.{WRONG_ID}", id="id-above-f999"),
        pytest.param(
            _me("Ich habe für Werkstätten entwickelt.", "x" * 401),
            "facts.F2: String should have at most 400 characters",
            id="long-fact",
        ),
        pytest.param(
            ME.split("F1")[0].encode(), "there are no facts yet", id="no-facts"
        ),
        pytest.param(
            _me("F1", f"{_facts(56, 1)}\nF1"),
            "facts: Dictionary should have at most 60 items after validation, not more",
            id="61-facts-in-four-tables",
        ),
        pytest.param(_me(WORK, "[facts]"), NO_PLACE, id="old-format"),
        pytest.param(_me(WORK, "[facts.work]"), NO_PLACE, id="no-employer"),
        pytest.param(_me("Muster Web GmbH", " "), NO_PLACE, id="employer-without-name"),
        pytest.param(
            _me('"Muster Web GmbH"', "Muster.de"),
            NO_PLACE,
            id="employer-without-quotes",
        ),
        pytest.param(_me("work.", ""), NO_PLACE, id="employer-in-the-wrong-table"),
        pytest.param(_me("own_projects", "projects"), NO_PLACE, id="unknown-place"),
        pytest.param(_me("F4", "F1"), "facts: there twice: F1", id="id-in-two-tables"),
        pytest.param(
            _me("F2", "F1"),
            "this key or table is there twice (at line 10, column 44)",
            id="id-twice-in-one-table",
        ),
        pytest.param(
            _me("[facts.education]", WORK),
            "this key or table is there twice (at line 15, column 30)",
            id="employer-twice",
        ),
        pytest.param(
            b'facts.work = {"Muster" = {}, "Muster" = {}}',
            "this key or table is there twice (at line 1, column 43)",
            id="employer-twice-in-one-line",
        ),
    ],
)
def test_an_error_names_the_place_but_no_value(
    content: bytes | None, problem: str, file: Path
) -> None:
    if content is not None:
        file.write_bytes(content)

    with pytest.raises(MeError) as caught:
        load_me(file)
    assert str(caught.value) == f"{file}: {problem}"
    # Not even a traceback shows a value or an employer.
    shown = "".join(traceback.format_exception(caught.value))
    assert "Mara" not in shown
    assert "Muster" not in shown
