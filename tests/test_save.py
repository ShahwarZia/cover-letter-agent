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
from cover_letter_agent.inputs.save import (
    UnknownFactError,
    add_facts,
    add_new_facts,
    change_fact,
    delete_fact,
    save_contact,
)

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


MY_FACTS = f"""\
{HEAD}
[facts.work."Muster Praxissoftware GmbH"]
# above F1
F1 = "Drei Jahre Vue."  # behind F1
F2 = '''
In zwei
Zeilen.'''

# Now about me
[facts.about_me]
F3 = "Ich bin neugierig."
"""


def test_a_changed_fact_keeps_its_id_and_my_comments(file: Path) -> None:
    file.write_text(MY_FACTS, "utf-8")
    change_fact("F1", PRAXIS, ' Vier Jahre "Vue". ', file)
    expected = MY_FACTS.replace("Drei Jahre Vue.", 'Vier Jahre \\"Vue\\".')
    assert file.read_text("utf-8") == expected
    # Nothing is new here, so it stays as I have typed it.
    change_fact("F2", PRAXIS, "In zwei\nZeilen.", file)
    assert file.read_text("utf-8") == expected


def test_a_fact_moves_to_its_new_place_with_its_comment(file: Path) -> None:
    file.write_text(MY_FACTS, "utf-8")
    change_fact("F1", ABOUT_ME, "Vier Jahre Vue.", file)
    assert _changes(MY_FACTS, file) == [
        '- F1 = "Drei Jahre Vue."  # behind F1',
        '+ F1 = "Vier Jahre Vue." # behind F1',
    ]
    change_fact("F3", NEW, "Ich bin neugierig.", file)
    texts, places = load_facts(file)
    assert list(texts) == ["F2", "F3", "F1"]
    assert (places["F1"], places["F3"]) == (ABOUT_ME, NEW)


def test_a_deleted_fact_leaves_my_comments(file: Path) -> None:
    file.write_text(MY_FACTS, "utf-8")
    delete_fact("F2", file)
    delete_fact("F1", file)  # the table is empty now
    gone = ['- F1 = "Drei Jahre Vue."  # behind F1', "- F2 = '''"]
    assert _changes(MY_FACTS, file) == [*gone, "- In zwei", "- Zeilen.'''"]
    assert load_facts(file).texts == {"F3": "Ich bin neugierig."}


def test_a_deleted_id_never_comes_back(file: Path) -> None:
    """A saved letter that names F3 would show another fact."""
    file.write_text(MY_FACTS, "utf-8")
    delete_fact("F3", file)
    assert _changes(MY_FACTS, file) == [
        '- F3 = "Ich bin neugierig."',
        "+ # F3 was deleted",
    ]
    delete_fact("F2", file)  # F3 is still the highest one, so this needs no line
    delete_fact("F1", file)
    assert load_facts(file) == ({}, {})
    assert file.read_text("utf-8").count("was deleted") == 1
    assert add_facts([(ABOUT_ME, "neu")], file) == ["F4"]
    delete_fact("F4", file)
    assert add_facts([(STUDIES, "neu")], file) == ["F5"]


@pytest.mark.parametrize(
    "facts",
    [
        "[facts.education]\nF2 = 'x'\n[facts.about_me]\nF1 = 'x'",
        "[facts]\nabout_me = {F1 = 'x', F2 = 'x'}",
    ],
)
def test_the_last_line_of_the_file_has_no_end(file: Path, facts: str) -> None:
    """The line about F2 must not land behind the last fact: nothing finds it there."""
    file.write_text(f"{HEAD}{facts}", "utf-8")
    delete_fact("F2", file)
    assert file.read_text("utf-8").endswith("\n# F2 was deleted\n")
    assert add_facts([(ABOUT_ME, "neu")], file) == ["F3"]


def test_an_employer_with_a_space_behind_it(file: Path) -> None:
    """The place has no space, but the table in the file is still this one."""
    text = f"{HEAD}[facts.work.'A ']\nF1 = 'x'\nF2 = 'x'\nF3 = 'x'\n"
    file.write_text(text, "utf-8")
    delete_fact("F1", file)
    change_fact("F2", Place(kind="work", employer="A"), "y", file)
    change_fact("F3", OWN, "z", file)
    assert load_facts(file) == (
        {"F2": "y", "F3": "z"},
        {"F2": Place(kind="work", employer="A"), "F3": OWN},
    )
    assert "[facts.work.'A ']\nF2 = 'y'\n" in file.read_text("utf-8")


@pytest.mark.parametrize("old", ["", f"{HEAD}[facts.about_me]\nF1 = 'x'\n"])
def test_an_unknown_fact(file: Path, old: str) -> None:
    if old:
        file.write_text(old, "utf-8")
    with pytest.raises(UnknownFactError):
        change_fact("F2", ABOUT_ME, "y", file)
    with pytest.raises(UnknownFactError):
        delete_fact("F2", file)
    assert not old or file.read_text("utf-8") == old


@pytest.mark.parametrize(
    "facts",
    [
        "[facts]\nabout_me = {F1 = 'x', F2 = 'x', F3 = 'x'}",
        "facts = {work = {A = {F1 = 'x', F2 = 'x'}}, education = {F3 = 'x'}}",
        "[facts]\nown_projects.F1 = 'x'\nabout_me.F2 = 'x'\nown_projects.F3 = 'x'",
        "[facts.work.A]\nF1 = 'x'\n[facts.education]\nF2 = 'x'\n[facts.work.B]\nF3='x'",
        # An employer with the name of a fact.
        "[facts.work.F3]\nF1 = 'x'\n[facts.about_me]\nF2 = 'x'\nF3 = 'x'",
    ],
)
@pytest.mark.parametrize("place", [place for place, _ in FACTS])
def test_change_and_delete_in_every_form_of_a_toml_file(
    file: Path, facts: str, place: Place
) -> None:
    # "facts = {...}" can't stand below [contact].
    text = f"{facts}\n{HEAD}" if facts.startswith("facts") else f"{HEAD}{facts}"
    file.write_text(text, "utf-8")
    before = load_facts(file)
    change_fact("F1", before.places["F1"], "same place", file)
    change_fact("F2", place, "moved", file)
    delete_fact("F3", file)
    assert load_facts(file) == (
        {"F1": "same place", "F2": "moved"},
        {"F1": before.places["F1"], "F2": place},
    )
    assert add_facts([(place, "neu")], file) == ["F4"]


def test_a_change_that_wouldnt_load_replaces_nothing(file: Path) -> None:
    file.write_text(MY_FACTS, "utf-8")
    with pytest.raises(MeError, match=r"facts\.F1: is empty"):
        change_fact("F1", PRAXIS, " ", file)
    assert file.read_text("utf-8") == MY_FACTS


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
