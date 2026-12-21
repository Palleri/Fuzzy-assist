"""The API inside a real Home Assistant, with a made-up home."""

import pytest

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er, intent, llm
from homeassistant.setup import async_setup_component

from custom_components.fuzzy_assist.const import API_ID, DOMAIN, MAX_NAMES, RESULT_KEY

LAMPS = {
    # entity_id: (name, aliases, area)
    "light.living_room": ("Living room lamp", ["Big lamp"], "Living room"),
    "light.hall": ("Hall lamp", [], "Hallway"),
    "light.stairs": ("Stairs light", ["Stairs"], "Hallway"),
    "light.bedroom": ("Bedside lamp", [], "Bedroom"),
    "light.sovrum": ("Sänglampa", [], "Sovrum"),
}


@pytest.fixture
async def home(hass: HomeAssistant, light_calls):
    """The lamps and rooms, exposed to Assist, and the integration added."""
    for domain in ("homeassistant", "intent", "llm"):
        assert await async_setup_component(hass, domain, {})
    areas = ar.async_get(hass)
    entities = er.async_get(hass)
    for entity_id, (name, aliases, area_name) in LAMPS.items():
        area = areas.async_get_area_by_name(area_name) or areas.async_create(area_name)
        entry = entities.async_get_or_create(
            "light", "test", entity_id, suggested_object_id=entity_id.split(".")[1]
        )
        entities.async_update_entity(
            entry.entity_id, name=name, aliases=[er.COMPUTED_NAME, *aliases], area_id=area.id
        )
        hass.states.async_set(entry.entity_id, "off", {"friendly_name": name})
        async_expose_entity(hass, "conversation", entry.entity_id, True)

    # Added from the UI: Settings → Add integration → Submit
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    return light_calls


def context(language: str = "en") -> llm.LLMContext:
    return llm.LLMContext(
        platform="test",
        context=Context(),
        language=language,
        assistant="conversation",
        device_id=None,
    )


def turned_on(calls) -> list[str]:
    return sorted(entity_id for call in calls for entity_id in call.data["entity_id"])


async def turn_on(hass: HomeAssistant, api_id: str, language: str = "en", **args):
    api = await llm.async_get_api(hass, api_id, context(language))
    return await api.async_call_tool(llm.ToolInput("intent__HassTurnOn", args))


async def test_same_tools_and_prompt_as_assist(hass: HomeAssistant, home):
    assist = await llm.async_get_api(hass, llm.LLM_API_ASSIST, context())
    ours = await llm.async_get_api(hass, API_ID, context())
    assert [t.name for t in ours.tools] == [t.name for t in assist.tools]
    assert ours.api_prompt == assist.api_prompt
    assert [t.parameters.schema for t in ours.tools] == [t.parameters.schema for t in assist.tools]


async def test_name_without_space(hass: HomeAssistant, home):
    with pytest.raises(intent.MatchFailedError):
        await turn_on(hass, llm.LLM_API_ASSIST, name="Livingroom lamp", domain=["light"])
    assert home == []

    result = await turn_on(hass, API_ID, name="Livingroom lamp", domain=["light"])
    assert turned_on(home) == ["light.living_room"]
    assert result.data[RESULT_KEY] == {
        "name": {"from": "Livingroom lamp", "to": "Living room lamp", "as": "name"}
    }


async def test_swedish_room_with_ending(hass: HomeAssistant, home):
    # "tänd i sovrummet": the area is "Sovrum"
    with pytest.raises(intent.MatchFailedError):
        await turn_on(hass, llm.LLM_API_ASSIST, "sv", area="Sovrummet", domain=["light"])

    await turn_on(hass, API_ID, "sv", area="Sovrummet", domain=["light"])
    assert turned_on(home) == ["light.sovrum"]


async def test_plural_area(hass: HomeAssistant, home):
    await turn_on(hass, API_ID, area="Bedrooms", domain=["light"])
    assert turned_on(home) == ["light.bedroom"]


async def test_room_sent_as_device_name(hass: HomeAssistant, home):
    await turn_on(hass, API_ID, name="Hallway", domain=["light"])
    assert turned_on(home) == ["light.hall", "light.stairs"]


async def test_missing_lamp_gives_the_names_in_that_room(hass: HomeAssistant, home):
    # "turn on the ceiling lamp in the hallway": there is no ceiling lamp
    result = await turn_on(hass, API_ID, name="Ceiling lamp", area="Hallway", domain=["light"])
    assert home == []
    assert result.error is True
    assert result.data["success"] is False
    assert result.data["nothing_was_done"] is True
    assert result.data["names_you_can_use"] == ["Hall lamp (Hallway)", "Stairs light / Stairs (Hallway)"]


