from cover_letter_agent.workflow.checks import find_problems


def test_300_words_are_fine() -> None:
    assert find_problems("Wort " * 300) == []


def test_more_than_300_words_are_a_problem() -> None:
    assert find_problems("Wort " * 301) == ["301 words, more than the limit of 300"]
