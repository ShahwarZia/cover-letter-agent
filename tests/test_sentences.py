import pytest

from cover_letter_agent.claims.sentences import claims_in

COMPANY = "Beispiel Software"


@pytest.mark.parametrize(
    "sentence",
    [
        "Ich habe mit Vue gearbeitet.",
        "Sie läuft mit Vue.",  # the app from the sentence before
        "Bei Ihnen kann ich mit Vue arbeiten.",
        "Bei Beispiel Software war ich schon als Studentin, und ich kenne Vue.",
        "Meine Erfahrung mit Vue würde ich gern bei Ihnen nutzen.",
        "Ich möchte zu Ihnen und kann Vue.",
        "Ich arbeite gern mit Vue und möchte das bei Ihnen weiter tun.",
        "Nach vier Jahren mit Vue möchte ich etwas Neues lernen.",
    ],
)
def test_a_claim_about_me(sentence: str) -> None:
    assert claims_in(sentence, COMPANY) == [sentence]


@pytest.mark.parametrize(
    "sentence",
    [
        "Sie suchen jemanden für NestJS.",
        "Sie entwickeln mit NestJS.",
        "Dass Sie mit NestJS arbeiten, hat mich neugierig gemacht.",
        "In Ihrem Team gibt es NestJS.",
        "Die Beispiel Software GmbH arbeitet mit NestJS.",
        "Damit möchte ich gern arbeiten.",
        "Ich würde gern NestJS lernen.",
        "NestJS ist ein Werkzeug, das ich gern bei Ihnen lernen möchte.",
    ],
)
def test_no_claim_about_me(sentence: str) -> None:
    assert claims_in(sentence, COMPANY) == []


@pytest.mark.parametrize(
    "sentence",
    [
        "Ich kann ab dem 1. April 2027 anfangen.",
        "Ich war dort bis zum 30. Sept. 2024.",
    ],
)
def test_the_day_of_a_date_ends_no_sentence(sentence: str) -> None:
    assert claims_in(sentence, COMPANY) == [sentence]


def test_a_number_at_the_end_ends_a_sentence() -> None:
    text = "Ich nutze Vue 3. Außerdem war ich dort seit 2021. Mai war gut für mich."
    assert len(claims_in(text, COMPANY)) == 3


def test_each_sentence_counts_alone() -> None:
    text = "Ich lerne gern, z. B. Rust. Das hilft mir!\nSie nutzen Vue. Ich auch."
    assert claims_in(text, COMPANY) == [
        "Ich lerne gern, z. B. Rust.",
        "Das hilft mir!",
        "Ich auch.",
    ]
