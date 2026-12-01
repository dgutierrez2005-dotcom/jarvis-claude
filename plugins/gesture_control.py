"""
gesture_control — control the PC with your hands through the webcam.

Say "activa el control por gestos" / "desactiva el control por gestos".
Runs in a background thread; only one camera loop at a time. Nothing is
recorded or sent anywhere: frames are processed in memory and discarded.

Gestures (hold the pose ~0.5 s unless noted):
  ☝  Index finger only ........ moves the mouse cursor (air mouse)
  🤏 Pinch thumb + index ....... left click (while pointing)
  ✌  Index + middle (V) ....... scroll: move hand up / down
  🖐  Open palm ................ play / pause media
  👍 Thumb up .................. volume up
  👎 Thumb down ................ volume down
  👋 Fast swipe left / right ... previous / next (arrow keys: slides, photos)
  ✊ Fist held 2 s ............. turn gesture control off

A small preview window shows what the camera sees; press Q in it to stop.
"""
from __future__ import annotations

import math
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path

PLUGIN = {
    "name": "gesture_control",
    "description": (
        "Turn hand-gesture control of the computer on or off using the webcam "
        "(air mouse with pinch to click, open palm = play/pause, thumb up/down = "
        "volume, swipe = next/previous, V sign = scroll, fist = stop). Use when "
        "the user says things like 'activa el control por gestos', 'quiero "
        "controlar con las manos', 'apaga los gestos', or asks whether gestures "
        "are on. Do NOT use for counting push-ups or for describing the camera image."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "'start' to turn gestures on, 'stop' to turn them off, 'status' to ask.",
            },
            "preview": {
                "type": "BOOLEAN",
                "description": "Show the small camera preview window (default true).",
            },
        },
        "required": ["action"],
    },
    "behavior": "NON_BLOCKING",
    "tier": "extra",
    "brief": "Webcam hand-gesture control on/off.",
}

_MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
              "hand_landmarker/float16/1/hand_landmarker.task")
_MODEL_PATH = Path(__file__).resolve().parent.parent / "config" / "hand_landmarker.task"

_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()
_last_error = ""


# ── hand geometry ─────────────────────────────────────────────────────────────
def _fingers_up(lm, handed: str) -> list[bool]:
    """[thumb, index, middle, ring, pinky] extended? lm = 21 (x, y) in 0..1."""
    tips, pips = (8, 12, 16, 20), (6, 10, 14, 18)
    up = [lm[t][1] < lm[p][1] - 0.02 for t, p in zip(tips, pips)]
    # thumb: compare x against the IP joint, mirrored per hand
    if handed == "Right":
        thumb = lm[4][0] < lm[3][0] - 0.02
    else:
        thumb = lm[4][0] > lm[3][0] + 0.02
    return [thumb] + up


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _classify(lm, handed: str) -> str:
    f = _fingers_up(lm, handed)
    palm = _dist(lm[0], lm[9]) or 1e-6
    pinch = _dist(lm[4], lm[8]) / palm < 0.35
    others_down = not any(f[2:])
    if f[1] and others_down and pinch:
        return "pinch"
    if f[1] and others_down and not f[2]:
        return "point"
    if f[1] and f[2] and not f[3] and not f[4]:
        return "vee"
    if all(f[1:]) and f[0]:
        return "palm"
    if not any(f[1:]):
        # thumb direction decides thumb-up / down / fist
        dy = lm[4][1] - lm[2][1]
        if dy < -0.12 * palm * 3:
            return "thumb_up"
        if dy > 0.12 * palm * 3:
            return "thumb_down"
        return "fist"
    return "none"


