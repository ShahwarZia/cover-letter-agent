import traceback
from pathlib import Path

import pytest

from cover_letter_agent.inputs.me import Contact, Me, MeError, load_me

ME = """\
[contact]
name = "Mara Beispiel"
street = "Musterweg 1"
city = "10115 Berlin"
email = "mara.beispiel@example.org"
phone = "030 23125001"

[facts]
F1 = "Ich habe drei Jahre mit Vue 3 gearbeitet."
F2 = "Ich habe für Werkstätten entwickelt."
"""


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
        contact=Contact(
            name="Mara Beispiel",
            street="Musterweg 1",
            city="10115 Berlin",
            email="mara.beispiel@example.org",
            phone="030 23125001",
        ),
        facts={
            "F1": "Ich habe drei Jahre mit Vue 3 gearbeitet.",
            "F2": "Ich habe für Werkstätten entwickelt.",
        },
    )


def test_the_limits_themselves_are_fine(file: Path) -> None:
    contact, _ = ME.split("[facts]")
    contact = contact.replace("Mara Beispiel", "x" * 100)
    file.write_text(f"{contact}[facts]\n{_facts(30, 400)}", encoding="utf-8")

    me = load_me(file)
    assert len(me.contact.name) == 100
    assert len(me.facts) == 30


WRONG_ID = "[key]: String should match pattern '^F[1-9][0-9]?$'"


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
        pytest.param(_me("F2", "F100"), f"facts.F100.{WRONG_ID}", id="id-above-f99"),
        pytest.param(
            _me("Ich habe für Werkstätten entwickelt.", "x" * 401),
            "facts.F2: String should have at most 400 characters",
            id="long-fact",
        ),
        pytest.param(
            ME.split("F1")[0].encode(),
            "facts: Dictionary should have at least 1 item after validation, not 0",
            id="no-facts",
        ),
        pytest.param(
            (ME.split("F1")[0] + _facts(31, 1)).encode(),
            "facts: Dictionary should have at most 30 items after validation, not more",
            id="31-facts",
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
    # Not even a traceback shows a value.
    assert "Mara" not in "".join(traceback.format_exception(caught.value))
