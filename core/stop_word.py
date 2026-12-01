"""
stop_word — say "detente" / "detener" / "stop" / "cállate" / "silencio" /
"basta" while JARVIS is talking and it stops at once, like the STOP button.

While JARVIS speaks the microphone is not streamed to Gemini (so it cannot hear
itself), which also meant it could not hear "stop". This listener runs fully
offline with Vosk and a tiny grammar of only these words, so it is cheap on an
i3 and cannot be triggered by ordinary conversation. "para" is left out on
purpose: JARVIS says it constantly and its own echo would cut it off.
"""
from __future__ import annotations

import json
import queue
import threading
from pathlib import Path
from typing import Callable

# Tested against Spanish speech: these five were recognised with full confidence
# and never fired on ordinary phrases. "stop" alone sounds like "estás", so it
# only counts on a final result at full confidence.
STOP_WORDS = ["detente", "detener", "cállate", "silencio", "basta", "stop"]
_STRICT = {"stop"}
_MODEL_DIR = Path(__file__).resolve().parent.parent / "config" / "vosk-model-small-es-0.42"


class StopListener:
    def __init__(self, on_stop: Callable[[], None], sample_rate: int = 16000,
                 gate: Callable[[], bool] | None = None):
        self._on_stop = on_stop
        # gate() says whether the user's own voice was heard just now; a stop
        # word recognised while only our echo was playing is ignored.
        self._gate = gate
        self._rate = sample_rate
        self._q: queue.Queue = queue.Queue(maxsize=200)
        self._reset = threading.Event()
        self.ok = False
        try:
            import vosk
            vosk.SetLogLevel(-1)
            if not _MODEL_DIR.exists():
                print(f"[Stop] ⚠️  Missing Vosk model at {_MODEL_DIR}")
                return
            self._model = vosk.Model(str(_MODEL_DIR))
            self._grammar = json.dumps(STOP_WORDS + ["[unk]"], ensure_ascii=False)
            self._vosk = vosk
            self.ok = True
            threading.Thread(target=self._run, daemon=True, name="stop-word").start()
            print("[Stop] 🛑 Voice stop ready (di 'detente' mientras habla)")
        except Exception as e:
            print(f"[Stop] ⚠️  Voice stop unavailable: {e!r}")

    def feed(self, frames) -> None:
        """Non-blocking: hand mic frames (int16 numpy) to the listener thread."""
        if self.ok:
            try:
                self._q.put_nowait(frames.tobytes())
            except queue.Full:
                pass

    def reset(self) -> None:
        """Forget partial speech (call when JARVIS starts a new answer)."""
        self._reset.set()

    def _new(self):
        r = self._vosk.KaldiRecognizer(self._model, self._rate, self._grammar)
        r.SetWords(True)
        return r

    @staticmethod
    def _hit_partial(text: str) -> bool:
        return any(w in STOP_WORDS and w not in _STRICT for w in text.lower().split())

    @staticmethod
    def _hit_final(res: dict) -> bool:
        for w in res.get("result", []):
            word, conf = w.get("word", ""), float(w.get("conf", 0))
            if word in STOP_WORDS and conf >= (0.99 if word in _STRICT else 0.9):
                return True
        return False

    def _run(self) -> None:
        rec = self._new()
        while True:
            data = self._q.get()
            if self._reset.is_set():
                self._reset.clear()
                rec = self._new()
            try:
                if rec.AcceptWaveform(data):
                    res = json.loads(rec.Result())
                    text, hit = res.get("text", ""), self._hit_final(res)
                else:
                    text = json.loads(rec.PartialResult()).get("partial", "")
                    hit = False   # partials misfire on ordinary speech; finals only
            except Exception:
                continue
            if text and hit and self._gate is not None and not self._gate():
                print(f"[Stop] (ignorado: '{text}' sonó como eco)")
                rec = self._new()
                continue
            if text and hit:
                print(f"[Stop] 🛑 '{text}' → stop")
                rec = self._new()
                try:
                    self._on_stop()
                except Exception as e:
                    print(f"[Stop] ⚠️  {e!r}")
