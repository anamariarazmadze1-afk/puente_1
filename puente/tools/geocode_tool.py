"""The geocode_location tool the extractor model may call (v1.5).

A thin wrapper around geocode(): the model sends a place text, we return coordinates or "not found".
All code guardrails (cache, quick mode, 12 km town check, town fallback) stay inside geocode().
The model never writes coordinates into its output; code still geocodes the final location_text.
"""

import json

from puente.tools.geocode import geocode

TOOL_NAME = "geocode_location"
MAX_INPUT_CHARS = 200

GEOCODE_TOOL = {
    "name": TOOL_NAME,
    "description": (
        "Look up a place in the Valencia flood area (street, landmark, neighbourhood or town). "
        "Returns lat, lon and display_name, or {\"result\": \"not found\"}. "
        "Call it once with the cleaned place text when the message names a place."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "location_text": {"type": "string", "description": "The place as written, cleaned up, with the town if given."},
        },
        "required": ["location_text"],
        "additionalProperties": False,
    },
}


def run_geocode_tool(tool_input: dict) -> tuple[str, bool]:
    """Run one tool call. Returns (content for the tool_result, is_error). Never raises."""
    text = tool_input.get("location_text") if isinstance(tool_input, dict) else None
    if not isinstance(text, str) or not text.strip():
        return json.dumps({"error": "location_text must be a non-empty string"}), True
    if len(text) > MAX_INPUT_CHARS:
        return json.dumps({"error": f"location_text longer than {MAX_INPUT_CHARS} characters"}), True
    place = geocode(text, quick=True)  # public form speed: cache first, at most 2 lookups
    if place is None:
        return json.dumps({"result": "not found"}), False
    return json.dumps({"lat": round(place["lat"], 5), "lon": round(place["lon"], 5),
                       "display_name": place["display_name"]}, ensure_ascii=False), False
