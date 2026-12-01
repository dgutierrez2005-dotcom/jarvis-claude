"""screen_watch — turn continuous screen viewing on or off."""
from __future__ import annotations

PLUGIN = {
    "name": "screen_watch",
    "description": (
        "Turn continuous screen viewing on or off. When on (the default), you "
        "receive a fresh picture of the user's screen every few seconds and can "
        "answer about what is on screen without calling screen_process. Use when "
        "the user says 'mira mi pantalla todo el tiempo', 'deja de ver mi "
        "pantalla', 'no mires la pantalla', etc."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "'on', 'off' or 'status'."},
        },
        "required": ["action"],
    },
    "tier": "core",
    "brief": "Continuous screen viewing on/off.",
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import screen_watch as sw
    action = str(parameters.get("action", "status")).lower().strip()
    if action in ("on", "start", "enable", "true"):
        sw.set_enabled(True)
        return "Continuous screen viewing is ON. Say so in a few words."
    if action in ("off", "stop", "disable", "false"):
        sw.set_enabled(False)
        return "Continuous screen viewing is OFF. Say so in a few words."
    return f"Continuous screen viewing is {'ON' if sw.enabled() else 'OFF'}."
