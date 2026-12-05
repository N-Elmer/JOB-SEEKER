"""The user's preferences from the Settings page: each one's default and the shape a saved value must
have. The API checks every change against SCHEMA (a trust boundary); readers take the default when
nothing is saved. Engine choices are kept apart, by EngineCatalog."""

from __future__ import annotations

TIME = {"type": "string", "pattern": "^([01][0-9]|2[0-3]):[0-5][0-9]$"}  # 24-hour HH:MM
MODEL = {"type": "string", "pattern": "^[A-Za-z0-9._:/-]{1,100}$"}  # an Ollama model name

# key: (default, JSON schema of a saved value)
PREFERENCES = {
    # how often the scheduler searches for jobs (D6 reads it)
    "search_every_hours": (6, {"type": "integer", "minimum": 1, "maximum": 168}),
    # no background run starts between from and to (contract 8); None: no quiet hours
    "quiet_hours": (None, {"type": ["object", "null"], "properties": {"from": TIME, "to": TIME},
                           "required": ["from", "to"], "additionalProperties": False}),
    "paused": (False, {"type": "boolean"}),  # background work held; what the user starts still runs
    "daily_run_budget": (40, {"type": "integer", "minimum": 0, "maximum": 1000}),  # ponytail: 40 is a guess
    "console_view": ("readable", {"enum": ["readable", "raw"]}),  # the Console's view when it opens
    # details replaced by placeholders before a task goes to the online AI, put back in its answer
    "private_terms": ([], {"type": "array", "maxItems": 200, "uniqueItems": True,
                           "items": {"type": "string", "minLength": 2, "maxLength": 200}}),
    # the local models (Ollama, F7); chosen in S7 and S8. A new embedding model needs its vectors made
    # again, and for mail a clean replay before it applies (contract 5)
    "decision_model": ("laya", MODEL),
    "judge_model": ("gemma4:e4b", MODEL),
    "embedding_model": ("embeddinggemma", MODEL),
    "local_ai_device": ("auto", {"enum": ["auto", "cpu"]}),  # auto: Ollama uses the GPU when there is room
}
SCHEMA = {"type": "object", "properties": {k: s for k, (_, s) in PREFERENCES.items()}, "additionalProperties": False}


def in_window(now: str, start: str, end: str) -> bool:
    """Is HH:MM `now` inside [start, end)? A window may cross midnight; start == end is empty."""
    return start <= now < end if start <= end else now >= start or now < end


if __name__ == "__main__":
    assert in_window("23:30", "22:00", "07:00") and in_window("06:59", "22:00", "07:00")
    assert not in_window("07:00", "22:00", "07:00") and not in_window("12:00", "22:00", "07:00")
    assert in_window("13:00", "12:00", "14:00") and not in_window("14:00", "12:00", "14:00")
    assert not in_window("09:00", "09:00", "09:00")
    print("ok")
