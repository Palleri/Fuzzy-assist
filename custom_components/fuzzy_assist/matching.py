"""Find the name the user meant among the names Home Assistant knows.

Pure functions, no Home Assistant imports, so a Home Assistant update cannot
break them. No word lists and nothing per language: the same rules hold for
every language and every name.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Iterable, Sequence
from difflib import SequenceMatcher

_MIN_STEM = 3
"""A shared beginning shorter than this is never the same word."""
_MAX_ENDING = 4
"""At most this many letters may differ at the end ("sovrum|met", "lamp|orna")."""

Target = tuple[str, Sequence[str]]
"""An entity, area or floor: its id and every name and alias it answers to."""


def normalize(text: str) -> str:
    """Compare like Home Assistant does: trimmed, case ignored."""
    return text.strip().casefold()


_TRIPLE = re.compile(r"(\w)\1\1+")


def squash(text: str) -> str:
    """Drop case, spaces and punctuation: "Vardagsrums lampan" -> "vardagsrumslampan".

    "ö" is the same letter however the text encodes it. Three of the same
    letter become two, as a compound is written: "Hall lampan" -> "hallampan".
    """
    text = unicodedata.normalize("NFC", text).casefold()
    return _TRIPLE.sub(r"\1\1", "".join(ch for ch in text if ch.isalnum()))


def same_word(a: str, b: str) -> bool:
    """True when two names are one word with a different ending.

    They start the same and only the last few letters differ, in any
    language: "Sovrummet" ~ "Sovrum", "Fönsterlamporna" ~ "Fönsterlampa",
    "Wohnzimmerlampen" ~ "Wohnzimmerlampe", "desk lamps" ~ "Desk lamp".
    One of the two ends in at most one more letter ("Hallway" is not
    "Hall lamp"), the other end is never longer than the shared beginning
    ("Bed" is not "Bedroom"), and neither holds a digit ("Lamp 1" is not
    "Lamp 2").
    """
    a, b = squash(a), squash(b)
    shared = len(os.path.commonprefix([a, b]))
    rest_a, rest_b = a[shared:], b[shared:]
    shorter, longer = sorted((len(rest_a), len(rest_b)))
    return (
        shared >= _MIN_STEM
        and shorter <= 1
        and longer <= min(_MAX_ENDING, shared)
        and not any(ch.isdigit() for ch in rest_a + rest_b)
    )


def is_exact(query: str, targets: Iterable[Target]) -> bool:
    """True when Home Assistant itself will find the name (or id)."""
    wanted = normalize(query)
    return any(
        target_id == query or any(normalize(name) == wanted for name in names)
        for target_id, names in targets
    )


def closest_target(query: str, targets: Sequence[Target]) -> tuple[str, str] | None:
    """Return (id, name) of the one target the query is a spelling of, or None.

    Only spelling, never a guess at meaning: the same letters without spaces,
    hyphens and case ("Livingroom lamp"), or the same word with another
    ending ("Sovrummet" -> "Sovrum"). The first test that points at exactly
    one target wins; one that points at several gives None. Anything else
    goes back to the AI with the names it can use.
    """
    query_squashed = squash(query)
    if not query_squashed:
        return None

    def same_letters(name: str) -> bool:
        return squash(name) == query_squashed

    def same_stem(name: str) -> bool:
        return same_word(name, query)

    for test in (same_letters, same_stem):
        hits: dict[str, str] = {}
        for target_id, names in targets:
            for name in names:
                if test(name):
                    hits.setdefault(target_id, name)
                    break
        if len(hits) == 1:
            return next(iter(hits.items()))
        if len(hits) > 1:
            return None
    return None


def closest(query: str, targets: Sequence[Target]) -> str | None:
    """Return the one name the query is a spelling of, or None."""
    found = closest_target(query, targets)
    return found[1] if found else None


def split_names(text: str) -> list[str]:
    """The names in "Lamp A, Lamp B": split at commas only (no words, so every language)."""
    return [part.strip() for part in text.split(",") if part.strip()]


def likeness(query: str, names: Iterable[str]) -> float:
    """How close the query is to the nearest of the names, 0 to 1.

    Only orders the names listed back to the AI; never picks one.
    """
    query_squashed = squash(query)
    return max(
        (SequenceMatcher(None, query_squashed, squash(name)).ratio() for name in names),
        default=0.0,
    )
