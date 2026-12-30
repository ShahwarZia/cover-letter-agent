"""Which lines are the same. Add both kinds: lines that must be found, and others."""

import pytest

from cover_letter_agent.interview.lines import LineText, lines_key

LINE = "Betreuung von 2 Werkstudenten: Einarbeitung, Code-Reviews und Wissen."


@pytest.mark.parametrize(
    ("cv", "line"),
    [
        (LINE, LINE),
        (LINE[:-1], LINE),
        (LINE, LINE[:-1]),
        (LINE.replace("Einarbeitung", "Einarbei-\ntung"), LINE),
        (LINE.replace("Einarbeitung", "Einarbei\u00adtung"), LINE),
        (LINE.replace("Einarbeitung", "Einarbei\u200btung"), LINE),
        (LINE.replace("Werkstudenten", "Werkstuden ten"), LINE),
        (f"_{LINE}_", LINE),
        (LINE.replace("Einarbeitung", "**Einarbeitung**"), LINE),
        ("• Planung\n▪ Absprachen", "Planung. Absprachen"),
        # The kind of dash and the spaces around a sign.
        ("Umbau 2021 – 2026", "Umbau 2021-2026"),
        ("Umbau 2021-2026", "Umbau 2021 — 2026."),
        ("Umbau 2021\u00ad2026", "Umbau 2021-2026"),
        ("Umbau 2021 -- 2026", "Umbau 2021–2026"),
        ("Umsatz um 3,5 % gesteigert", "Umsatz um 3, 5% gesteigert"),
        ("Dienste in C#, C++", "Dienste in C# / C++."),
        # Two numbers next to each other, but not parts of one.
        ("Umbau seit 2020.\n2 Werkstudenten betreut", "2 Werkstudenten betreut"),
        ("Umbau seit 2020\n- 2 Werkstudenten betreut", "2 Werkstudenten betreut"),
        ("Umbau seit 2020\n- 2 Werkstudenten betreut", "Umbau seit 2020"),
        ("Mit Vue 3, 2 Projekte", "Mit Vue 3"),
        ("Kalender für Praxen\n# Ausbildung", "Kalender für Praxen"),
    ],
)
def test_a_small_difference_makes_no_other_line(cv: str, line: str) -> None:
    assert LineText(cv).has(line)


@pytest.mark.parametrize(
    ("cv", "line"),
    [
        ("12 Werkstudenten betreut", "2 Werkstudenten betreut"),
        (LINE, LINE.replace("2", "12")),
        (LINE, LINE.replace("Code-Reviews und ", "")),
        (LINE.replace("Betreuung", "Betreung"), LINE),
        (LINE, "Leitung von 2 Werkstudenten."),
        ("Kalender mitentwickelt", "entwickelt"),
        # Another sign in a number, or none.
        ("Umsatz um 3,5 % gesteigert", "Umsatz um 35 % gesteigert"),
        ("Umsatz um 3,5 % gesteigert", "Umsatz um 3.5 % gesteigert"),
        ("Team von 2-3 Personen", "Team von 23 Personen"),
        ("Team von 2-3 Personen", "Team von 2, 3 Personen"),
        ("Umbau 2020 3 Kunden", "Umbau 20203 Kunden"),
        # Not sure: these can be one line or two.
        ("Umbau 2020\n• 3 Kunden", "Umbau 2020. 3 Kunden"),
        # Only a part of a number.
        ("1.200 Kunden betreut", "200 Kunden betreut"),
        ("Team von 2 – 3 Personen", "3 Personen"),
        ("Umsatz um 3,5 %", "Umsatz um 3"),
        ("Umsatz um 3 %", "Umsatz um 3"),
        ("Umsatz um 3%", "Umsatz um 3"),
        # The signs that change what a line says.
        ("Dienste in C#", "Dienste in C++"),
        ("Dienste in C++", "Dienste in C"),
        ("Kosten um 20 % gesenkt", "Kosten um 20 € gesenkt"),
        ("Antwort in < 200 ms", "Antwort in > 200 ms"),
        ("Kalender ...", "..."),
    ],
)
def test_what_can_say_something_else_is_another_line(cv: str, line: str) -> None:
    assert not LineText(cv).has(line)


def test_the_same_lines_can_be_divided_in_another_way() -> None:
    key = lines_key(["Umbau seit 2020.", "3 Kunden, Einarbei-tung"])
    assert key == lines_key(["Umbau seit 2020", "3 Kunden", "Einarbeitung."])
    assert key != lines_key(["Umbau seit 2020", "30 Kunden", "Einarbeitung."])
    assert lines_key(["3,5 Jahre"]) != lines_key(["35 Jahre"])
