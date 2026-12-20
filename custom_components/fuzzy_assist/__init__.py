"""Fuzzy Assist.

An LLM API with the same tools and prompt as Home Assistant's own Assist API.
Before a device control tool runs, a name, area or floor the model sent that
Home Assistant would not find is replaced by the closest one it knows
("Livingroom lamp" -> "Living room lamp", "Sovrummet" -> "Sovrum").

It only touches documented LLM helpers. If anything in it fails, the tool
runs with the model's own arguments, exactly as with plain Assist.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    entity_registry as er,
    floor_registry as fr,
    intent,
    llm,
)

from .const import API_ID, API_NAME, RESULT_KEY
from .matching import Target, closest, is_exact

_LOGGER = logging.getLogger(__name__)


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
        args = tool_input.tool_args
        corrections: dict[str, dict[str, str]] = {}
        try:
            args, corrections = fix_names(hass, tool_input.tool_args, llm_context)
        except Exception:
            _LOGGER.exception("Name check failed; running %s unchanged", self.name)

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

        if corrections:
            _LOGGER.info("%s: names corrected %s", self.name, corrections)
            data = getattr(result, "data", result)
            if isinstance(data, dict):
                data[RESULT_KEY] = corrections
        return result


def fix_names(
    hass: HomeAssistant, args: dict[str, Any], llm_context: llm.LLMContext
) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
    """Return the arguments with unknown names replaced, and what was changed."""
    args = dict(args)
    corrections: dict[str, dict[str, str]] = {}
    language = llm_context.language

    def change(slot: str, old: str, new: str, *, to_slot: str | None = None) -> None:
        if to_slot is None:
            args[slot] = new
        else:
            del args[slot]
            args[to_slot] = new
        corrections[slot] = {"from": old, "to": new, "as": to_slot or slot}

    entities = None
    areas = None

    name = args.get("name")
    if isinstance(name, str) and name.strip():
        entities = _entity_targets(hass, args.get("domain"), llm_context.assistant)
        if not is_exact(name, entities):
            if fixed := closest(name, entities, language):
                change("name", name, fixed)
            elif not args.get("area"):
                # "turn on the bedroom": the model sent a room as a device name
                areas = _area_targets(hass)
                if fixed := closest(name, areas, language):
                    change("name", name, fixed, to_slot="area")

    area = args.get("area")
    if isinstance(area, str) and area.strip():
        areas = areas if areas is not None else _area_targets(hass)
        if not is_exact(area, areas):
            if fixed := closest(area, areas, language):
                change("area", area, fixed)
            elif not args.get("name"):
                # "turn on the desk lamp": the model sent a device as a room
                entities = (
                    entities
                    if entities is not None
                    else _entity_targets(hass, args.get("domain"), llm_context.assistant)
                )
                if fixed := closest(area, entities, language):
                    change("area", area, fixed, to_slot="name")

    floor = args.get("floor")
    if isinstance(floor, str) and floor.strip():
        floors = _floor_targets(hass)
        if not is_exact(floor, floors) and (fixed := closest(floor, floors, language)):
            change("floor", floor, fixed)

    return args, corrections


def _entity_targets(hass: HomeAssistant, domain: Any, assistant: str | None) -> list[Target]:
    """Every exposed entity with the names Home Assistant matches against."""
    if isinstance(domain, str):
        domains = {domain}
    elif isinstance(domain, list):
        domains = {d for d in domain if isinstance(d, str)}
    else:
        domains = set()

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
