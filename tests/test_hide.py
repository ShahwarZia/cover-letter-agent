from datetime import date

import pytest

from cover_letter_agent.cv.hide import hide

TODAY = date(2026, 12, 28)
NAME = "Erika Mustermann"

# Unusual headings, and a typing mistake in her name.
CV = """\
Erika Musterman 🎨
Musterweg 12, 10115 Berlin
erika.mustermann@example.com | 030 23125042
Geburtsdatum: 12.03.1994

Was ich bisher gemacht habe
2021 – heute Softwareentwicklerin, Muster Praxissoftware GmbH, Hamburg
Vue 3, TypeScript, HTML, CSS, Playwright, Rust

Mein Weg dorthin
B.Sc. Medieninformatik, 2018 – 2021

Deutsch: Muttersprache, Englisch: C1
Wer mich kennt: Karl Beispiel, 0151 23125043
"""
# Nobody can know that Karl Beispiel is a name. You hide it yourself.
VISIBLE_CV = """\
█ █ 🎨
█, █
█ | █
█

Was ich bisher gemacht habe
2021 – heute Softwareentwicklerin, Muster Praxissoftware GmbH, Hamburg
Vue 3, TypeScript, HTML, CSS, Playwright, Rust

Mein Weg dorthin
B.Sc. Medieninformatik, 2018 – 2021

Deutsch: Muttersprache, Englisch: C1
Wer mich kennt: Karl Beispiel, █
"""


def _visible(cv: str, name: str = NAME) -> str:
    pieces = hide(cv, name, TODAY)
    return "".join("█" if piece.hidden else piece.text for piece in pieces)


def test_a_cv_keeps_all_but_the_contact_details() -> None:
    assert _visible(CV) == VISIBLE_CV


@pytest.mark.parametrize("cv", [CV, CV.strip(), "Vue 3", "030 23125042", "🎨", ""])
def test_together_the_pieces_are_exactly_the_text(cv: str) -> None:
    pieces = hide(cv, NAME, TODAY)
    assert "".join(piece.text for piece in pieces) == cv
    assert all(piece.text for piece in pieces)


@pytest.mark.parametrize(
    "text",
    [
        "erika@example.com",
        "https://erika.example.com/cv",
        "github.com/erikam",
        "0151 23125042",
        "0151 / 23125042",
        "0151/23125042",
        "030.23125042",
        "030/23 12 50 42",
        "(030) 23125042",
        "+49 (0)30 23125-042",
        "+49 151 / 23125042",
        "0049 151 23125042",
        "06 12 34 56 78",
        "Musterweg 12",
        "Musterstr. 12a",
        "Preetzer Straße 12",
        "Westring 3",
        "10115 Berlin",
        "D-24103 Kiel",
        "61348 Bad Homburg",
        "Geboren am 12.03.1994 in Köln",
        "Geburtsort Köln",
        "12.03.1994",
        "12. März 1994",
        "31.12.2012",
        "Alter: 32",
        "Staatsangehörigkeit: deutsch",
        "Telefon: auf Anfrage",
    ],
)
def test_contact_details_are_hidden(text: str) -> None:
    assert _visible(text) == "█"


@pytest.mark.parametrize(
    "text",
    [
        # Times of a job, no phone numbers and no birthdays
        "01/2019-03/2021",
        "01/2019 - 03/2021",
        "04/19 - 03/21",
        "2019/01-2021/03",
        "2019-01-15 - 2021-03-10",
        "01-2019 - 03-2021",
        "01.2019-03.2021",
        "01.2019 – 03.2021",
        "10/2018 – 03/2021",
        "01.10.2009 – 31.03.2012",
        "01.10.2009 - 31.03.2012",
        "01.10.2009 bis 31.03.2012",
        "seit 01.10.2009",
        "2018 – 2021",
        "Projektstart: 01.01.2013",  # less than 14 years ago
        # Skills
        "Python 3.14, Vue 3",
        "Java 17, Spring 5, String 2",
        "C++11/14/17/20",
        "ISO 27001 Audit",
        "Mobile Entwicklung",
        # What you did
        "Monitoring 24/7",
        "Engineering 2021",
        "Refactoring 3 Module",
        "10000 Nutzer",
        "0800 Tickets",
        "Umsatz 0,5 Mio. in 2020",
        "Arbeitsplatzgestaltung",
        "Telefon- und E-Mail-Support",
        "Kinder- und Jugendarbeit bei Muster e.V.",
        "Muster Praxissoftware GmbH",
        "zwei Werkstudenten",
        "Note 1,3",
    ],
)
def test_all_else_stays(text: str) -> None:
    assert _visible(text) == text


@pytest.mark.parametrize(
    ("name", "text", "visible"),
    [
        (NAME, "ERIKA  MUSTERMANN", "█  █"),
        (NAME, "Mustermann, Erika", "█, █"),
        (NAME, "Erika Musterman", "█ █"),
        ("Jörg Müller", "Joerg Mueller, JÖRG MÜLLER", "█ █, █ █"),
        ("Joerg Mueller", "Jörg Müller", "█ █"),
        ("Jo\u0308rg Mu\u0308ller", "Jörg Müller", "█ █"),  # "ö" as two characters
        ("Wei Li", "Wei Li: zwei Projekte, Linux", "█ █: zwei Projekte, Linux"),
        ("Jörg Löwe", "Ich löse Probleme", "Ich löse Probleme"),
        ("", "Erika Mustermann", "Erika Mustermann"),
    ],
)
def test_your_name_is_hidden_everywhere(name: str, text: str, visible: str) -> None:
    assert _visible(text, name) == visible


def test_the_small_words_of_a_name_stay() -> None:
    cv = "Karl von der Heide\nVon 2021 bis 2026 Leitung von Teams in der Entwicklung"
    visible = "█ von der █\nVon 2021 bis 2026 Leitung von Teams in der Entwicklung"
    assert _visible(cv, "Karl von der Heide") == visible
