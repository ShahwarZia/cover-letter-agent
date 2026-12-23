from cover_letter_agent.workflow.checks import find_problems


def test_400_words_are_fine() -> None:
    assert find_problems("Wort " * 400) == []


def test_more_than_400_words_are_a_problem() -> None:
    assert find_problems("Wort " * 401) == ["401 words, more than the limit of 400"]