# ── detector (new Tasks API first, legacy solutions as fallback) ──────────────
class _Detector:
    def __init__(self):
        import mediapipe as mp
        self.mp = mp
        self.kind = None
        try:
            from mediapipe.tasks import python as mpt
            from mediapipe.tasks.python import vision
            if not _MODEL_PATH.exists():
                _MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
                urllib.request.urlretrieve(_MODEL_URL, _MODEL_PATH)
            opts = vision.HandLandmarkerOptions(
                base_options=mpt.BaseOptions(model_asset_path=str(_MODEL_PATH)),
                running_mode=vision.RunningMode.VIDEO,
                num_hands=1, min_hand_detection_confidence=0.6,
                min_tracking_confidence=0.5)
            self.det = vision.HandLandmarker.create_from_options(opts)
            self.kind = "tasks"
        except Exception:
            self.det = mp.solutions.hands.Hands(
                max_num_hands=1, model_complexity=0,
                min_detection_confidence=0.6, min_tracking_confidence=0.5)
            self.kind = "solutions"

    def detect(self, rgb, ts_ms: int):
        """-> (landmarks [(x,y)]*21, handedness) or (None, None)"""
        if self.kind == "tasks":
            img = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
            r = self.det.detect_for_video(img, ts_ms)
            if not r.hand_landmarks:
                return None, None
            lm = [(p.x, p.y) for p in r.hand_landmarks[0]]
            handed = r.handedness[0][0].category_name if r.handedness else "Right"
            return lm, handed
        r = self.det.process(rgb)
        if not r.multi_hand_landmarks:
            return None, None
        lm = [(p.x, p.y) for p in r.multi_hand_landmarks[0].landmark]
        handed = r.multi_handedness[0].classification[0].label if r.multi_handedness else "Right"
        return lm, handed

    def close(self):
        try:
            self.det.close()
        except Exception:
            pass


