"""
claude_brain — Claude is JARVIS's brain.

Everything the user asks goes, word for word, to one fixed session in the
Claude desktop app (the "JARVIS" session, working in Jarvis/cerebro). Claude
decides and acts there with all its tools (computer use, browser, files,
connectors), and the user can read the whole conversation in the app or on the
phone. When Claude's turn ends, its last message is read aloud by JARVIS.

Permission prompts in that session stay with the user: JARVIS never clicks them.
"""
from __future__ import annotations

import ctypes
import importlib.util
import json
import os
import threading
import time
from pathlib import Path

PLUGIN = {
    "name": "claude_brain",
    "description": (
        "YOUR BRAIN — Claude. Call this for EVERY request the user makes (questions, "
        "tasks, opening programs, the screen, the browser, files, research, plans, "
        "anything), passing the user's exact words in Spanish as `text`. Claude "
        "decides and does the work; you are only the voice. Do not answer or act on "
        "your own. Claude's answer arrives later as a message starting with "
        "[RESPUESTA DE CLAUDE]: read it aloud exactly. Only exceptions: 'detente' / "
        "'stop' (just stop talking) and plain greetings."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "text": {"type": "STRING", "description": "What the user said, word for word."},
        },
        "required": ["text"],
    },
    "behavior": "NON_BLOCKING",
    "tier": "core",
    "brief": "Send the user's request to Claude, JARVIS's brain.",
}

# The folder the JARVIS session works in (next to the program folder), and that
# session's link (config key brain_session_link, see readme: "Claude como JARVIS").
_BRAIN_DIR = Path(__file__).resolve().parent.parent.parent / "cerebro"
_DEFAULT_LINK = ""
_PREFIX = "[JARVIS voz] "
_MAX_WAIT_S = 30 * 60
_user32 = ctypes.WinDLL("user32", use_last_error=True)


def _cfg(key: str, default):
    try:
        from memory.config_manager import load_api_keys
        return load_api_keys().get(key, default) or default
    except Exception:
        return default


def _app():
    """The claude_app plugin: finding, focusing and typing into the Claude window."""
    spec = importlib.util.spec_from_file_location(
        "_jarvis_claude_app", Path(__file__).with_name("claude_app.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _transcript_dir() -> Path:
    key = "".join(c if c.isalnum() else "-" for c in str(_BRAIN_DIR))
    return Path.home() / ".claude" / "projects" / key


def _transcript() -> Path | None:
    d = _transcript_dir()
    files = sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime) if d.exists() else []
    return files[-1] if files else None


def _entries(path: Path):
    try:
        with path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    yield json.loads(line)
                except Exception:
                    continue
    except Exception:
        return


def _user_text(e: dict) -> str:
    c = (e.get("message") or {}).get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _send(text: str) -> str | None:
    """Type `text` into the JARVIS session and press Enter. Returns an error or None."""
    import pyautogui
    import pyperclip
    app = _app()
    before = _user32.GetForegroundWindow()
    link = _cfg("brain_session_link", _DEFAULT_LINK)
    if not link.startswith("claude://"):
        return ("Falta conectar la sesión JARVIS de la app de Claude "
                "(brain_session_link en config/api_keys.json).")
    try:
        os.startfile(link)                # opens that exact session in the app
    except Exception as e:
        return f"No pude abrir la sesión JARVIS en la app de Claude: {e}"
    hwnd = None
    for _ in range(30):
        time.sleep(0.4)
        hwnd = app._find_claude_window()
        if hwnd:
            break
    if not hwnd:
        return "No encontré la ventana de la app de Claude."
    time.sleep(1.2)                       # let the app switch to the session
    if not app._focus(hwnd):
        return "No pude traer la app de Claude al frente."
    app._click_composer(hwnd)
    time.sleep(0.2)
    try:
        old = pyperclip.paste()
    except Exception:
        old = ""
    pyperclip.copy(text)
    time.sleep(0.1)
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.3)
    pyautogui.press("enter")
    time.sleep(0.3)
    try:
        pyperclip.copy(old)
    except Exception:
        pass
    # Give the user back the window they were in.
    if before and before != hwnd:
        try:
            _user32.SetForegroundWindow(before)
        except Exception:
            pass
    return None


def _wait_reply(sent: str, player) -> None:
    """Follow the session transcript and speak Claude's final message of the turn."""
    from core import voice_out
    start = time.time()
    path, seen_at = None, None
    # 1) find our message in the transcript
    while time.time() - start < 20:
        path = _transcript()
        if path:
            for i, e in enumerate(_entries(path)):
                if e.get("type") == "user" and sent[:120] in _user_text(e):
                    seen_at = i
        if seen_at is not None:
            break
        time.sleep(0.7)
    if seen_at is None:
        voice_out.say_verbatim("No pude confirmar que Claude recibió el mensaje. "
                               "Revisa la sesión JARVIS en la app de Claude.", "JARVIS")
        return

    last_text, ended, warned = "", False, False
    last_change, last_size = time.time(), -1
    waiting_tool = False
    while time.time() - start < _MAX_WAIT_S:
        time.sleep(1.0)
        try:
            size = path.stat().st_size
        except Exception:
            continue
        if size != last_size:
            last_size, last_change = size, time.time()
            entries = list(_entries(path))[seen_at + 1:]
            pending_tool = False
            ended = False
            for e in entries:
                t = e.get("type")
                m = e.get("message") or {}
                if t == "assistant":
                    for b in m.get("content") or []:
                        if isinstance(b, dict) and b.get("type") == "text" and b.get("text", "").strip():
                            last_text = b["text"].strip()
                        if isinstance(b, dict) and b.get("type") == "tool_use":
                            pending_tool = True
                    ended = m.get("stop_reason") == "end_turn"
                elif t == "user" and isinstance(m.get("content"), list):
                    pending_tool = False
                elif t == "user" and isinstance(m.get("content"), str) and not e.get("isMeta"):
                    ended = False            # another request queued after ours
            waiting_tool = pending_tool and not ended
        quiet = time.time() - last_change
        if ended and quiet > 1.5:
            break
        # A tool call that has had no result for a while is almost always waiting
        # for the user to approve it in the app.
        if waiting_tool and quiet > 25 and not warned:
            warned = True
            voice_out.say_verbatim("Claude está esperando que apruebes un permiso en la "
                                   "app de Claude.", "JARVIS")
    if not last_text:
        last_text = "Claude terminó, pero no dejó un mensaje."
    if player:
        try:
            player.write_log(f"Claude: {last_text[:200]}")
        except Exception:
            pass
    voice_out.say_verbatim(last_text, "Claude")


def run(parameters: dict, player=None, session_memory=None) -> str:
    said = str(parameters.get("text", "")).strip()
    if not said:
        return "Ask the user in one short sentence what they want."
    msg = _PREFIX + said
    err = _send(msg)
    if err:
        return f"Tell the user briefly: {err}"
    if player:
        try:
            player.write_log(f"JARVIS → Claude: {said[:120]}")
        except Exception:
            pass
    threading.Thread(target=_wait_reply, args=(msg, player), daemon=True,
                     name="claude-brain-wait").start()
    return ("Sent to Claude, who is working on it. Say only 'Un momento' (or nothing), "
            "do not answer the request yourself. Claude's answer will arrive as a "
            "[RESPUESTA DE CLAUDE] message for you to read aloud.")
