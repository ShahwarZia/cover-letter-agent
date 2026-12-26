import pytest

from cover_letter_agent.heading import (
    heading_text,
    new_recipient,
    new_subject,
    split_heading,
)
from cover_letter_agent.inputs.job import Job

JOB = Job(
    ref="10000-1234567890-S",
    title="Full-Stack Entwickler (m/w/d)",
    employer="Muster AG",
    street="Beispielallee 5",
    city="10117 Berlin",
    text="Wir suchen Verstärkung.",
)
HEADING = """\
An: Muster AG
    Beispielallee 5
    10117 Berlin
Betreff: Bewerbung als Full-Stack Entwickler
    Ihre Anzeige bei der Arbeitsagentur, Referenznummer 10000-1234567890-S"""


def _title(title: str) -> str:
    """The title of the job in the subject."""
    [first, _] = new_subject(JOB.model_copy(update={"title": title}))
    return first.removeprefix("Bewerbung als ")


def test_a_new_heading_comes_from_the_job_ad() -> None:
    assert heading_text(new_recipient(JOB), new_subject(JOB)) == HEADING


def test_a_part_that_the_ad_lacks_gives_no_empty_line() -> None:
    job = JOB.model_copy(update={"employer": " Muster  AG ", "street": "", "city": " "})
    assert new_recipient(job) == ["Muster AG"]


@pytest.mark.parametrize(
    "mark",
    [
        "(m/w/d)",
        "(w/m/d)",
        "(m/w/x)",
        "(M/W/D)",
        "(m/w)",
        "(m/w/d/x)",
        "(f/m/div.)",
        "(w|m|d)",
        "(m, w, d)",
        "[m/w/d]",
        "(gn)",
        "(GN*)",
        "(all genders)",
        "( all gender)",
        "(all genders welcome)",
        "(alle Geschlechter)",
        "m/w/d",
        "M/W/X",
    ],
)
def test_the_subject_leaves_out_the_marks_for_everybody(mark: str) -> None:
    assert _title(f"{mark} Entwickler {mark}, Berlin ") == "Entwickler, Berlin"


@pytest.mark.parametrize(
    "title",
    [
        "Frontend Entwickler in Direktvermittlung",
        "(Senior) Entwickler:in C/C++ (all levels)",
        "Entwickler (Vue, React) | UX/UI | 100% remote!",
    ],
)
def test_the_rest_of_the_title_stays(title: str) -> None:
    assert _title(title) == title


def test_edit_reads_the_heading_that_show_prints() -> None:
    text = "Sehr geehrte Damen und Herren,\n\nAn: und Betreff: stehen im Text."
    assert split_heading(f"{HEADING}\n\n{text}") == (
        {"An:": tuple(new_recipient(JOB)), "Betreff:": tuple(new_subject(JOB))},
        text,
    )


@pytest.mark.parametrize(
    ("letter", "heading", "text"),
    [
        pytest.param("Hallo,\nAn: Sie", {}, "Hallo,\nAn: Sie", id="no-heading"),
        pytest.param("Betreff: Neu", {"Betreff:": ("Neu",)}, "", id="no-text"),
        pytest.param("An:\n \t\n\nText", {"An:": ()}, "Text", id="empty-recipient"),
        pytest.param(
            "Betreff:Neu\n\tZeile 2\nAn: X\nY\n\nText",
            {"Betreff:": ("Neu", "Zeile 2"), "An:": ("X", "Y")},
            "Text",
            id="other-order-and-spaces",
        ),
    ],
)
def test_a_heading_that_i_have_changed(
    letter: str, heading: dict[str, tuple[str, ...]], text: str
) -> None:
    assert split_heading(letter) == (heading, text)


def test_an_empty_recipient_keeps_its_label() -> None:
    assert heading_text([], ["Bewerbung"]) == "An:\nBetreff: Bewerbung"
