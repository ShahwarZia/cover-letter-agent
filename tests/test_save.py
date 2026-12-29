"""Writing into ``me.toml``: what I have written there by hand stays."""

from difflib import ndiff
from pathlib import Path

import pytest

from cover_letter_agent.demo.files import ME_FILE
from cover_letter_agent.files import NotSavedError
from cover_letter_agent.inputs.me import (
    Contact,
    MeError,
    NoContactError,
    Place,
    load_contact,
    load_facts,
)
from cover_letter_agent.inputs.save import add_facts, add_new_facts, save_contact

CONTACT = Contact(
    name="Mara Beispiel",
    street="Musterweg 1",
    city="10115 Berlin",
    email="mara.beispiel@example.org",
    phone="030 23125001",
)
HEAD = """\
[contact]
name = "Mara Beispiel"  # as in my CV
street = 'Musterweg 1'
city = "10115 Berlin"
email = "mara.beispiel@example.org"
phone = "030 23125001"
"""
PRAXIS = Place(kind="work", employer="Muster Praxissoftware GmbH")
NEW = Place(kind="work", employer='Neue "X" AG & Co. KG')
OWN = Place(kind="own_project")
STUDIES = Place(kind="education")
ABOUT_ME = Place(kind="about_me")
FACTS = [
    (PRAXIS, 'Ich habe den "Import" gebaut.'),
    (NEW, "Ich war dort."),
    (OWN, "Zeile\nzwei"),
    (STUDIES, "Ich habe C:\\ gelernt."),
    (ABOUT_ME, " Ich bin neugierig. "),
]


@pytest.fixture
def file(tmp_path: Path) -> Path:
    return tmp_path / "me.toml"


def _changes(before: str, file: Path) -> list[str]:
    after = file.read_text("utf-8")
    lines = ndiff(before.splitlines(), after.splitlines())
    return [line for line in lines if line[:2] in ("+ ", "- ") and line.strip("+- ")]


def test_new_facts_go_to_their_place(file: Path) -> None:
    before = ME_FILE.read_text("utf-8")
    file.write_text(before, "utf-8")
    assert add_facts(FACTS, file) == ["F13", "F14", "F15", "F16", "F17"]
    assert _changes(before, file) == [
        '+ F13 = "Ich habe den \\"Import\\" gebaut."',
        '+ [facts.work."Neue \\"X\\" AG & Co. KG"]',
        '+ F14 = "Ich war dort."',
        '+ F15 = "Zeile\\nzwei"',
        '+ F16 = "Ich habe C:\\\\ gelernt."',
        '+ F17 = "Ich bin neugierig."',
    ]
    texts, places = load_facts(file)
    assert (texts["F15"], places["F15"]) == ("Zeile\nzwei", OWN)
    assert (texts["F14"], places["F14"]) == ("Ich war dort.", NEW)


def test_the_first_facts_of_a_new_file(file: Path) -> None:
    save_contact(CONTACT, file)
    assert load_contact(file) == CONTACT
    assert load_facts(file) == ({}, {})
    assert add_facts(FACTS[:1], file) == ["F1"]
    assert add_facts([], file) == []
    assert add_facts(FACTS[1:], file) == ["F2", "F3", "F4", "F5"]
    assert list(load_facts(file).places.values()) == [place for place, _ in FACTS]


def test_an_id_never_gets_another_text(file: Path) -> None:
    """Saved letters name them. So it doesn't fill the hole between F3 and F120."""
    file.write_text(f'{HEAD}[facts.about_me]\nF3 = "x"\nF120 = "y"\n', "utf-8")
    assert add_facts([(ABOUT_ME, "z"), (STUDIES, "z")], file) == ["F121", "F122"]


def test_the_same_facts_twice_are_there_once(file: Path) -> None:
    file.write_text(f'{HEAD}[facts.about_me]\nF7 = "x"\n', "utf-8")
    # The same words at another place are another fact.
    facts = [(STUDIES, "x"), (ABOUT_ME, "x"), (STUDIES, "y"), (STUDIES, "x")]
    assert add_new_facts(facts, file) == ["F8", "F7", "F9", "F8"]
    after = file.read_text("utf-8")
    assert add_new_facts(facts, file) == ["F8", "F7", "F9", "F8"]
    assert file.read_text("utf-8") == after


def test_no_new_fact_needs_no_file(file: Path) -> None:
    assert add_new_facts([], file) == []
    assert not file.exists()


COMMENTS = f"""\
# My own file
{HEAD}
[facts.education]
F1 = "x"  # behind it
# below it

# Now about me
[facts.about_me]
# nothing yet

# The end
"""


def test_my_comments_stay_where_they_are(file: Path) -> None:
    file.write_text(COMMENTS, "utf-8")
    add_facts([(STUDIES, "neu"), (ABOUT_ME, "neu")], file)
    expected = COMMENTS.replace("# below it\n", '# below it\nF2 = "neu"\n')
    expected = expected.replace("# nothing yet\n", '# nothing yet\nF3 = "neu"\n')
    assert file.read_text("utf-8") == expected


