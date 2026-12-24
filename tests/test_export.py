from cover_letter_agent.export import with_contact
from cover_letter_agent.inputs.me import Contact

CONTACT = Contact(
    name="Mara Beispiel",
    street="Musterweg 1",
    city="10115 Berlin",
    email="mara.beispiel@example.org",
    phone="030 23125001",
)


def test_the_text_stands_between_the_contact_details_and_the_name() -> None:
    text = "Sehr geehrte Damen und Herren,\n\nSchöne Grüße\n\nMit freundlichen Grüßen"
    assert with_contact(CONTACT, text) == (
        "Mara Beispiel\n"
        "Musterweg 1\n"
        "10115 Berlin\n"
        "mara.beispiel@example.org\n"
        "030 23125001\n"
        "\n"
        f"{text}\n"
        "\n"
        "Mara Beispiel"
    )
