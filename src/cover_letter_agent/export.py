"""The text of the exported file."""

from cover_letter_agent.inputs.me import Contact


def with_contact(contact: Contact, text: str) -> str:
    """The contact details, then ``text`` as it was approved, then the name."""
    return f"""\
{contact.name}
{contact.street}
{contact.city}
{contact.email}
{contact.phone}

{text}

{contact.name}"""
