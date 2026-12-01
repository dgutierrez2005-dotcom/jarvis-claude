"""Shared on/off state for continuous screen viewing.

When ON, main.py streams a small screenshot to the Live session every
INTERVAL_S seconds (as realtime video, which does not start a turn), so JARVIS
always knows what is on screen. Saved in config so it survives restarts.
"""
from __future__ import annotations

import io

INTERVAL_S = 4.0
MAX_W, MAX_H = 1024, 576


def enabled() -> bool:
    try:
        from memory.config_manager import load_api_keys
        return bool(load_api_keys().get("screen_watch", True))
    except Exception:
        return False


def set_enabled(on: bool) -> None:
    from memory.config_manager import update_config
    update_config(screen_watch=bool(on))


def grab_frame() -> bytes | None:
    """Small JPEG of the main screen, or None if capture fails."""
    try:
        import mss
        from PIL import Image
        with mss.mss() as sct:
            mons = sct.monitors
            shot = sct.grab(mons[1] if len(mons) > 1 else mons[0])
        img = Image.frombytes("RGB", shot.size, shot.rgb)
        img.thumbnail((MAX_W, MAX_H), Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=60)
        return buf.getvalue()
    except Exception:
        return None
