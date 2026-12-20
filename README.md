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

Fuzzy Assist fixes the name before Home Assistant looks it up. It has no list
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
2. Otherwise it looks for the closest **exposed** name, in this order, and
   stops at the first step that finds exactly one device, room or floor:
   - the same letters, ignoring spaces, hyphens and case (`Livingroom lamp`);
   - the same word without an ending of the agent's language (`Bedrooms`,
     `Sovrummet`);
   - what the AI sent is part of a name (`Porch` → `Porch light`), or a
     name starts what it sent (`Bedroom lamp` → `Bedroom`). A name later in
     what it sent doesn't count: "Ceiling lamp in the bedroom" stays not
     found when there is no ceiling lamp.
3. If the AI sent a room as a device name ("turn on the bedroom"), it is used
   as the room, and the other way round.
4. **A name that fits more than one thing is never guessed.** Home Assistant's
   own "not found" answer comes back, as before.

When a name was changed, the tool result says so (`names_corrected`, with
`from` and `to`), so you can see it in the conversation's debug view.
Scripts, live context and every other tool are passed through untouched.

### Languages

Spaces, hyphens, case and "one name inside the other" work in every language.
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
