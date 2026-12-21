# Fuzzy Assist

**Lets an AI voice agent in Home Assistant use the names people actually say.**

When an AI conversation agent (Ollama, OpenAI, Google, Anthropic and others)
controls a device, Home Assistant only finds the device, room or floor if the AI
sends its name **exactly**, letter for letter and space for space. Bigger models
copy names reliably. Small local models often send what the user said instead,
so the command fails:

| The AI sends | The name in Home Assistant | Plain Assist | Fuzzy Assist |
|---|---|---|---|
| `Livingroom lamp` | `Living room lamp` | ✘ not found | ✔ |
| `Bedrooms` | `Bedroom` | ✘ not found | ✔ |
| `Vardagsrumslampan` | `Vardagsrums lampan` | ✘ not found | ✔ |
| `Sovrummet` | `Sovrum` | ✘ not found | ✔ |
| `Ceiling lamp` (no such lamp) | | ✘ not found | the AI gets the real names and tries again |

Fuzzy Assist fixes the spelling before Home Assistant looks the name up, and
when a name means something else it hands the AI the names that exist. It has no list
of devices or phrases: it reads your exposed devices, areas and floors on every
call, so whatever you add or rename works at once. Nothing else changes: no
aliases to add, no prompt to tune.

## Install

1. **Add it to HACS:**
   [![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Palleri&repository=Fuzzy-assist&category=integration)
   Press **Download**, then **restart Home Assistant**.
2. **Add the integration:**
   [![Add integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=fuzzy_assist)
   Press **Submit**.
3. **Use it on your agent:** Settings → Devices & services → your AI
   integration → your conversation agent → **Configure**. Under
   *Control Home Assistant*, untick **Assist** and tick
   **Assist (fuzzy names)**. Submit.

The tools and their names stay the same, so your prompt needs no change.

**To go back:** tick **Assist** again and untick **Assist (fuzzy names)**.

<details>
<summary>Without the buttons</summary>

- HACS → ⋮ → **Custom repositories** → add `https://github.com/Palleri/Fuzzy-assist`
  as type **Integration** → find **Fuzzy Assist** → **Download** → restart.
- Settings → Devices & services → **Add integration** → **Fuzzy Assist**.
- Manual install: copy `custom_components/fuzzy_assist` to
  `/config/custom_components/fuzzy_assist` and restart.

</details>

## How it works

**Assist (fuzzy names)** gives the AI exactly what **Assist** gives it: the
same tools, the same prompt, the same list of exposed devices and areas. When
the AI calls a device control tool (turn on, turn off, brightness and the
rest), Fuzzy Assist checks the `name`, `area` and `floor` it sent:

1. A name Home Assistant knows is left alone.
2. A name that is only **spelled** differently is corrected: the same letters
   ignoring spaces, hyphens and case (`Livingroom lamp` → `Living room lamp`),
   or the same word with another ending (`Bedrooms` → `Bedroom`,
   `Sovrummet` → `Sovrum`). If it fits more than one thing, nothing is
   changed.
3. An argument in the **wrong place** is moved to the right one:
   - a room sent as a device name ("turn on the bedroom") is used as the
     room, and the other way round;
   - a room sent as a floor (`floor: Kitchen` when the home has no such
     floor but has that room) is used as the room, or dropped when the AI
     also sent that same room as the area;
   - a kind of device sent as a device class (`device_class: light`) is used
     as the domain, where it belongs;
   - a device's name sent with another domain (`Candle`, `light`, when the
     candle is a switch) gets the device's own domain.
4. **Several names sent as one** (`Hall lamp, Stairs`) run as one call per
   name, and the AI gets one answer with every device. Only when the whole
   is no name Home Assistant knows and every part, after the spelling fixes
   above, is a real device or room; otherwise the call runs as sent. Split
   at commas only, so it holds in every language.
5. **The whole home only when asked.** A turn on, turn off or brightness
   call with no name, room or floor switches every device of that kind in
   the home. It runs only when the user's sentence asks for the whole home
   (`allt`, `alla`, `allting`, `hela`, `överallt`; `all`, `everything`,
   `every`, `everywhere`, `whole`). Otherwise nothing is done, and the AI
   gets the rooms it can use and is told to use the device named earlier in
   the conversation ("släck den") or ask which one. Only Swedish and English
   have these words; in other languages, or when the sentence can't be read,
   the call runs as sent.
6. **Nothing else is guessed.** When Home Assistant still finds nothing,
   nothing is done and the tool answers the AI with what it can use: the
   devices in the room it named (or all exposed devices), closest name first,
   each with its room, at most 15; or the rooms (only those with exposed
   devices) or floors when those were wrong; or, for an argument the tool does not take, which one and the
   values it takes. The AI picks the one the user meant and calls again, or
   says it was not found. Understanding what the user meant is the AI's job;
   Fuzzy Assist has no rules about names, so there is nothing to tune when
   you add devices.

When something was corrected, the tool result says so (`names_corrected`,
with `from`, `to` and `as`; `to` is a list for one call per name, `None` for
a dropped floor), so you can see it in the conversation's debug
view. After a miss, the result has `names_you_can_use` (or
`areas_you_can_use`, `floors_you_can_use`, `arguments_to_fix`); after a whole-home call the user did not ask for, `error: WholeHomeNotAsked` with `areas_you_can_use`. Scripts, live
context and every other tool are passed through untouched.

### Languages

Every name rule works the same in every language: there are no word lists
for names. The one word list is the whole-home check above. Two
names are the same word when they start the same and only the end differs a
little: one of them ends at most one letter later, the other at most four
letters, never longer than the part they share, and never with a digit.
So `Sovrummet` → `Sovrum`, `Fönsterlamporna` → `Fönsterlampa`,
`Wohnzimmerlampen` → `Wohnzimmerlampe`, but `Bed` is not `Bedroom`,
`Hallway` is not `Hall lamp` and `Lamp 1` is not `Lamp 2`.

## Home Assistant updates

- Fuzzy Assist only uses Home Assistant's documented LLM building blocks and
  the same name list Home Assistant itself matches against.
- If its name check ever fails, the tool runs with the AI's own arguments,
  exactly like plain Assist.
- The tests run every Monday against the newest Home Assistant release; a
  failure opens an issue in this repository.

Tested with Home Assistant 2026.12.2 and 2026.12.3.

## Development

```bash
uv sync --frozen
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run pytest -q -p asyncio
```

The tests start a real Home Assistant (no test helper package that lags behind
releases) with a made-up home, and check that plain Assist fails where Fuzzy
Assist works.

A new version: raise `version` in `manifest.json`; merging it to `main` creates
the GitHub release that HACS offers as an update.

## License

MIT