async def test_name_inside_a_longer_one_is_not_guessed(hass: HomeAssistant, home):
    # "Hall" is part of "Hall lamp", but it could mean anything: the AI chooses
    result = await turn_on(hass, API_ID, name="Bedside lamp in the bedroom", domain=["light"])
    assert home == []
    # every lamp, the closest name first, each with its room
    assert result.data["names_you_can_use"][0] == "Bedside lamp (Bedroom)"
    assert len(result.data["names_you_can_use"]) == len(LAMPS)


async def test_room_word_then_device_word(hass: HomeAssistant, home):
    await turn_on(hass, API_ID, name="Bedside lamps", domain=["light"])
    assert turned_on(home) == ["light.bedroom"]


async def test_exact_name_untouched(hass: HomeAssistant, home):
    result = await turn_on(hass, API_ID, name="Stairs", domain=["light"])
    assert turned_on(home) == ["light.stairs"]
    assert RESULT_KEY not in result.data


async def test_unknown_area_gives_the_areas(hass: HomeAssistant, home):
    result = await turn_on(hass, API_ID, area="Garage", domain=["light"])
    assert home == []
    assert sorted(result.data["areas_you_can_use"]) == ["Bedroom", "Hallway", "Living room", "Sovrum"]


async def test_unclear_name_gives_the_names(hass: HomeAssistant, home):
    result = await turn_on(hass, API_ID, name="lamp", domain=["light"])
    assert home == []
    assert len(result.data["names_you_can_use"]) == len(LAMPS)


async def test_plain_assist_still_raises(hass: HomeAssistant, home):
    with pytest.raises(intent.MatchFailedError):
        await turn_on(hass, llm.LLM_API_ASSIST, name="lamp", domain=["light"])


