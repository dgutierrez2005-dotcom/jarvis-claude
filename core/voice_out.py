"""
voice_out — let code running in the background make JARVIS say something.

main.py attaches JarvisLive.speak at start-up. A plugin that finishes later (for
example Claude answering after a minute) calls say(text) and JARVIS reads it.
"""
from __future__ import annotations

from typing import Callable

_speak: Callable[[str], None] | None = None


def attach(fn: Callable[[str], None]) -> None:
    global _speak
    _speak = fn


def say_verbatim(text: str, source: str = "Claude") -> bool:
    """Ask the voice model to read `text` aloud exactly, without answering it."""
    if _speak is None or not text.strip():
        return False
    _speak(
        f"[RESPUESTA DE {source.upper()}] Léela en voz alta tal cual, en español, sin "
        f"añadir, quitar ni comentar nada, y sin llamar ninguna herramienta:\n\n{text}"
    )
    return True
