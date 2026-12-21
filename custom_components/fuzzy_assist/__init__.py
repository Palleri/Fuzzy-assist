"""Fuzzy Assist.

An LLM API with the same tools and prompt as Home Assistant's own Assist API.
Before a device control tool runs, a name, area or floor the model sent that
Home Assistant would not find is replaced when it is only spelled differently
("Livingroom lamp" -> "Living room lamp", "Sovrummet" -> "Sovrum"), and an
argument in the wrong slot is moved to the right one (a domain sent as a
device class; a room sent as a device name or as a floor). Several device
names sent as one, comma-separated, run one by one when every one of them is a
real name. A call that would switch every device of a kind in the whole
home runs only when the user's sentence asks for the whole home ("släck
allt"). Nothing else is guessed: when
Home Assistant still finds nothing, the tool answers with the names the AI
can use, so the AI picks one and calls again.

It only touches documented LLM helpers. If anything in it fails, the tool
runs with the model's own arguments, exactly as with plain Assist.
"""

from __future__ import annotations

import logging
import re
from typing import Any

try:
    import probatio  # Home Assistant 2026.12 and later
except ImportError:  # older releases validate with voluptuous, which has the same names
    import voluptuous as probatio  # type: ignore[no-redef]

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
    intent,
    llm,
)

from .const import API_ID, API_NAME, MAX_NAMES, RESULT_KEY, WHOLE_HOME_TOOLS, WHOLE_HOME_WORDS
from .matching import Target, closest, closest_target, is_exact, likeness, normalize, split_names

_LOGGER = logging.getLogger(__name__)