async def test_broken_name_check_runs_tool_unchanged(hass: HomeAssistant, home, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("changed in a Home Assistant update")

    monkeypatch.setattr("custom_components.fuzzy_assist.fix_names", boom)
    result = await turn_on(hass, API_ID, name="Stairs", domain=["light"])
    assert turned_on(home) == ["light.stairs"]
    assert RESULT_KEY not in result.data


def add_switch(hass: HomeAssistant, name: str, area_name: str) -> str:
    """An exposed switch, recording switch.turn_on calls."""
    areas = ar.async_get(hass)
    area = areas.async_get_area_by_name(area_name) or areas.async_create(area_name)
    entities = er.async_get(hass)
    entry = entities.async_get_or_create("switch", "test", name, suggested_object_id="candle")
    entities.async_update_entity(
        entry.entity_id, name=name, aliases=[er.COMPUTED_NAME], area_id=area.id
    )
    hass.states.async_set(entry.entity_id, "off", {"friendly_name": name})
    async_expose_entity(hass, "conversation", entry.entity_id, True)
    return entry.entity_id


async def test_domain_sent_as_device_class(hass: HomeAssistant, home):
    # 2026-12-20 15:02, "Tänd sovrummet": the AI sent device_class ["light"]
    with pytest.raises(intent.InvalidSlotInfo):
        await turn_on(hass, llm.LLM_API_ASSIST, "sv", area="Sovrum", device_class=["light"])
    assert home == []

    result = await turn_on(hass, API_ID, "sv", area="Sovrum", device_class=["light"])
    assert turned_on(home) == ["light.sovrum"]
    assert result.data[RESULT_KEY] == {
        "device_class": {"from": ["light"], "to": ["light"], "as": "domain"}
    }


async def test_domain_sent_as_device_class_with_a_room_ending(hass: HomeAssistant, home):
    await turn_on(hass, API_ID, "sv", area="Sovrummet", device_class="light")
    assert turned_on(home) == ["light.sovrum"]


async def test_real_device_class_is_kept(hass: HomeAssistant, home):
    # "outlet" is a device class the tool takes: left as it is
    result = await turn_on(hass, API_ID, area="Hallway", device_class=["outlet"])
    assert home == []
    assert result.error is True
    assert RESULT_KEY not in result.data


async def test_wrong_value_gives_the_values_to_use(hass: HomeAssistant, home):
    # neither a device class nor a domain here: nothing is moved, the AI is told why
    result = await turn_on(hass, API_ID, area="Hallway", device_class=["lamp"])
    assert home == []
    assert result.error is True
    assert result.data["nothing_was_done"] is True
    assert "device_class" in result.data["arguments_to_fix"]
    assert "outlet" in result.data["arguments_to_fix"]["device_class"]


async def test_name_of_another_domain(hass: HomeAssistant, home):
    # the AI sent domain light for a switch: the name is right, the domain is not
    switch = add_switch(hass, "Candle", "Living room")
    switch_calls = []

    async def record(call):
        switch_calls.append(call)

    hass.services.async_register("switch", "turn_on", record)
    with pytest.raises(intent.MatchFailedError):
        await turn_on(hass, llm.LLM_API_ASSIST, name="Candle", domain=["light"])

    result = await turn_on(hass, API_ID, name="Candles", domain=["light"])
    assert [e for c in switch_calls for e in c.data["entity_id"]] == [switch]
    assert result.data[RESULT_KEY]["domain"] == {"from": ["light"], "to": ["switch"], "as": "domain"}


async def test_list_has_every_kind_in_the_room(hass: HomeAssistant, home):
    # nothing of the kind the AI named is in the room: list what is there
    add_switch(hass, "Candle", "Garage")
    result = await turn_on(hass, API_ID, name="Lamp", area="Garage", domain=["light"])
    assert home == []
    assert result.data["names_you_can_use"] == ["Candle (Garage)"]


async def test_list_is_short(hass: HomeAssistant, home):
    entities = er.async_get(hass)
    for n in range(30):
        entry = entities.async_get_or_create("light", "test", f"extra{n}")
        entities.async_update_entity(entry.entity_id, name=f"Extra {n}", aliases=[er.COMPUTED_NAME])
        hass.states.async_set(entry.entity_id, "off", {"friendly_name": f"Extra {n}"})
        async_expose_entity(hass, "conversation", entry.entity_id, True)
    result = await turn_on(hass, API_ID, name="Bedside light", domain=["light"])
    names = result.data["names_you_can_use"]
    assert len(names) == MAX_NAMES
    assert names[0] == "Bedside lamp (Bedroom)"


async def test_area_list_has_only_rooms_with_exposed_devices(hass: HomeAssistant, home):
    ar.async_get(hass).async_create("Attic")  # a room with nothing in it
    result = await turn_on(hass, API_ID, area="Garage", domain=["light"])
    assert "Attic" not in result.data["areas_you_can_use"]
    assert sorted(result.data["areas_you_can_use"]) == ["Bedroom", "Hallway", "Living room", "Sovrum"]


async def turn_off(hass: HomeAssistant, api_id: str, language: str = "en", **args):
    api = await llm.async_get_api(hass, api_id, context(language))
    return await api.async_call_tool(llm.ToolInput("intent__HassTurnOff", args))


async def test_room_sent_as_floor(hass: HomeAssistant, home):
    # 2026-12-21 10:33, "släck i köket och hallen": the room came as the floor too
    with pytest.raises(intent.MatchFailedError):
        await turn_on(hass, llm.LLM_API_ASSIST, name="Hall lamp", area="Hallway", floor="Hallway", domain=["light"])
    assert home == []

    result = await turn_on(
        hass, API_ID, name="Hall lamp", area="Hallway", floor="Hallway", device_class=["light"], domain=["light"]
    )
    assert turned_on(home) == ["light.hall"]
    assert result.data[RESULT_KEY]["floor"] == {"from": "Hallway", "to": None, "as": "the same room as area"}


async def test_room_sent_as_floor_alone(hass: HomeAssistant, home):
    result = await turn_on(hass, API_ID, floor="Hallway", domain=["light"])
    assert turned_on(home) == ["light.hall", "light.stairs"]
    assert result.data[RESULT_KEY]["floor"] == {"from": "Hallway", "to": "Hallway", "as": "area"}


async def test_room_sent_as_floor_with_an_ending(hass: HomeAssistant, home):
    await turn_on(hass, API_ID, "sv", floor="Sovrummet", domain=["light"])
    assert turned_on(home) == ["light.sovrum"]


async def test_floor_naming_another_room_than_area_is_kept(hass: HomeAssistant, home):
    # two different rooms: no way to tell which one was meant, so nothing is changed
    result = await turn_on(hass, API_ID, area="Hallway", floor="Bedroom", domain=["light"])
    assert home == []
    assert result.error is True
    assert "floors_you_can_use" in result.data


async def test_real_floor_untouched(hass: HomeAssistant, home):
    from homeassistant.helpers import floor_registry as fr

    floor = fr.async_get(hass).async_create("Upstairs")
    ar.async_get(hass).async_update(ar.async_get(hass).async_get_area_by_name("Bedroom").id, floor_id=floor.floor_id)
    result = await turn_on(hass, API_ID, floor="Upstairs", domain=["light"])
    assert turned_on(home) == ["light.bedroom"]
    assert RESULT_KEY not in result.data


async def test_several_names_in_one(hass: HomeAssistant, home):
    # 2026-12-21 10:33, "tänd julgranen och stjärnan i fönstret" sent as one name
    with pytest.raises(intent.MatchFailedError):
        await turn_on(hass, llm.LLM_API_ASSIST, name="Hall lamp, Stairs", domain=["light"])
    assert home == []

    result = await turn_on(hass, API_ID, name="Hall lamp, Stairs", domain=["light"])
    assert turned_on(home) == ["light.hall", "light.stairs"]
    assert sorted(t["id"] for t in result.data["data"]["success"]) == ["light.hall", "light.stairs"]
    assert result.data[RESULT_KEY]["name"] == {
        "from": "Hall lamp, Stairs",
        "to": ["Hall lamp", "Stairs"],
        "as": "one call per name",
    }


async def test_several_names_with_spelling(hass: HomeAssistant, home):
    await turn_on(hass, API_ID, name="Livingroom lamp,Bedside lamps", domain=["light"])
    assert turned_on(home) == ["light.bedroom", "light.living_room"]


async def test_several_names_one_unknown_does_nothing(hass: HomeAssistant, home):
    # one part is no real name: nothing is split or guessed, the AI gets the names
    result = await turn_on(hass, API_ID, name="Hall lamp, Ceiling lamp", domain=["light"])
    assert home == []
    assert result.error is True
    assert result.data["names_you_can_use"]


async def test_comma_in_a_real_name_is_kept(hass: HomeAssistant, home):
    entities = er.async_get(hass)
    entry = entities.async_get_or_create("light", "test", "comma")
    entities.async_update_entity(entry.entity_id, name="Lamp, big", aliases=[er.COMPUTED_NAME])
    hass.states.async_set(entry.entity_id, "off", {"friendly_name": "Lamp, big"})
    async_expose_entity(hass, "conversation", entry.entity_id, True)
    result = await turn_on(hass, API_ID, name="Lamp, big", domain=["light"])
    assert turned_on(home) == [entry.entity_id]
    assert RESULT_KEY not in result.data


async def test_several_names_turn_off(hass: HomeAssistant, home):
    off_calls = []

    async def record(call):
        off_calls.append(call)

    hass.services.async_register("light", "turn_off", record)
    for entity_id in ("light.hall", "light.stairs"):
        hass.states.async_set(entity_id, "on", {"friendly_name": LAMPS[entity_id][0]})
    await turn_off(hass, API_ID, name="Hall lamp, Stairs light", domain=["light"])
    assert sorted(e for c in off_calls for e in c.data["entity_id"]) == ["light.hall", "light.stairs"]


def said(text: str):
    """Run a tool call as if the user had said text in this turn."""
    from contextlib import contextmanager
    from types import SimpleNamespace

    from homeassistant.components.conversation.chat_log import UserContent, current_chat_log

    @contextmanager
    def turn():
        token = current_chat_log.set(SimpleNamespace(content=[UserContent(content=text)]))
        try:
            yield
        finally:
            current_chat_log.reset(token)

    return turn()


@pytest.mark.parametrize("sentence", ["Släkten.", "Tänd den", "Tänd lamporna", "Tänd i källaren"])
async def test_whole_home_not_asked_for(hass: HomeAssistant, home, sentence):
    # "Släck den" misheard as "Släkten": the AI sent only a domain, which switches every light in the home.
    with said(sentence):
        result = await turn_on(hass, API_ID, "sv", domain=["light"])
    assert home == []
    assert result.error is True
    assert result.data["error"] == "WholeHomeNotAsked"
    assert result.data["user_said"] == sentence
    assert set(result.data["areas_you_can_use"]) == {"Living room", "Hallway", "Bedroom", "Sovrum"}


@pytest.mark.parametrize("sentence", ["Tänd allt", "Tänd alla lampor", "Tänd i hela huset", "Tänd överallt"])
async def test_whole_home_asked_for(hass: HomeAssistant, home, sentence):
    with said(sentence):
        await turn_on(hass, API_ID, "sv", domain=["light"])
    assert len(turned_on(home)) == len(LAMPS)


async def test_whole_home_check_only_without_a_target(hass: HomeAssistant, home):
    with said("Tänd i sovrummet"):
        await turn_on(hass, API_ID, "sv", area="Sovrum", domain=["light"])
    assert turned_on(home) == ["light.sovrum"]


async def test_whole_home_runs_as_sent_when_unknown(hass: HomeAssistant, home):
    # No chat log (the sentence can't be read), or a language without words: runs as plain Assist would.
    await turn_on(hass, API_ID, "sv", domain=["light"])
    assert len(turned_on(home)) == len(LAMPS)
    home.clear()
    with said("Mach das Licht an"):
        await turn_on(hass, API_ID, "de", domain=["light"])
    assert len(turned_on(home)) == len(LAMPS)
