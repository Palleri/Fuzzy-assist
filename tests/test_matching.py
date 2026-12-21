"""Name matching, with made-up homes in English and Swedish."""

import pytest

import unicodedata

from custom_components.fuzzy_assist.matching import closest, is_exact, likeness, same_word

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
    assert closest(said, LIGHTS_EN) == expected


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
    assert closest(said, AREAS_EN) == expected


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
    assert closest(said, LIGHTS_SV) == expected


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
    assert closest(said, AREAS_SV) == expected


def test_only_spelling_is_matched():
    # meaning is the AI's job: these go back to it with the names it can use
    lights = [
        ("light.vardagsrummet", ["Vardagsrummet"]),
        ("light.sovrum", ["Sovrum"]),
        ("light.stjarna", ["Stjärnan"]),
        ("light.kok_stjarna", ["Köksstjärna", "Stjärna i köket"]),
    ]
    assert closest("Taklampan i vardagsrummet", lights) is None
    assert closest("Sovrumslampan", lights) is None
    assert closest("Stjärnan i köket", lights) is None
    assert closest("Köksstjärnan", lights) == "Köksstjärna"
    assert closest("Stjärna i köket", lights) == "Stjärna i köket"


def test_unclear_name_is_never_guessed():
    # "lamp" is part of two lamps: leave it to Home Assistant's own error
    assert closest("lamp", LIGHTS_EN) is None


def test_exact_names_are_left_alone():
    assert is_exact("desk lamp", LIGHTS_EN)
    assert is_exact(" Big lamp ", LIGHTS_EN)
    assert is_exact("light.desk", LIGHTS_EN)
    assert not is_exact("desklamp", LIGHTS_EN)


@pytest.mark.parametrize(
    ("said", "name"),
    [
        # no list of endings: the same rule in every language
        ("Sovrummet", "Sovrum"),
        ("Fönsterlamporna", "Fönsterlampa"),
        ("Wohnzimmerlampen", "Wohnzimmerlampe"),
        ("Küche", "Küchen"),
        ("woonkamerlamp", "Woonkamer lampen"),
        ("salons", "salon"),
        ("Garaget", "Garage"),
    ],
)
def test_same_word_in_any_language(said, name):
    assert same_word(said, name)


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("Bed", "Bedroom"),  # the rest is longer than the shared beginning
        ("Hallway", "Hall lamp"),  # both go on differently
        ("Lamp 1", "Lamp 2"),  # a digit is never an ending
        ("Sovrumslampan", "Sovrum"),  # a longer name, not an ending
        ("Kök", "Köksstjärna"),
        ("Stjärnan i köket", "Stjärnan"),
        ("Kok", "Kök"),  # another letter, not another ending
    ],
)
def test_not_the_same_word(said, name):
    assert not same_word(said, name)


def test_letters_match_however_they_are_encoded():
    decomposed = unicodedata.normalize("NFD", "Kök")
    assert decomposed != "Kök"
    assert closest(decomposed, AREAS_SV) == "Kök"


def test_likeness_orders_closest_first():
    assert likeness("Taklampan", ["Taklampa"]) > likeness("Taklampan", ["Julgran"])
    assert likeness("x", []) == 0.0


def test_split_names_at_commas_only():
    from custom_components.fuzzy_assist.matching import split_names

    assert split_names("Julgranen, Vardagsrumsstjärnan") == ["Julgranen", "Vardagsrumsstjärnan"]
    assert split_names("Lamp A,Lamp B, ") == ["Lamp A", "Lamp B"]
    assert split_names("Julgranen och stjärnan") == ["Julgranen och stjärnan"]
