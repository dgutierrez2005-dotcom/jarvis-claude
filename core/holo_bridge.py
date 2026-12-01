"""
holo_bridge — feeds the holographic web interface (Mark LVIII) with JARVIS's
live state.

A tiny stdlib HTTP server bound to 127.0.0.1 only:
  GET  /          the interface page (Jarvis/interfaz/jarvis-hud.html)
  GET  /events    Server-Sent Events: state, audio level, speech, tools, memory, stats
  GET  /memory    long-term memory as JSON
  POST /cmd       type a command to JARVIS (needs the per-run token)

Every endpoint except / requires a random token that is only embedded in the
served page, so other websites open in the browser cannot read the stream or
send commands to JARVIS.
"""
from __future__ import annotations

import ctypes
import json
import queue
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

PORT = 8770
_BASE = Path(__file__).resolve().parent.parent            # Mark-LVII
_PAGE = _BASE / "web" / "jarvis-hud.html"
_MEMORY = _BASE / "memory" / "long_term.json"
TOKEN = secrets.token_urlsafe(24)

_clients: list[queue.Queue] = []
_lock = threading.Lock()
_level = 0.0
_mode = "idle"
_ui = None
_asst = "JARVIS"
_started = False
_say = {"text": "", "who": "", "t": 0.0}


def snapshot() -> dict:
    """Thread-safe read of the live state, for the floating orb."""
    return {"mode": _mode, "level": _level, "say": _say["text"],
            "who": _say["who"], "say_t": _say["t"]}


def _note_say(who: str, text: str) -> None:
    _say.update(text=text, who=who, t=time.time())

_STATE_MAP = {"LISTENING": "idle", "SPEAKING": "speak", "THINKING": "think",
              "SLEEPING": "sleep"}


# ── event fan-out ────────────────────────────────────────────────────────────
def emit(kind: str, **data) -> None:
    if not _started:
        return
    msg = json.dumps({"t": kind, **data}, ensure_ascii=False)
    with _lock:
        for q in list(_clients):
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass


def tool_started(name: str, args: dict | None = None) -> None:
    emit("tool", name=name, status="run")


def tool_finished(name: str, result: str = "") -> None:
    bad = isinstance(result, str) and ("failed" in result.lower() or "error" in result.lower())
    emit("tool", name=name, status="err" if bad else "ok")


def memory_saved(category: str, key: str, value: str) -> None:
    emit("mem", cat=category, key=key, value=value)


# ── wrapping the Qt UI so nothing else in main.py has to change ──────────────
def attach(ui, assistant_name: str = "JARVIS") -> None:
    global _ui, _asst
    _ui, _asst = ui, assistant_name or "JARVIS"

    orig_state, orig_log, orig_lvl = ui.set_state, ui.write_log, ui.set_audio_level

    def set_state(state, *a, **k):
        global _mode
        _mode = _STATE_MAP.get(str(state).upper(), "idle")
        emit("state", mode=_mode)
        return orig_state(state, *a, **k)

    def write_log(text, *a, **k):
        s = str(text)
        if s.startswith("You:"):
            _note_say("user", s[4:].strip())
            emit("say", who="user", text=s[4:].strip())
        elif s.startswith(f"{_asst}:"):
            _note_say("jarvis", s[len(_asst) + 1:].strip())
            emit("say", who="jarvis", text=s[len(_asst) + 1:].strip())
        else:
            emit("log", text=s[:300])
        return orig_log(text, *a, **k)

    def set_audio_level(level, *a, **k):
        global _level
        if not _started:
            _level = max(_level * 0.6, min(1.0, float(level or 0)))
        try:
            _level = max(_level, min(1.0, float(level)))
        except Exception:
            pass
        return orig_lvl(level, *a, **k)

    ui.set_state, ui.write_log, ui.set_audio_level = set_state, write_log, set_audio_level

    # Irreversible actions (shutdown, restart, wifi) wait for a button press.
    # Mirror that gate in the holographic UI; the classic banner still works too.
    orig_show, orig_hide = ui.show_confirm, ui.hide_confirm

    def show_confirm(title, detail, *a, **k):
        emit("confirm", title=str(title)[:120], detail=str(detail)[:300])
        return orig_show(title, detail, *a, **k)

    def hide_confirm(*a, **k):
        emit("confirm_done")
        return orig_hide(*a, **k)

    ui.show_confirm, ui.hide_confirm = show_confirm, hide_confirm


# ── background feeds ─────────────────────────────────────────────────────────
def _level_loop() -> None:
    global _level
    last = -1.0
    while True:
        time.sleep(1 / 15)
        v = round(_level, 3)
        if abs(v - last) > 0.01:
            emit("lvl", v=v)
            last = v
        _level *= 0.55          # decay between audio chunks


def _foreground_title() -> str:
    try:
        u = ctypes.windll.user32
        h = u.GetForegroundWindow()
        n = u.GetWindowTextLengthW(h)
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, buf, n + 1)
        return buf.value[:80]
    except Exception:
        return ""


def _stats_loop() -> None:
    import psutil
    psutil.cpu_percent(None)
    net0 = psutil.net_io_counters()
    t0 = time.time()
    while True:
        time.sleep(1.5)
        try:
            net1, t1 = psutil.net_io_counters(), time.time()
            rate = ((net1.bytes_recv - net0.bytes_recv) + (net1.bytes_sent - net0.bytes_sent)) / max(0.1, t1 - t0)
            net0, t0 = net1, t1
            bat = psutil.sensors_battery()
            try:
                from core import screen_watch
                watch = screen_watch.enabled()
            except Exception:
                watch = False
            try:
                from memory.config_manager import get_voice
                voice = get_voice()
            except Exception:
                voice = ""
            emit("stats", cpu=psutil.cpu_percent(None), ram=psutil.virtual_memory().percent,
                 net=round(rate / 1e6, 2), bat=(round(bat.percent) if bat else None),
                 plugged=(bool(bat.power_plugged) if bat else None),
                 fg=_foreground_title(), watch=watch, voice=voice, mode=_mode)
        except Exception:
            pass


