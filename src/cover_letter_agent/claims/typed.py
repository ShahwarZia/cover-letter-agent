"""Typed facts: your own sentences that no fact shows. They count for this letter only.

So a send back doesn't lose what you have typed. An ID like T1 stands for the sentence.
"""

from collections.abc import Collection, Mapping
from difflib import SequenceMatcher

from cover_letter_agent.claims.edited import words_of
from cover_letter_agent.claims.sentences import split_sentences

# Below this, a sentence isn't an older one that you have changed, but a new one.
_ALIKE = 0.4


def yours(text: str, before: str, written: Collection[str]) -> list[tuple[str, bool]]:
    """What you have typed in ``text``: each sentence, and whether it is new.

    ``before`` is what the writer had there, and ``written`` are all the writer's
    sentences: one that you have only moved is still the writer's, never yours.
    """
    new, old = split_sentences(text), split_sentences(before)
    pairs = sorted(
        ((_alike(n, o), -i, -j) for i, n in enumerate(new) for j, o in enumerate(old)),
        reverse=True,
    )
    partners: dict[int, int] = {}  # one older sentence for one of yours
    for ratio, i, j in ((ratio, -i, -j) for ratio, i, j in pairs):
        if ratio >= _ALIKE and i not in partners and j not in partners.values():
            partners[i] = j
    known = {sentence.casefold() for sentence in written}
    return [
        (sentence, index not in partners)
        for index, sentence in enumerate(new)
        if sentence.casefold() not in known
    ]


def id_for(sentence: str, typed: Mapping[str, str]) -> str:
    """The same sentence keeps its ID, so an undo brings everything back."""
    for fact_id, text in typed.items():
        if text == sentence:
            return fact_id
    return f"T{len(typed) + 1}"  # none is ever removed, so this one is free


def _alike(one: str, other: str) -> float:
    return SequenceMatcher(None, words_of(one), words_of(other), autojunk=False).ratio()
