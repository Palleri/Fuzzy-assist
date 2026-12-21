"""Constants for Fuzzy Assist."""

DOMAIN = "fuzzy_assist"
API_ID = "fuzzy_assist"
API_NAME = "Assist (fuzzy names)"
RESULT_KEY = "names_corrected"
MAX_NAMES = 15
"""At most this many devices are listed back to the AI after a miss."""

WHOLE_HOME_TOOLS = ("HassTurnOn", "HassTurnOff", "HassLightSet")
"""Tools that switch every device of a kind in the home when sent no name, area or floor."""

WHOLE_HOME_WORDS = {
    "sv": ("allt", "alla", "allting", "hela", "överallt"),
    "en": ("all", "everything", "every", "everywhere", "whole"),
}
"""Words that ask for the whole home, per language. A language not listed here is not checked."""