# ── the loop ──────────────────────────────────────────────────────────────────
def _loop(preview: bool, player):
    global _last_error
    import cv2
    import pyautogui

    pyautogui.PAUSE = 0
    sw, sh = pyautogui.size()
    say = (lambda m: player.write_log(f"JARVIS: {m}")) if player else (lambda m: None)

    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    if not cap.isOpened():
        cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        _last_error = "no pude abrir la cámara web"
        say("Gestos: " + _last_error)
        return
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    try:
        det = _Detector()
    except Exception as e:
        _last_error = f"no pude cargar el detector de manos ({e})"
        say("Gestos: " + _last_error)
        cap.release()
        return

    say("Control por gestos activo. Puño 2 segundos o Q para salir.")
    held_name, held_since, fired = "none", 0.0, False
    cooldown_until = 0.0
    sx = sy = None                     # smoothed cursor
    xs = deque(maxlen=8)               # wrist x history for swipes
    scroll_y = None
    was_pinch = False
    t0 = time.time()
    frame_gap = 1 / 15                 # ~15 fps is plenty and saves CPU

    try:
        while not _stop.is_set():
            tick = time.time()
            ok, frame = cap.read()
            if not ok:
                time.sleep(0.05)
                continue
            frame = cv2.flip(frame, 1)                 # mirror: feels natural
            small = cv2.resize(frame, (320, 240))
            rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
            lm, handed = det.detect(rgb, int((tick - t0) * 1000))
            now = time.time()
            label = "sin mano"

            if lm:
                g = _classify(lm, handed or "Right")
                label = g
                # hold timer
                if g != held_name:
                    held_name, held_since, fired = g, now, False
                held = now - held_since

                # air mouse: map the central 60% of the frame to the screen
                if g in ("point", "pinch"):
                    x, y = lm[8]
                    tx = min(max((x - 0.2) / 0.6, 0), 1) * (sw - 3) + 1
                    ty = min(max((y - 0.2) / 0.6, 0), 1) * (sh - 3) + 1
                    sx = tx if sx is None else sx + (tx - sx) * 0.35
                    sy = ty if sy is None else sy + (ty - sy) * 0.35
                    pyautogui.moveTo(sx, sy)
                    if g == "pinch" and not was_pinch and now > cooldown_until:
                        pyautogui.click()
                        cooldown_until = now + 0.4
                    was_pinch = g == "pinch"
                else:
                    was_pinch = False

                # scroll with the V sign
                if g == "vee":
                    y = lm[9][1]
                    if scroll_y is not None:
                        d = (scroll_y - y) * 2500
                        if abs(d) > 15:
                            pyautogui.scroll(int(d))
                    scroll_y = y
                else:
                    scroll_y = None

                # swipe (open palm moving fast sideways)
                xs.append((now, lm[0][0]))
                if g == "palm" and len(xs) >= 4 and now > cooldown_until:
                    dt = xs[-1][0] - xs[0][0]
                    dx = xs[-1][1] - xs[0][1]
                    if dt < 0.5 and abs(dx) > 0.25:
                        pyautogui.press("right" if dx > 0 else "left")
                        cooldown_until, fired = now + 0.8, True
                        xs.clear()
                        label = "deslizar " + ("→" if dx > 0 else "←")

                # held poses
                if not fired and now > cooldown_until:
                    if g == "palm" and held > 0.6:
                        pyautogui.press("playpause"); fired = True
                        cooldown_until = now + 1.0
                    elif g == "thumb_up" and held > 0.4:
                        pyautogui.press("volumeup"); held_since = now   # repeat while held
                        cooldown_until = now + 0.25
                    elif g == "thumb_down" and held > 0.4:
                        pyautogui.press("volumedown"); held_since = now
                        cooldown_until = now + 0.25
                    elif g == "fist" and held > 2.0:
                        say("Control por gestos desactivado.")
                        break
            else:
                held_name, was_pinch, scroll_y = "none", False, None
                xs.clear()

            if preview:
                view = frame.copy()
                if lm:
                    h, w = view.shape[:2]
                    for (x, y) in lm:
                        cv2.circle(view, (int(x * w), int(y * h)), 3, (0, 220, 255), -1)
                cv2.rectangle(view, (0, 0), (view.shape[1], 30), (20, 20, 20), -1)
                cv2.putText(view, f"Gesto: {label}   (Q = salir)", (8, 21),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 220, 255), 2)
                cv2.imshow("JARVIS - gestos", cv2.resize(view, (480, 360)))
                if (cv2.waitKey(1) & 0xFF) in (ord("q"), ord("Q")):
                    break

            spent = time.time() - tick
            if spent < frame_gap:
                time.sleep(frame_gap - spent)
    except Exception as e:  # never take the app down
        _last_error = str(e)
        say(f"Gestos: error {e}")
    finally:
        cap.release()
        det.close()
        if preview:
            try:
                cv2.destroyWindow("JARVIS - gestos")
                cv2.waitKey(1)
            except Exception:
                pass


def _running() -> bool:
    return _thread is not None and _thread.is_alive()


def run(parameters: dict, player=None, session_memory=None) -> str:
    global _thread, _last_error
    action = str(parameters.get("action", "start")).strip().lower()
    preview = parameters.get("preview", True)
    preview = True if preview is None else bool(preview)
    try:
        with _lock:
            if action in ("stop", "off", "apagar", "desactivar"):
                if not _running():
                    return "El control por gestos ya estaba apagado."
                _stop.set()
                _thread.join(timeout=3)
                return "Listo, apagué el control por gestos."
            if action == "status":
                return ("El control por gestos está activo." if _running()
                        else "El control por gestos está apagado."
                        + (f" Último error: {_last_error}." if _last_error else ""))
            if _running():
                return "El control por gestos ya está activo."
            try:
                import cv2  # noqa: F401
                import mediapipe  # noqa: F401
            except ImportError as e:
                return f"Me falta una librería para los gestos ({e.name}). Instala mediapipe y opencv-python."
            _stop.clear()
            _last_error = ""
            _thread = threading.Thread(target=_loop, args=(preview, player),
                                       name="gesture_control", daemon=True)
            _thread.start()
        return ("Control por gestos activado. Índice para mover el mouse, pellizco para clic, "
                "palma para pausar, pulgar arriba o abajo para el volumen, y puño dos segundos para salir.")
    except Exception as e:
        return f"No pude manejar el control por gestos: {e}"
