"""
HoloOrb — JARVIS as a floating hologram.

A small transparent, frameless, always-on-top window with the reactor core.
It reacts live to JARVIS's state (waiting / listening / thinking / speaking)
and to the real audio level, shows the last thing said as a subtitle, and can be
dragged anywhere. Its position is remembered.

  drag ............ move it
  double-click .... open the full holographic panel
  right-click ..... menu (panel, classic window, hide subtitles, quit)
  mouse wheel ..... make it bigger / smaller
"""
from __future__ import annotations

import math
import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (QColor, QFont, QPainter, QPainterPath, QPen,
                         QRadialGradient, QAction)
from PyQt6.QtWidgets import QApplication, QMenu, QWidget

HOLO = QColor(92, 225, 255)
EMBER = QColor(255, 179, 71)
INK = QColor(217, 246, 255)

LABELS = {"idle": "EN ESPERA", "listen": "ESCUCHANDO", "think": "PENSANDO",
          "speak": "HABLANDO", "sleep": "DORMIDO"}


def _c(col: QColor, a: float) -> QColor:
    c = QColor(col)
    c.setAlphaF(max(0.0, min(1.0, a)))
    return c


class HoloOrb(QWidget):
    def __init__(self, bridge, on_quit=None, on_show_classic=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("JARVIS")
        self._bridge = bridge
        self._on_quit = on_quit
        self._on_show_classic = on_show_classic
        self._t0 = time.monotonic()
        self._energy = 0.0
        self._think = 0.0
        self._mic_hold = 0.0
        self._last = time.monotonic()
        self._drag = None
        self._subs = True
        self._sub_text = ""
        self._sub_who = ""
        self._sub_t = 0.0

        from memory.config_manager import load_api_keys
        cfg = load_api_keys()
        self._size = int(cfg.get("orb_size", 240))
        self._subs = bool(cfg.get("orb_subtitles", True))
        self._apply_size()
        pos = cfg.get("orb_pos")
        scr = QApplication.primaryScreen().availableGeometry()
        if isinstance(pos, list) and len(pos) == 2:
            x, y = int(pos[0]), int(pos[1])
            x = min(max(scr.left(), x), scr.right() - self.width())
            y = min(max(scr.top(), y), scr.bottom() - self.height())
        else:
            x, y = scr.right() - self.width() - 24, scr.bottom() - self.height() - 24
        self.move(x, y)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(33)

    # ── geometry ────────────────────────────────────────────────────────────
    def _apply_size(self):
        s = self._size
        self.setFixedSize(int(s * 1.9), int(s * 1.45))

    def _save(self, **kv):
        try:
            from memory.config_manager import update_config
            update_config(**kv)
        except Exception:
            pass

    # ── input ───────────────────────────────────────────────────────────────
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self._save(orb_pos=[self.x(), self.y()])

    def mouseDoubleClickEvent(self, e):
        try:
            self._bridge.open_window()
        except Exception:
            pass

    def wheelEvent(self, e):
        step = 20 if e.angleDelta().y() > 0 else -20
        self._size = max(140, min(420, self._size + step))
        c = self.geometry().center()
        self._apply_size()
        self.move(c.x() - self.width() // 2, c.y() - self.height() // 2)
        self._save(orb_size=self._size, orb_pos=[self.x(), self.y()])

    def contextMenuEvent(self, e):
        m = QMenu(self)
        m.setStyleSheet("QMenu{background:#071320;color:#d9f6ff;border:1px solid #2a7f99}"
                        "QMenu::item:selected{background:#123247}")
        a1 = QAction("Abrir panel completo", m); a1.triggered.connect(self._bridge.open_window)
        a2 = QAction("Mostrar ventana clásica", m)
        a2.triggered.connect(lambda: self._on_show_classic and self._on_show_classic())
        a3 = QAction("Ocultar subtítulos" if self._subs else "Mostrar subtítulos", m)
        a3.triggered.connect(self._toggle_subs)
        a4 = QAction("Apagar JARVIS", m)
        a4.triggered.connect(lambda: self._on_quit and self._on_quit())
        for a in (a1, a2, a3):
            m.addAction(a)
        m.addSeparator()
        m.addAction(a4)
        m.exec(e.globalPos())

    def _toggle_subs(self):
        self._subs = not self._subs
        self._save(orb_subtitles=self._subs)

    # ── animation ───────────────────────────────────────────────────────────
    def _tick(self):
        now = time.monotonic()
        dt = min(0.07, now - self._last)
        self._last = now
        snap = self._bridge.snapshot()
        mode, lvl = snap["mode"], snap["level"]
        if mode == "idle" and lvl > 0.06:
            self._mic_hold = 0.7
        self._mic_hold = max(0.0, self._mic_hold - dt)
        vm = "listen" if (mode == "idle" and self._mic_hold > 0) else mode
        self._vm = vm
        if vm in ("speak", "listen"):
            target = 0.12 + min(1.0, lvl * 1.6)
        elif vm == "think":
            target = 0.12
        elif vm == "sleep":
            target = 0.02
        else:
            target = 0.05 + 0.03 * math.sin(now * 1.2)
        self._energy += (target - self._energy) * min(1.0, dt / 0.09)
        self._think += ((1.0 if vm == "think" else 0.0) - self._think) * min(1.0, dt / 0.3)
        if snap["say_t"] != self._sub_t:
            self._sub_t, self._sub_text, self._sub_who = snap["say_t"], snap["say"], snap["who"]
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        T = time.monotonic() - self._t0
        S = self._size
        cx, cy = self.width() / 2, S * 0.56
        R = S * 0.46
        e, th = self._energy, self._think
        vm = getattr(self, "_vm", "idle")
        p.translate(cx, cy)

        # glow
        g = QRadialGradient(QPointF(0, 0), R * 0.75)
        g.setColorAt(0, _c(HOLO, 0.28 + e * 0.4))
        g.setColorAt(0.4, _c(HOLO, 0.07 + e * 0.1))
        g.setColorAt(1, _c(HOLO, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(QPointF(0, 0), R * 0.75, R * 0.75)
        p.setBrush(Qt.BrushStyle.NoBrush)

        def ring(r, w, col):
            p.setPen(QPen(col, w))
            p.drawEllipse(QPointF(0, 0), r, r)

        def arc(r, a0_deg, span_deg, w, col):
            p.setPen(QPen(col, w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            p.drawArc(QRectF(-r, -r, 2 * r, 2 * r), int(-a0_deg * 16), int(-span_deg * 16))

        # outer ticks
        p.save()
        p.rotate(math.degrees(T * 0.05))
        for i in range(120):
            long = i % 10 == 0
            p.setPen(QPen(_c(HOLO, 0.75 if long else 0.3), 1.4 if long else 1))
            ln = R * (0.06 if long else 0.025)
            p.drawLine(QPointF(R, 0), QPointF(R - ln, 0))
            p.rotate(3)
        p.restore()
        ring(R, 1, _c(HOLO, 0.2))

        # segmented counter-rotating ring
        rot = -(T * 0.22 + th * T * 0.8) * 57.3
        for i in range(6):
            arc(R * 0.86, rot + i * 60 + 5, 50, R * 0.022, _c(HOLO, 0.55))
        p.setPen(QPen(_c(HOLO, 0.45), 1, Qt.PenStyle.DotLine))
        p.drawEllipse(QPointF(0, 0), R * 0.79, R * 0.79)

        # thinking scanner
        if th > 0.02:
            a = math.degrees(T * 2.6)
            arc(R * 0.93, a, 100, R * 0.015, _c(EMBER, 0.9 * th))
            arc(R * 0.93, a + 180, 45, R * 0.015, _c(EMBER, 0.5 * th))

        # satellites
        for k in range(3):
            a = T * (0.4 + k * 0.23) + k * 2
            rr = R * (0.66 + k * 0.07)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_c(HOLO, 0.9))
            p.drawEllipse(QPointF(math.cos(a) * rr, math.sin(a) * rr), R * 0.012, R * 0.012)
            p.setBrush(Qt.BrushStyle.NoBrush)

        # voice waveform
        r0 = R * 0.5
        for pss in range(2):
            path = QPainterPath()
            n = 120
            for i in range(n + 1):
                a = i / n * math.tau
                nz = (math.sin(i * 0.9 + T * 3.1) * 0.5 + math.sin(i * 2.3 - T * 5.7) * 0.3
                      + math.sin(i * 0.37 + T * 1.3) * 0.4)
                amp = R * 0.17 * e * (0.55 + 0.45 * nz) * (0.6 if pss else 1)
                rr = r0 + amp + (R * 0.02 * math.sin(a * 6 - T * 6) if vm == "listen" else 0)
                pt = QPointF(math.cos(a) * rr, math.sin(a) * rr)
                path.moveTo(pt) if i == 0 else path.lineTo(pt)
            p.setPen(QPen(_c(INK if pss else HOLO, 0.35 if pss else 0.8), 1 if pss else 2))
            p.drawPath(path)

        if vm == "listen":
            for k in range(3):
                ph = (T * 0.6 + k / 3) % 1
                ring(R * (0.9 - ph * 0.45), 1.2, _c(HOLO, 0.4 * (1 - ph)))

        # inner lattice + heart
        p.save()
        p.rotate(-math.degrees(T * 0.15))
        p.setPen(QPen(_c(HOLO, 0.45), 1))
        for k in range(2):
            tri = QPainterPath()
            for i in range(4):
                a = (i % 3) * 2.094 + k * math.pi
                pt = QPointF(math.cos(a) * R * 0.3, math.sin(a) * R * 0.3)
                tri.moveTo(pt) if i == 0 else tri.lineTo(pt)
            p.drawPath(tri)
        p.restore()
        ring(R * 0.34, 1, _c(HOLO, 0.4))
        pulse = 1 + 0.06 * math.sin(T * 2.2) + e * 0.25
        hg = QRadialGradient(QPointF(0, 0), R * 0.2 * pulse)
        hg.setColorAt(0, _c(INK, 0.9))
        hg.setColorAt(0.25, _c(HOLO, 0.65))
        hg.setColorAt(1, _c(HOLO, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(hg)
        p.drawEllipse(QPointF(0, 0), R * 0.2 * pulse, R * 0.2 * pulse)

        # state label under the core
        p.resetTransform()
        f = QFont("Segoe UI", max(7, int(S * 0.045)))
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 140)
        f.setBold(True)
        p.setFont(f)
        p.setPen(_c(EMBER if vm == "think" else HOLO, 0.95))
        p.drawText(QRectF(0, cy + R + S * 0.02, self.width(), S * 0.08),
                   Qt.AlignmentFlag.AlignHCenter, LABELS.get(vm, ""))

        # subtitle (fades after 8 s)
        age = time.time() - self._sub_t if self._sub_t else 99
        if self._subs and self._sub_text and age < 8:
            alpha = 1.0 if age < 6 else (8 - age) / 2
            box = QRectF(S * 0.08, cy + R + S * 0.11, self.width() - S * 0.16, S * 0.3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_c(QColor(3, 12, 22), 0.72 * alpha))
            p.drawRoundedRect(box, 6, 6)
            sf = QFont("Segoe UI", max(7, int(S * 0.046)))
            p.setFont(sf)
            p.setPen(_c(HOLO if self._sub_who == "jarvis" else INK, alpha))
            txt = self._sub_text if len(self._sub_text) < 140 else "…" + self._sub_text[-138:]
            p.drawText(box.adjusted(8, 4, -8, -4),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, txt)
        p.end()
