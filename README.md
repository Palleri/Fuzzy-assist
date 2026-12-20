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
   or the same word without an ending of the agent's language (`Bedrooms` →
   `Bedroom`, `Sovrummet` → `Sovrum`). If it fits more than one thing,
   nothing is changed. A room sent as a device name ("turn on the bedroom") is
   used as the room, and the other way round.
3. **Nothing else is guessed.** When Home Assistant still finds nothing,
   nothing is done and the tool answers the AI with the names it can use:
   the devices in the room it named (or all exposed devices of that kind), or
   the rooms or floors when those were wrong. The AI picks the one the user
   meant and calls again, or says it was not found. Understanding what the
   user meant is the AI's job; Fuzzy Assist has no rules about names, so
   there is nothing to tune when you add devices.

When a name was corrected, the tool result says so (`names_corrected`, with
`from` and `to`), so you can see it in the conversation's debug view. After
a miss, the result has `names_you_can_use` (or `areas_you_can_use`,
`floors_you_can_use`). Scripts, live context and every other tool are
passed through untouched.

### Languages

Spaces, hyphens, case and the list of names after a miss work in every language.
Word endings are known for:

| Language | Endings tried without |
|---|---|
| English | plural `-s`, `-es` |
| Swedish | definite and plural forms, such as `-en`, `-et`, `-n`, `-na`, `-arna` |

Your language is missing? Add its endings to `ENDINGS` in
[`matching.py`](custom_components/fuzzy_assist/matching.py) with a test in
[`tests/test_matching.py`](tests/test_matching.py), and open a pull request.

## Home Assistant updates

- Fuzzy Assist only uses Home Assistant's documented LLM building blocks and
  the same name list Home Assistant itself matches against.
- If its name check ever fails, the tool runs with the AI's own arguments,
  exactly like plain Assist.
- The tests run every Monday against the newest Home Assistant release; a
  failure opens an issue in this repository.

Tested with Home Assistant 2026.12.2.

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