@pytest.mark.parametrize(
    "facts",
    [
        "[facts.work]\n[facts.education]\nF1 = 'x'",
        # The same thing, written in other ways.
        "[facts.work.A]\nF1 = 'x'\n[facts.education]\n[facts.work.B]\nF2 = 'x'",
        "[facts]\nown_projects.F1 = 'x'\nabout_me.F2 = 'x'\nown_projects.F3 = 'x'",
        "[facts]\nwork = {A = {F1 = 'x'}}\neducation = {}",
        "[facts]\n[facts.work]\n[facts.work.'Muster Praxissoftware GmbH']\nF1 = 'x'",
        "[facts.about_me]\nF1 = 'x'",
    ],
)
def test_it_knows_every_form_of_a_toml_file(file: Path, facts: str) -> None:
    file.write_text(f"{HEAD}{facts}", "utf-8")
    before = load_facts(file)
    ids = add_facts(FACTS, file)
    after = load_facts(file)
    assert before.texts.items() <= after.texts.items()
    assert before.places.items() <= after.places.items()
    assert [after.places[fact_id] for fact_id in ids] == [place for place, _ in FACTS]


def test_a_file_from_a_windows_editor(file: Path) -> None:
    text = f"{HEAD}[facts.about_me]\nF1 = 'ä'\n"
    file.write_bytes(b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode())
    add_facts([(ABOUT_ME, "ö")], file)
    assert load_facts(file).texts == {"F1": "ä", "F2": "ö"}


@pytest.mark.parametrize(
    ("facts", "problem"),
    [
        ([(STUDIES, "x" * 401)], "facts.F2: String should have at most 400 characters"),
        ([(STUDIES, " ")], "facts.F2: is empty"),
        ([(STUDIES, "x")] * 60, "more than 60 facts"),
    ],
)
def test_a_file_that_wouldnt_load_replaces_nothing(
    file: Path, facts: list[tuple[Place, str]], problem: str
) -> None:
    before = f"{HEAD}[facts.about_me]\nF1 = 'x'\n"
    file.write_text(before, "utf-8")
    with pytest.raises(MeError) as caught:
        add_facts(facts, file)
    assert str(caught.value).startswith(f"{file}: {problem}")
    assert file.read_text("utf-8") == before
    assert list(file.parent.iterdir()) == [file]


def test_a_file_that_would_lose_something_replaces_nothing(
    file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In case that tomlkit has a mistake."""
    before = f"{HEAD}[facts.about_me]\nF1 = 'x'\n"
    file.write_text(before, "utf-8")
    monkeypatch.setattr("tomlkit.dumps", lambda document: before)
    with pytest.raises(MeError, match="can't write into this form of the file"):
        add_facts([(STUDIES, "x")], file)
    assert file.read_text("utf-8") == before


def test_facts_need_the_contact_details_first(file: Path) -> None:
    with pytest.raises(NoContactError):
        add_facts(FACTS, file)
    assert not file.exists()


@pytest.mark.parametrize("mistake", ["F1 = x", "F1 = 'x'\nF1 = 'y'"])
def test_a_damaged_file_is_never_replaced(file: Path, mistake: str) -> None:
    text = f"{HEAD}[facts.about_me]\n{mistake}\n"
    file.write_text(text, "utf-8")
    with pytest.raises(MeError):
        save_contact(CONTACT, file)
    with pytest.raises(MeError):
        add_facts(FACTS, file)
    assert file.read_text("utf-8") == text


def test_only_the_changed_contact_details_are_written(file: Path) -> None:
    before = f"{HEAD}\n[facts.about_me]\nF1 = 'x'  # mine\n"
    file.write_text(before, "utf-8")
    save_contact(CONTACT, file)
    assert file.read_text("utf-8") == before
    save_contact(CONTACT.model_copy(update={"name": 'Mara "M" Muster'}), file)
    old, new = '"Mara Beispiel"', '"Mara \\"M\\" Muster"'
    assert file.read_text("utf-8") == before.replace(old, new)


@pytest.mark.parametrize(
    "contact",
    ["", "[contact]\nname = ''\n", "contact = 'Mara'\n", "contact = {name = 'M'}\n"],
)
def test_new_contact_details_correct_the_old_ones(file: Path, contact: str) -> None:
    file.write_text(f"{contact}[facts.about_me]\nF1 = 'x'\n", "utf-8")
    save_contact(CONTACT, file)
    assert load_contact(file) == CONTACT
    assert load_facts(file).texts == {"F1": "x"}


def test_a_file_that_cant_be_written(file: Path) -> None:
    blocked = file.parent / "folder" / "me.toml"
    blocked.parent.write_text("a file where the folder should be")
    with pytest.raises(NotSavedError, match="cannot write the file") as caught:
        save_contact(CONTACT, blocked)
    assert caught.value.what == "your me.toml"
