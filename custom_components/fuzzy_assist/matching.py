"""Find the name the user meant among the names Home Assistant knows.

Pure functions, no Home Assistant imports, so a Home Assistant update cannot
break them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

# Word endings to try without, per language, longest first. To add a language,
# add its endings here and a test in tests/test_matching.py.
ENDINGS = {
    # plurals: "lamps" -> "lamp", "switches" -> "switch"
    "en": ("es", "s"),
    # definite and plural forms: "sovrummet" -> "sovrum", "lampan" -> "lampa",
    # "lamporna" -> "lamp"
    "sv": ("arna", "erna", "orna", "na", "en", "et", "n", "t"),
}
_MIN_STEM = 3
_MIN_PARTIAL = 4

Target = tuple[str, Sequence[str]]
"""An entity, area or floor: its id and every name and alias it answers to."""


def normalize(text: str) -> str:
    """Compare like Home Assistant does: trimmed, case ignored."""
    return text.strip().casefold()


_TRIPLE = re.compile(r"(\w)\1\1+")


def squash(text: str) -> str:
    """Drop case, spaces and punctuation: "Vardagsrums lampan" -> "vardagsrumslampan".

    Three of the same letter become two, as Swedish and German write a
    compound: "Hall lampan" -> "hallampan".
    """
    return _TRIPLE.sub(r"\1\1", "".join(ch for ch in text.casefold() if ch.isalnum()))


def stems(text: str, language: str | None) -> set[str]:
    """The squashed word and its forms without an ending of the language."""
    word = squash(text)
    found = {word}
    for suffix in ENDINGS.get((language or "").split("-")[0].lower(), ()):
        if word.endswith(suffix) and len(word) - len(suffix) >= _MIN_STEM:
            stem = word[: -len(suffix)]
            found.add(stem)
            # a doubled last letter: "sovrumm" (from "sovrummet") -> "sovrum"
            if len(stem) > _MIN_STEM and stem[-1] == stem[-2] and not stem[-1].isdigit():
                found.add(stem[:-1])
    return found


def is_exact(query: str, targets: Iterable[Target]) -> bool:
    """True when Home Assistant itself will find the name (or id)."""
    wanted = normalize(query)
    return any(
        target_id == query or any(normalize(name) == wanted for name in names)
        for target_id, names in targets
    )


def closest(query: str, targets: Sequence[Target], language: str | None) -> str | None:
    """Return the one name the query most likely means, or None.

    Tries, in order: the same letters without spaces and punctuation, the same
    word without its ending, then the query inside a name or a name at the
    start of the query. The first
    test that points at exactly one target wins; one that points at several
    gives None, so an unclear name is never guessed.
    """
    query_squashed = squash(query)
    if not query_squashed:
        return None
    query_stems = stems(query, language)

    def same_letters(name: str) -> bool:
        return squash(name) == query_squashed

    def same_word(name: str) -> bool:
        return bool(stems(name, language) & query_stems)

    def partial(name: str) -> bool:
        # The query is part of a name ("porch" -> "Porch light"), or a name
        # starts the query ("sovrumslampan" -> "Sovrum", "bedroom lamp" ->
        # "Bedroom"). A name found later in the query is not enough:
        # "taklampan i vardagsrummet" names a lamp that doesn't exist, not
        # the lamp called "Vardagsrummet".
        name_squashed = squash(name)
        shorter = min(len(name_squashed), len(query_squashed))
        return shorter >= _MIN_PARTIAL and (
            query_squashed in name_squashed or query_squashed.startswith(name_squashed)
        )

    for test in (same_letters, same_word, partial):
        hits: dict[str, str] = {}
        for target_id, names in targets:
            for name in names:
                if test(name):
                    hits.setdefault(target_id, name)
                    break
        if len(hits) == 1:
            return next(iter(hits.values()))
        if len(hits) > 1:
            return None
    return None
