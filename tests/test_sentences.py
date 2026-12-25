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


def test_each_sentence_counts_alone() -> None:
    text = "Ich lerne gern, z. B. Rust. Das hilft mir!\nSie nutzen Vue. Ich auch."
    assert claims_in(text, COMPANY) == [
        "Ich lerne gern, z. B. Rust.",
        "Das hilft mir!",
        "Ich auch.",
    ]
