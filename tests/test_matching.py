"""Name matching, with made-up homes in English and Swedish."""

import pytest

from custom_components.fuzzy_assist.matching import closest, is_exact, stems

LIGHTS_EN = [
    ("light.living_room", ["Living room lamp", "Big lamp"]),
    ("light.desk", ["Desk lamp"]),
    ("light.kitchen_spots", ["Kitchen spots"]),
    ("light.porch", ["Porch light"]),
    ("light.hallway", ["Hallway ceiling"]),
]
AREAS_EN = [
    ("living_room", ["Living room"]),
    ("kitchen", ["Kitchen"]),
    ("bedroom", ["Bedroom", "Master bedroom"]),
    ("garage", ["Garage"]),
]
LIGHTS_SV = [
    ("light.vardagsrum", ["Vardagsrums lampan", "Taklampa"]),
    ("light.hall", ["Hall lampan"]),
    ("light.trappa", ["Lampan i trappan", "Trapplampan"]),
    ("light.fonster", ["Fönsterlampa"]),
]
AREAS_SV = [
    ("sovrum", ["Sovrum"]),
    ("kallare", ["Källare"]),
    ("balkong", ["Balkong"]),
    ("kok", ["Kök"]),
]


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("livingroom lamp", "Living room lamp"),
        ("Living-room lamp", "Living room lamp"),
        ("desk lamps", "Desk lamp"),
        ("kitchen spot", "Kitchen spots"),
        ("porch", None),
        ("Hallway", None),
        ("desk lamp light", None),
        ("ceiling fan", None),
        # a name later in the query is not the device: no "Big lamp" here
        ("small big lamp", None),
    ],
)
def test_english_devices(said, expected):
    assert closest(said, LIGHTS_EN, "en") == expected


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("living-room", "Living room"),
        ("kitchens", "Kitchen"),
        ("master bed room", "Master bedroom"),
        ("Attic", None),
    ],
)
def test_english_areas(said, expected):
    assert closest(said, AREAS_EN, "en-US") == expected


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        # Speech-to-text writes a Swedish compound as one word
        ("Vardagsrumslampan", "Vardagsrums lampan"),
        ("Hallampan", "Hall lampan"),  # hall + lampan is written with two l's
        ("trapplampa", "Trapplampan"),
        ("Fönsterlampan", "Fönsterlampa"),
        ("Golvlampan", None),
        ("Taklampan", "Taklampa"),
    ],
)
def test_swedish_devices(said, expected):
    assert closest(said, LIGHTS_SV, "sv") == expected


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("Sovrummet", "Sovrum"),
        ("Källaren", "Källare"),
        ("Balkongen", "Balkong"),
        ("köket", "Kök"),
        ("Garaget", None),
    ],
)
def test_swedish_areas(said, expected):
    assert closest(said, AREAS_SV, "sv") == expected


def test_only_spelling_is_matched():
    # meaning is the AI's job: these go back to it with the names it can use
    lights = [
        ("light.vardagsrummet", ["Vardagsrummet"]),
        ("light.sovrum", ["Sovrum"]),
        ("light.stjarna", ["Stjärnan"]),
        ("light.kok_stjarna", ["Köksstjärna", "Stjärna i köket"]),
    ]
    assert closest("Taklampan i vardagsrummet", lights, "sv") is None
    assert closest("Sovrumslampan", lights, "sv") is None
    assert closest("Stjärnan i köket", lights, "sv") is None
    assert closest("Köksstjärnan", lights, "sv") == "Köksstjärna"
    assert closest("Stjärna i köket", lights, "sv") == "Stjärna i köket"


def test_unclear_name_is_never_guessed():
    # "lamp" is part of two lamps: leave it to Home Assistant's own error
    assert closest("lamp", LIGHTS_EN, "en") is None


def test_exact_names_are_left_alone():
    assert is_exact("desk lamp", LIGHTS_EN)
    assert is_exact(" Big lamp ", LIGHTS_EN)
    assert is_exact("light.desk", LIGHTS_EN)
    assert not is_exact("desklamp", LIGHTS_EN)


def test_endings_follow_the_language():
    assert stems("Sovrummet", "en") == {"sovrummet"}
    assert "sovrum" in stems("Sovrummet", "sv-SE")
    assert stems("lamps", "sv") == {"lamps"}
    assert "lamp" in stems("lamps", "en")


def test_short_words_keep_their_ending():
    assert stems("et", "sv") == {"et"}
    assert stems("bus", "en") == {"bus"}