# ── HTTP ─────────────────────────────────────────────────────────────────────
class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):          # keep the console quiet
        pass

    def _authed(self) -> bool:
        q = parse_qs(urlparse(self.path).query)
        tok = (q.get("k") or [""])[0] or self.headers.get("X-Holo-Token", "")
        return secrets.compare_digest(tok, TOKEN)

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            try:
                inner = _PAGE.read_text(encoding="utf-8")
            except Exception as e:
                return self._send(500, f"No encuentro la interfaz: {e}".encode(), "text/plain; charset=utf-8")
            html = ("<!doctype html><html lang=\"es\"><head><meta charset=\"utf-8\">"
                    "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1,viewport-fit=cover\">"
                    f"<script>window.HOLO={{token:{json.dumps(TOKEN)}}};</script>"
                    "<style>html,body{margin:0}</style></head><body>" + inner + "</body></html>")
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if not self._authed():
            return self._send(403, b"forbidden", "text/plain")
        if path == "/memory":
            try:
                data = _MEMORY.read_text(encoding="utf-8")
            except Exception:
                data = "{}"
            return self._send(200, data.encode("utf-8"), "application/json; charset=utf-8")
        if path == "/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            q: queue.Queue = queue.Queue(maxsize=400)
            with _lock:
                _clients.append(q)
            try:
                self.wfile.write(f"data: {json.dumps({'t': 'state', 'mode': _mode})}\n\n".encode())
                self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=15)
                        self.wfile.write(f"data: {msg}\n\n".encode("utf-8"))
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
            except Exception:
                pass
            finally:
                with _lock:
                    if q in _clients:
                        _clients.remove(q)
            return
        self._send(404, b"not found", "text/plain")

    def do_POST(self):
        path = urlparse(self.path).path
        if not self._authed():
            return self._send(403, b"forbidden", "text/plain")
        if path == "/confirm":
            try:
                n = min(int(self.headers.get("Content-Length", "0")), 200)
                ok = bool(json.loads(self.rfile.read(n).decode("utf-8")).get("accept"))
                from core import confirm
                threading.Thread(target=confirm.resolve, args=(ok,), daemon=True).start()
                if _ui is not None:
                    _ui.hide_confirm()
                return self._send(200, b'{"ok":true}', "application/json")
            except Exception:
                return self._send(400, b'{"ok":false}', "application/json")
        if path != "/cmd":
            return self._send(404, b"not found", "text/plain")
        try:
            n = min(int(self.headers.get("Content-Length", "0")), 4000)
            text = json.loads(self.rfile.read(n).decode("utf-8")).get("text", "").strip()
        except Exception:
            text = ""
        if text and _ui is not None and getattr(_ui, "on_text_command", None):
            threading.Thread(target=_ui.on_text_command, args=(text,), daemon=True).start()
            emit("say", who="user", text=text)
            return self._send(200, b'{"ok":true}', "application/json")
        self._send(400, b'{"ok":false}', "application/json")


def already_running() -> bool:
    """True if a JARVIS holographic server is already answering on this PC."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=1.5) as r:
            return b"JARVIS" in r.read(3000)
    except Exception:
        return False


def _focus_existing() -> bool:
    """Bring an already-open panel window to the front instead of opening another."""
    try:
        from ctypes import wintypes
        u = ctypes.windll.user32
        found = []
        proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def visit(h, _):
            n = u.GetWindowTextLengthW(h)
            if n and u.IsWindowVisible(h):
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(h, b, n + 1)
                if b.value.startswith("JARVIS Mark LVIII"):
                    found.append(h)
            return True

        u.EnumWindows(proto(visit), 0)
        if not found:
            return False
        h = found[0]
        if u.IsIconic(h):
            u.ShowWindow(h, 9)
        u.keybd_event(0x12, 0, 0, 0); u.keybd_event(0x12, 0, 2, 0)
        u.SetForegroundWindow(h)
        return True
    except Exception:
        return False


def open_window() -> None:
    if not _focus_existing():
        _open_window()


def _open_window() -> None:
    url = f"http://127.0.0.1:{PORT}/"
    for exe in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if Path(exe).exists():
            subprocess.Popen([exe, f"--app={url}", "--window-size=1400,860",
                              "--autoplay-policy=no-user-gesture-required"])
            return
    import webbrowser
    webbrowser.open(url)


def start(open_window: bool = True) -> None:
    """Start the server (once) and optionally open the interface window."""
    global _started
    if _started:
        return
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), _Handler)
    except OSError as e:
        print(f"[Holo] ⚠️  Port {PORT} busy, holographic UI off: {e}")
        return
    srv.daemon_threads = True
    _started = True
    threading.Thread(target=srv.serve_forever, daemon=True, name="holo-http").start()
    threading.Thread(target=_level_loop, daemon=True, name="holo-level").start()
    threading.Thread(target=_stats_loop, daemon=True, name="holo-stats").start()
    print(f"[Holo] 🌐 Interfaz holográfica en http://127.0.0.1:{PORT}/")
    if open_window:
        open_window_ = globals()["open_window"]; open_window_()