NEXT_STEP = (
    "Nothing was done. If one of these is what the user meant, call the tool "
    "again now with it. If none fits, tell the user it was not found."
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Register the API."""
    entry.async_on_unload(llm.async_register_api(hass, FuzzyAssistAPI(hass)))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unregister the API (done by async_on_unload)."""
    return True


class FuzzyAssistAPI(llm.API):
    """Home Assistant's Assist API with fuzzy names."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Init the API."""
        super().__init__(hass=hass, id=API_ID, name=API_NAME)

    async def async_get_api_instance(self, llm_context: llm.LLMContext) -> llm.APIInstance:
        """Return Assist's tools and prompt, the device control tools wrapped."""
        assist = await llm.async_get_api(self.hass, llm.LLM_API_ASSIST, llm_context)
        try:
            tools: list[llm.Tool] = [
                FuzzyTool(tool) if isinstance(tool, llm.IntentTool) else tool
                for tool in assist.tools
            ]
        except Exception:
            _LOGGER.exception("Could not wrap Assist's tools; using them unchanged")
            tools = list(assist.tools)
        return llm.APIInstance(
            api=self,
            api_prompt=assist.api_prompt,
            llm_context=llm_context,
            tools=tools,
            custom_serializer=assist.custom_serializer,
        )


class FuzzyTool(llm.Tool):
    """A device control tool that fixes names before it runs."""

    def __init__(self, tool: llm.Tool) -> None:
        """Copy everything the model sees from the wrapped tool."""
        self.tool = tool
        self.name = tool.name
        self.title = tool.title
        self.description = tool.description
        self.parameters = tool.parameters
        self.annotations = tool.annotations
        self.integration = tool.integration

    async def async_call(
        self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext
    ) -> Any:
        """Fix the names, then run the wrapped tool."""
        try:
            parts = several_names(hass, tool_input.tool_args, llm_context, self.parameters)
        except Exception:
            _LOGGER.exception("Name split failed; running %s as sent", self.name)
            parts = None
        if parts:
            return await self._call_each(hass, tool_input, llm_context, parts)
        return await self._call_one(hass, tool_input, llm_context)

    async def _call_each(
        self,
        hass: HomeAssistant,
        tool_input: llm.ToolInput,
        llm_context: llm.LLMContext,
        parts: list[tuple[dict[str, Any], dict[str, dict[str, Any]]]],
    ) -> Any:
        """Several names sent as one ("Lamp A, Lamp B"): one call per name, one result."""
        results = []
        for args, _ in parts:
            results.append(await self._call_one(hass, _with_args(tool_input, args), llm_context))
        merged = _merge_results(results)
        names = [args.get("name", args.get("area")) for args, _ in parts]
        _LOGGER.info("%s: one call per name %s", self.name, names)
        data = getattr(merged, "data", merged)
        if isinstance(data, dict):
            data[RESULT_KEY] = {
                "name": {"from": tool_input.tool_args.get("name"), "to": names, "as": "one call per name"}
            }
        return merged

    async def _call_one(
        self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext
    ) -> Any:
        """Fix the names of one call, then run the wrapped tool."""
        args = tool_input.tool_args
        corrections: dict[str, dict[str, Any]] = {}
        try:
            args, corrections = fix_names(hass, tool_input.tool_args, llm_context, self.parameters)
        except Exception:
            _LOGGER.exception("Name check failed; running %s unchanged", self.name)

        try:
            refused = whole_home_not_asked(hass, self.tool, args, llm_context)
        except Exception:
            _LOGGER.exception("Whole-home check failed; running %s as sent", self.name)
            refused = None
        if refused:
            _LOGGER.info("%s: whole home not asked for (%r); nothing done", self.name, refused["user_said"])
            return _error_result(refused)

        try:
            result = await self.tool.async_call(
                hass,
                llm.ToolInput(
                    tool_name=tool_input.tool_name,
                    tool_args=args,
                    id=tool_input.id,
                    external=tool_input.external,
                ),
                llm_context,
            )
        except intent.MatchFailedError as err:
            try:
                return _error_result(not_found(hass, args, llm_context, err))
            except Exception:
                _LOGGER.exception("Could not list names; returning Home Assistant's error")
            raise
        except intent.InvalidSlotInfo as err:
            try:
                return _error_result(invalid_slots(args, self.parameters, err))
            except Exception:
                _LOGGER.exception("Could not explain the arguments; returning Home Assistant's error")
            raise

        if corrections:
            _LOGGER.info("%s: names corrected %s", self.name, corrections)
            data = getattr(result, "data", result)
            if isinstance(data, dict):
                data[RESULT_KEY] = corrections
        return result


def _with_args(tool_input: llm.ToolInput, args: dict[str, Any]) -> llm.ToolInput:
    return llm.ToolInput(
        tool_name=tool_input.tool_name,
        tool_args=args,
        id=tool_input.id,
        external=tool_input.external,
    )


def _merge_results(results: list[Any]) -> Any:
    """One result from several: every device that was switched, and every failure.

    A part that failed answers with Home Assistant's error and the names to use
    for it (as one call would), kept under "not_done".
    """
    done = [r for r in results if not getattr(r, "error", False)]
    failed = [r for r in results if getattr(r, "error", False)]
    if not done:
        return results[0]
    merged = done[0]
    data = getattr(merged, "data", merged)
    if not isinstance(data, dict) or not isinstance(data.get("data"), dict):
        return merged
    for other in done[1:]:
        other_data = getattr(other, "data", other)
        inner = other_data.get("data") if isinstance(other_data, dict) else None
        if isinstance(inner, dict):
            for key in ("success", "failed"):
                data["data"].setdefault(key, []).extend(inner.get(key) or [])
    if failed:
        data["not_done"] = [getattr(r, "data", r) for r in failed]
        data["next_step"] = (
            "The devices in data.success were switched. Nothing was done for not_done: "
            "if one of its names is what the user meant, call the tool again now with it; "
            "if none fits, tell the user that part was not found."
        )
    return merged


def several_names(
    hass: HomeAssistant,
    args: dict[str, Any],
    llm_context: llm.LLMContext,
    parameters: Any = None,
) -> list[tuple[dict[str, Any], dict[str, dict[str, Any]]]] | None:
    """The arguments for one call per name, when the AI sent several names as one.

    "Julgranen, Vardagsrumsstjärnan" in name: split at the commas, but only when
    the whole is no name Home Assistant knows and every part, after the usual
    spelling fixes, is a device (or room) that exists. Otherwise None, and the
    call runs as sent.
    """
    name = args.get("name")
    if not isinstance(name, str):
        return None
    parts = split_names(name)
    if len(parts) < 2:
        return None
    if is_exact(name, _entity_targets(hass, None, llm_context.assistant)):
        return None
    planned = []
    areas = _area_targets(hass)
    for part in parts:
        fixed, corrections = fix_names(hass, {**args, "name": part}, llm_context, parameters)
        if "name" in fixed:
            known = _entity_targets(hass, fixed.get("domain"), llm_context.assistant)
            if not is_exact(fixed["name"], known):
                return None
        elif not is_exact(fixed.get("area") or "", areas):
            return None
        planned.append((fixed, corrections))
    return planned


def _user_sentence() -> str | None:
    """What the user said in this turn, from the conversation's chat log; None when it can't be read."""
    try:
        from homeassistant.components.conversation.chat_log import current_chat_log
    except ImportError:
        return None
    chat_log = current_chat_log.get()
    if chat_log is None:
        return None
    for content in reversed(chat_log.content):
        if getattr(content, "role", None) == "user":
            text = getattr(content, "content", None)
            return text if isinstance(text, str) else None
    return None


def whole_home_not_asked(
    hass: HomeAssistant, tool: llm.Tool, args: dict[str, Any], llm_context: llm.LLMContext
) -> dict[str, Any] | None:
    """The answer for a whole-home switch the user did not ask for; None when the call may run.

    "Släck den" misheard as "Släkten" was sent as HassTurnOff with only a
    domain: every light in the home went off. Such a call runs only when the
    user's sentence holds a word for the whole home ("allt", "alla", "hela").
    When the sentence or the language's words are unknown, it runs as sent.
    """
    intent_type = getattr(tool, "intent_type", None) or tool.name
    if intent_type not in WHOLE_HOME_TOOLS:
        return None
    if any(isinstance(args.get(slot), str) and args[slot].strip() for slot in ("name", "area", "floor")):
        return None
    language = (llm_context.language or hass.config.language or "").split("-")[0].lower()
    words = WHOLE_HOME_WORDS.get(language)
    said = _user_sentence()
    if not words or said is None:
        return None
    if set(re.findall(r"\w+", said.casefold())) & set(words):
        return None
    used = {_entity_area(hass, entity_id) for entity_id, _ in _entity_targets(hass, args.get("domain"), llm_context.assistant)}
    return {
        "success": False,
        "error": "WholeHomeNotAsked",
        "error_text": "This would switch every such device in the whole home, and the user did not ask for that.",
        "nothing_was_done": True,
        "user_said": said,
        "areas_you_can_use": [names[0] for area_id, names in _area_targets(hass) if area_id in used and names],
        "next_step": (
            "Nothing was done. If the user meant a device or room named earlier in the conversation, "
            "call the tool again now with its name or area. Otherwise ask the user which device or room."
        ),
    }


def _error_result(answer: dict[str, Any]) -> Any:
    """The answer, marked as an error as Home Assistant marks its own."""
    if result_type := getattr(llm, "ToolResult", None):
        return result_type(data=answer, error=True)
    return answer


def _slot_validators(parameters: Any) -> dict[str, Any]:
    """Each argument's validator from the tool's schema, by argument name."""
    schema = getattr(parameters, "schema", None)
    if not isinstance(schema, dict):
        return {}
    return {str(key): validator for key, validator in schema.items()}


def _accepts(validator: Any, value: Any) -> bool:
    """True when the tool's schema takes this value for the argument."""
    try:
        probatio.Schema(validator)(value)
    except probatio.Invalid:
        return False
    return True


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def fix_names(
    hass: HomeAssistant,
    args: dict[str, Any],
    llm_context: llm.LLMContext,
    parameters: Any = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Return the arguments with unknown names replaced, and what was changed."""
    args = dict(args)
    corrections: dict[str, dict[str, Any]] = {}

    def change(slot: str, old: Any, new: Any, *, to_slot: str | None = None) -> None:
        if to_slot is None:
            args[slot] = new
        else:
            del args[slot]
            args[to_slot] = new
        corrections[slot] = {"from": old, "to": new, "as": to_slot or slot}

    def drop(slot: str, old: Any, why: str) -> None:
        del args[slot]
        corrections[slot] = {"from": old, "to": None, "as": why}

    _fix_device_class(hass, args, parameters, change)

    entities = None
    areas = None

    name = args.get("name")
    if isinstance(name, str) and name.strip():
        entities = _entity_targets(hass, args.get("domain"), llm_context.assistant)
        if not is_exact(name, entities):
            if fixed := closest(name, entities):
                change("name", name, fixed)
            elif args.get("domain") and _fix_domain(hass, args, name, llm_context, change):
                pass
            elif not args.get("area"):
                # "turn on the bedroom": the model sent a room as a device name
                areas = _area_targets(hass)
                if fixed := closest(name, areas):
                    change("name", name, fixed, to_slot="area")

    area = args.get("area")
    if isinstance(area, str) and area.strip():
        areas = areas if areas is not None else _area_targets(hass)
        if not is_exact(area, areas):
            if fixed := closest(area, areas):
                change("area", area, fixed)
            elif not args.get("name"):
                # "turn on the desk lamp": the model sent a device as a room
                entities = _entity_targets(hass, args.get("domain"), llm_context.assistant)
                if fixed := closest(area, entities):
                    change("area", area, fixed, to_slot="name")

    floor = args.get("floor")
    if isinstance(floor, str) and floor.strip():
        floors = _floor_targets(hass)
        if not is_exact(floor, floors):
            if fixed := closest(floor, floors):
                change("floor", floor, fixed)
            else:
                # "släck i köket": the model sent a room as the floor
                areas = areas if areas is not None else _area_targets(hass)
                floor_area = _target_id(floor, areas)
                area = args.get("area")
                if floor_area is None:
                    pass
                elif not (isinstance(area, str) and area.strip()):
                    room = floor if is_exact(floor, areas) else closest(floor, areas)
                    change("floor", floor, room, to_slot="area")
                elif _target_id(area, areas) == floor_area:
                    drop("floor", floor, "the same room as area")

    return args, corrections


def _target_id(value: str, targets: list[Target]) -> str | None:
    """The id of the one target with this name, exactly or only spelled differently."""
    wanted = normalize(value)
    for target_id, names in targets:
        if target_id == value or any(normalize(n) == wanted for n in names):
            return target_id
    found = closest_target(value, targets)
    return found[0] if found else None


def _fix_device_class(hass: HomeAssistant, args: dict[str, Any], parameters: Any, change) -> None:
    """Move a domain sent as a device class to the domain argument.

    "Turn on the bedroom" sent as device_class ["light"]: "light" is no device
    class the tool takes, but it is the domain of devices in this home, so it
    belongs in domain. A value that is neither stays, and Home Assistant's
    error goes back to the AI with the values it can use.
    """
    if "device_class" not in args:
        return
    validator = _slot_validators(parameters).get("device_class")
    if validator is None:
        return
    domains = {state.domain for state in hass.states.async_all()}
    sent = _as_list(args["device_class"])
    moved = [v for v in sent if isinstance(v, str) and v in domains and not _accepts(validator, [v])]
    if not moved:
        return
    kept = [v for v in sent if v not in moved]
    domain = list(dict.fromkeys([*_as_list(args.get("domain")), *moved]))
    if kept:
        change("device_class", args["device_class"], kept)
        change("domain", args.get("domain"), domain)
    else:
        change("device_class", args["device_class"], domain, to_slot="domain")


def _fix_domain(
    hass: HomeAssistant,
    args: dict[str, Any],
    name: str,
    llm_context: llm.LLMContext,
    change,
) -> bool:
    """A name of a device of another domain than the AI sent: use its domain.

    The name points at exactly one device; the domain the AI added only
    filtered it out ("Julstake", domain light, when Julstake is a switch).
    """
    everything = _entity_targets(hass, None, llm_context.assistant)
    if is_exact(name, everything):
        wanted = normalize(name)
        ids = [i for i, names in everything if i == name or any(normalize(n) == wanted for n in names)]
        if len(ids) != 1:
            return False
        entity_id, fixed = ids[0], None
    elif found := closest_target(name, everything):
        entity_id, fixed = found
    else:
        return False
    if fixed is not None:
        change("name", name, fixed)
    change("domain", args.get("domain"), [entity_id.split(".", 1)[0]])
    return True


def _entity_targets(hass: HomeAssistant, domain: Any, assistant: str | None) -> list[Target]:
    """Every exposed entity with the names Home Assistant matches against."""
    domains = {d for d in _as_list(domain) if isinstance(d, str)}

    registry = er.async_get(hass)
    targets: list[Target] = []
    for state in hass.states.async_all(domains or None):
        if assistant and not async_should_expose(hass, assistant, state.entity_id):
            continue
        entry = registry.async_get(state.entity_id)
        try:
            names = intent.async_get_entity_aliases(hass, entry, state=state)
        except Exception:  # an update changed the helper: fall back to the shown name
            names = [state.name, *(alias for alias in (entry.aliases if entry else ()) if isinstance(alias, str))]
        targets.append((state.entity_id, [n for n in names if isinstance(n, str) and n.strip()]))
    return targets


def _area_targets(hass: HomeAssistant) -> list[Target]:
    """Every area with its name and aliases."""
    return [
        (area.id, [area.name, *(a for a in area.aliases if isinstance(a, str))])
        for area in ar.async_get(hass).async_list_areas()
    ]


def _floor_targets(hass: HomeAssistant) -> list[Target]:
    """Every floor with its name and aliases."""
    return [
        (floor.floor_id, [floor.name, *(a for a in floor.aliases if isinstance(a, str))])
        for floor in fr.async_get(hass).async_list_floors()
    ]


def _reason(err: intent.MatchFailedError) -> str | None:
    """Why Home Assistant found nothing (NAME, AREA, DOMAIN, ...), if it says."""
    reason = getattr(getattr(err, "result", None), "no_match_reason", None)
    return getattr(reason, "name", None)


def not_found(
    hass: HomeAssistant, args: dict[str, Any], llm_context: llm.LLMContext, err: intent.MatchFailedError
) -> dict[str, Any]:
    """Home Assistant's error, with the names that exist, for the AI to retry with."""
    answer: dict[str, Any] = {
        "success": False,
        "error": "MatchFailedError",
        "error_text": str(err) or "No match",
        "nothing_was_done": True,
    }
    areas = _area_targets(hass)
    area = args.get("area")
    floor = args.get("floor")
    name = args.get("name")
    if isinstance(floor, str) and floor.strip() and not is_exact(floor, floors := _floor_targets(hass)):
        answer["floors_you_can_use"] = [names[0] for _, names in floors if names]
    elif isinstance(area, str) and area.strip() and not is_exact(area, areas):
        # only rooms that hold something the AI may control; all rooms if none do
        used = {
            _entity_area(hass, entity_id)
            for entity_id, _ in _entity_targets(hass, None, llm_context.assistant)
        }
        listed = [t for t in areas if t[0] in used] or areas
        answer["areas_you_can_use"] = [names[0] for _, names in listed if names]
    else:
        # A wrong domain or device class filtered out the device: list every kind.
        domain = None if _reason(err) in ("DOMAIN", "DEVICE_CLASS") else args.get("domain")
        entities = _entity_targets(hass, domain, llm_context.assistant)
        area_names = {area_id: names[0] for area_id, names in areas if names}
        entity_areas = {entity_id: _entity_area(hass, entity_id) for entity_id, _ in entities}
        if isinstance(area, str) and area.strip():
            area_ids = {
                area_id
                for area_id, names in areas
                if any(normalize(n) == normalize(area) for n in names)
            }
            # the devices in the room the AI named, of the kind it named, else of any kind
            in_area = [t for t in entities if entity_areas[t[0]] in area_ids]
            if not in_area and domain is not None:
                everything = _entity_targets(hass, None, llm_context.assistant)
                entity_areas.update({i: _entity_area(hass, i) for i, _ in everything})
                in_area = [t for t in everything if entity_areas[t[0]] in area_ids]
            entities = in_area or entities
        if isinstance(name, str) and name.strip():
            # closest names first; the AI still picks
            entities = sorted(entities, key=lambda t: -likeness(name, t[1]))
        answer["names_you_can_use"] = [
            _describe(names, area_names.get(entity_areas.get(entity_id) or ""))
            for entity_id, names in entities[:MAX_NAMES]
            if names
        ]
    answer["next_step"] = NEXT_STEP
    return answer


def _describe(names: list[str] | tuple[str, ...], area: str | None) -> str:
    """ "Stairs light / Stairs (Hallway)": every name, and the room it is in."""
    text = " / ".join(dict.fromkeys(names))
    return f"{text} ({area})" if area else text


def invalid_slots(
    args: dict[str, Any], parameters: Any, err: intent.InvalidSlotInfo
) -> dict[str, Any]:
    """Home Assistant's error, with which argument was wrong and what it takes."""
    validators = _slot_validators(parameters)
    wrong: dict[str, str] = {}
    for slot, value in args.items():
        if slot not in validators:
            wrong[slot] = "this tool has no such argument"
            continue
        try:
            probatio.Schema(validators[slot])(value)
        except probatio.Invalid as invalid:
            wrong[slot] = str(invalid)
    answer: dict[str, Any] = {
        "success": False,
        "error": "InvalidSlotInfo",
        "error_text": str(err) or "Invalid arguments",
        "nothing_was_done": True,
    }
    if wrong:
        answer["arguments_to_fix"] = wrong
    answer["next_step"] = (
        "Nothing was done. Call the tool again now with these arguments fixed or left out."
    )
    return answer


def _entity_area(hass: HomeAssistant, entity_id: str) -> str | None:
    """The entity's area, or its device's."""
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None:
        return None
    if entry.area_id:
        return entry.area_id
    if entry.device_id and (device := dr.async_get(hass).async_get(entry.device_id)):
        return device.area_id
    return None
