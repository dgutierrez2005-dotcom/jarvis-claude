"""
ask_claude — hand a task to Claude Code, with all of the user's Claude skills
(HyperFrames, humanizer-es, ...) and claude.ai connectors (Firecrawl, Exa,
Canva, Figma, ...).

Runs the official `claude` CLI headless (`claude -p`) on the user's own
subscription. Permission mode stays at the default, so anything that would
need an approval (deleting, running commands, editing files outside the
workspace) is refused instead of happening silently: a misheard voice command
cannot do damage through this plugin.

The full answer is saved to Jarvis/workspace/ultima_respuesta_claude.md; a
short version is spoken.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import uuid
from datetime import datetime
from pathlib import Path

PLUGIN = {
    "name": "ask_claude",
    "description": (
        "YOUR DEFAULT BRAIN. Use this for every question, explanation, research, "
        "web search, writing, homework, engineering or code problem, plan or idea — "
        "anything that is not a quick action on this PC. "
        "Send a task to Claude (Anthropic's Claude Code), a much stronger AI with "
        "extra skills and connectors: deep web research (Firecrawl, Exa), making "
        "videos with HyperFrames, humanizing texts in Spanish (humanizer-es), "
        "designs in Canva/Figma, long documents, solving engineering or programming "
        "problems step by step. Use when the user says 'pregúntale a Claude', "
        "'dile a Claude que...', 'usa Claude para...' (speech recognition often "
        "writes Claude as 'Cloud', 'Clod' or 'Clau' — treat them all as Claude), or "
        "when a request is too hard for you. Runs in the background and the answer "
        "is read back. Pass the user's request in full in Spanish as `task`."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "task": {"type": "STRING", "description": "The complete request for Claude, in the user's words."},
        },
        "required": ["task"],
    },
    "behavior": "NON_BLOCKING",
    "tier": "core",
    "brief": "Delegate a hard task to Claude Code (skills + connectors).",
}

_ROOT = Path(__file__).resolve().parent.parent             # the JARVIS folder
_WORK = _ROOT / "workspace"
_OUT = _WORK / "ultima_respuesta_claude.md"
_HISTORY = _WORK / "conversacion_con_claude.md"
_SID_FILE = _WORK / ".claude_session_id"
_ERR_LOG = _WORK / "errores_claude.log"
_TIMEOUT_S = 420
_SPEAK_CHARS = 900
_LOCK = threading.Lock()


def _session_id() -> str | None:
    try:
        sid = _SID_FILE.read_text(encoding="utf-8").strip()
        return sid or None
    except Exception:
        return None


def _new_session_id() -> str:
    return str(uuid.uuid4())


def _save_session_id(sid: str | None) -> None:
    if sid:
        try:
            _SID_FILE.write_text(sid, encoding="utf-8")
        except Exception:
            pass


def _latest_session_id() -> str | None:
    """Id of the newest Claude Code conversation kept for the workspace folder."""
    proj = Path.home() / ".claude" / "projects"
    key = "".join(c if c.isalnum() else "-" for c in str(_WORK))
    files = sorted((proj / key).glob("*.jsonl"), key=lambda p: p.stat().st_mtime) \
        if (proj / key).exists() else []
    return files[-1].stem if files else None


def _log_error(cmd, proc) -> None:
    try:
        flag = next((a for a in cmd if a in ("--resume", "--continue", "--session-id")), "")
        with _ERR_LOG.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {flag} rc={proc.returncode} "
                    f"out={len(proc.stdout or '')} err={(proc.stderr or '').strip()[:400]}\n")
    except Exception:
        pass

_SYSTEM_TMPL = (
    "Te llama JARVIS, el asistente de voz de {u}, con un pedido dictado por voz. "
    "Responde en español, claro y breve: tu respuesta se leerá en voz alta, así que "
    "empieza con un resumen de 2 o 3 frases, sin tablas ni markdown pesado. "
    "Si generas archivos, guárdalos en la carpeta de trabajo actual y di su nombre. "
    "No borres archivos, no envíes mensajes ni cambies ajustes del sistema: si el "
    "pedido lo requiere, explica qué haría falta y que {u} lo confirme en Claude. "
    "Puedes buscar en internet para responder con datos actuales. "
    "Si {u} te cuenta algo de sí mismo que valga la pena recordar (gustos, fechas, "
    "proyectos, personas), agrega al final una línea por dato con el formato exacto "
    "RECORDAR: categoria | clave | valor   (categoria = identity, preferences, "
    "projects, relationships, wishes o notes). Esas líneas no se leen en voz alta."
)

# Read-only tools Claude may use without asking (web research and reading files).
# Anything that writes, deletes or runs commands still needs the user's approval in
# Claude itself, so it is refused here instead of happening silently.
_ALLOWED = "WebSearch,WebFetch,Read,Glob,Grep"


def _user() -> str:
    try:
        from memory.config_manager import get_user_name
        return get_user_name() or "su usuario"
    except Exception:
        return "su usuario"


def _system() -> str:
    return _SYSTEM_TMPL.replace("{u}", _user())


_MEMORY = _ROOT / "memory" / "long_term.json"


def _memory_context(limit: int = 2500) -> str:
    """What JARVIS has learned about the user, so Claude shares the same context."""
    try:
        import json
        data = json.loads(_MEMORY.read_text(encoding="utf-8"))
    except Exception:
        return ""
    lines = []
    for cat, items in data.items():
        if isinstance(items, dict):
            for key, entry in items.items():
                val = entry.get("value") if isinstance(entry, dict) else entry
                if val:
                    lines.append(f"- {cat}/{key}: {val}")
    text = "\n".join(lines)[:limit]
    return f"\n\nLo que JARVIS sabe de {_user()}:\n{text}" if text else ""


_CATS = {"identity", "preferences", "projects", "relationships", "wishes", "notes"}


def _absorb_memories(out: str) -> str:
    """Save Claude's RECORDAR lines into JARVIS's memory and strip them out."""
    keep, facts = [], {}
    for line in out.splitlines():
        if line.strip().upper().startswith("RECORDAR:"):
            parts = [p.strip() for p in line.split(":", 1)[1].split("|")]
            if len(parts) == 3 and parts[0].lower() in _CATS and parts[1] and parts[2]:
                facts.setdefault(parts[0].lower(), {})[parts[1][:60]] = {"value": parts[2][:500]}
            continue
        keep.append(line)
    if facts:
        try:
            import sys
            sys.path.insert(0, str(_ROOT))
            from memory.memory_manager import update_memory
            update_memory(facts)
            try:
                from core import holo_bridge
                for c, kv in facts.items():
                    for k, v in kv.items():
                        holo_bridge.memory_saved(c, k, v["value"])
            except Exception:
                pass
        except Exception as e:
            print(f"[ask_claude] memory: {e!r}")
    return "\n".join(keep).strip()


def _find_claude() -> str | None:
    found = shutil.which("claude")
    if found:
        return found
    cand = Path(os.environ.get("APPDATA", "")) / "npm" / "claude.cmd"
    return str(cand) if cand.exists() else None


def run(parameters: dict, player=None, session_memory=None) -> str:
    task = str(parameters.get("task", "")).strip()
    if not task:
        return "¿Qué quieres que le pida a Claude?"
    exe = _find_claude()
    if not exe:
        return "No encuentro Claude Code instalado. Instálalo con npm install -g @anthropic-ai/claude-code."

    _WORK.mkdir(parents=True, exist_ok=True)
    log = (lambda m: player.write_log(f"JARVIS: {m}")) if player else (lambda m: None)
    log("Le paso el pedido a Claude…")

    base = [exe, "-p", task, "--output-format", "text", "--allowedTools", _ALLOWED,
            "--append-system-prompt", _system() + _memory_context()]
    # One fixed conversation with Claude (its id is saved in workspace), so Claude
    # remembers every earlier request. --continue alone sometimes started a fresh
    # chat and Claude forgot what JARVIS had just asked, which made JARVIS loop.
    # Calls are serialised: two at once would fork the conversation.
    with _LOCK:
        sid = _session_id()
        attempts = ([base + ["--resume", sid]] if sid else []) + \
                   [base + ["--continue"], base + ["--session-id", _new_session_id()]]
        try:
            proc = None
            for cmd in attempts:
                proc = subprocess.run(
                    cmd, cwd=_WORK, capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=_TIMEOUT_S,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if proc.returncode == 0 and (proc.stdout or "").strip():
                    if "--session-id" in cmd:
                        _save_session_id(cmd[cmd.index("--session-id") + 1])
                    elif "--continue" in cmd:
                        _save_session_id(_latest_session_id())
                    break
                _log_error(cmd, proc)
        except subprocess.TimeoutExpired:
            return "Claude tardó demasiado en responder. Prueba con un pedido más corto."
        except Exception as e:
            return f"No pude hablar con Claude: {e}"

    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    low = (out + " " + err).lower()
    if "login" in low and ("not logged" in low or "please run" in low or "/login" in low):
        return ("Claude Code todavía no tiene tu sesión iniciada. Abre PowerShell, escribe "
                "claude auth login y entra con tu cuenta. Después vuelve a pedírmelo.")
    if proc.returncode != 0 and not out:
        return f"Claude devolvió un error: {(err or 'sin detalle')[:300]}"

    out = _absorb_memories(out)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    entry = f"# Pedido ({stamp})\n\n{task}\n\n# Respuesta de Claude\n\n{out}\n"
    try:
        _OUT.write_text(entry, encoding="utf-8")
        # Full, readable history of everything JARVIS and Claude said to each other.
        with _HISTORY.open("a", encoding="utf-8") as f:
            f.write(entry.replace("# ", "## ") + "\n---\n\n")
    except Exception:
        pass

    spoken = out if len(out) <= _SPEAK_CHARS else out[:_SPEAK_CHARS].rsplit(" ", 1)[0] + "…"
    if len(out) > _SPEAK_CHARS:
        spoken += " La respuesta completa está en la carpeta Jarvis, workspace."
    return spoken or "Claude terminó, pero no devolvió texto."
