"""A small, minimal orb in the bottom-right corner while Spartacus is active. Its colour drifts slowly through
the rainbow. While Spartacus talks about the weather, your emails, the calendar, stocks, a timer or a legal
answer, a card with it grows out of the orb (sent by ui/cards.py). Separate process: it never takes focus
and ignores the mouse.
    python ui/orb_overlay.py --demo    cycle through the states and the cards to see them
(started automatically by scripts/run_agent.py)   Needs: pip install PySide6-Essentials"""
import json
import math
import random
import sys
import time


from PySide6.QtCore import Qt, QTimer, QPointF, QRectF
from PySide6.QtGui import (QColor, QPainter, QRadialGradient, QLinearGradient, QPainterPath, QPen, QFont,
                           QFontDatabase, QFontMetrics)
from PySide6.QtNetwork import QUdpSocket, QHostAddress
from PySide6.QtWidgets import QApplication, QWidget

PORT = 47831
CENTER_INSET = 59     # distance from the bottom-right screen corner to the orb's centre
RADIUS = {"listening": 27.0, "thinking": 25.0, "speaking": 30.0}   
SIZE = int(2 * (2.4 * max(RADIUS.values()) * 1.15 + 4))
WOBBLE = {"listening": 0.055, "thinking": 0.3, "speaking": 0.1}  # how much the outline moves
SATURATION = 0.65     # lower = more pastel, higher = more vivid

class Orb(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool |
                            Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.resize(SIZE, SIZE)
        self.state, self.opacity = "idle", 0.0
        self.t0 = self.last = time.monotonic()
        self.hue = random.random()                 # colour wanders: speed and direction change at random
        self.hue_speed, self.hue_goal, self.next_roll = 0.03, 0.03, 0.0
        self.r, self.wobble, self.ring = 14.0, 0.0, 0.0
        self.place()
        self.timer = QTimer(self, interval=16, timeout=self.tick)
        self.timer.start()

    def place(self):
        area = (self.screen() or QApplication.primaryScreen()).availableGeometry()   # excludes the taskbar
        self.move(area.right() + 1 - CENTER_INSET - SIZE // 2, area.bottom() + 1 - CENTER_INSET - SIZE // 2)

    def set_state(self, s: str):
        if s in ("idle", "listening", "thinking", "speaking") and s != self.state:
            self.state = s
            if s != "idle":
                self.place()
                self.show()

    def tick(self):
        now = time.monotonic()
        dt, self.last = min(now - self.last, 0.1), now
        t = now - self.t0
        # colour drift: every few seconds pick a new speed (full cycle roughly every 12 to 50 seconds)
        if now > self.next_roll:
            self.hue_goal = random.uniform(0.02, 0.08) * random.choice((1, 1, 1, -1))
            self.next_roll = now + random.uniform(3, 7)
        self.hue_speed += (self.hue_goal - self.hue_speed) * min(1.0, dt * 0.8)
        self.hue = (self.hue + self.hue_speed * dt) % 1.0
        # fade and ease towards this state's look
        self.opacity += ((0.0 if self.state == "idle" else 1.0) - self.opacity) * min(1.0, dt * 9)
        if self.state == "idle" and self.opacity < 0.01:
            self.hide()
            return
        s = self.state if self.state in RADIUS else "listening"
        breathe = 1 + 0.06 * math.sin(t * 2 * math.pi / 2.8) if s == "listening" else 1
        beat = 1 + 0.10 * math.sin(t * 2 * math.pi * 1.8) * math.sin(t * 2 * math.pi * 0.7 + 1) if s == "speaking" else 1
        self.r += (RADIUS[s] * breathe * beat - self.r) * min(1.0, dt * 12)
        self.wobble += (WOBBLE[s] - self.wobble) * min(1.0, dt * 6)
        self.ring += ((1.0 if s == "thinking" else 0.0) - self.ring) * min(1.0, dt * 7)
        self.update()

    def colors(self):
        c1 = QColor.fromHsvF(self.hue, SATURATION, 1.0)
        c2 = QColor.fromHsvF((self.hue + 0.14) % 1.0, SATURATION + 0.05, 1.0)
        return c1, c2

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(max(0.0, min(1.0, self.opacity)))
        t = time.monotonic() - self.t0
        c = QPointF(SIZE / 2, SIZE / 2)
        c1, c2 = self.colors()
        # faint halo
        halo = QRadialGradient(c, self.r * 2.4)
        h = QColor(c1)
        h.setAlpha(70)
        halo.setColorAt(0.3, h)
        h.setAlpha(0)
        halo.setColorAt(1.0, h)
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(c, self.r * 2.4, self.r * 2.4)
        # the orb: a flat two-colour gradient whose outline gently moves while speaking
        path, n = QPainterPath(), 72
        for i in range(n + 1):
            a = 2 * math.pi * i / n
            k = 1 + self.wobble * (math.sin(2 * a + t * 2.4) * 0.6 + math.sin(3 * a - t * 3.1) * 0.4)
            pt = QPointF(c.x() + math.cos(a) * self.r * k, c.y() + math.sin(a) * self.r * k)
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        d = self.r * 1.1
        ang = t * 0.5
        g = QLinearGradient(c.x() - math.cos(ang) * d, c.y() - math.sin(ang) * d,
                            c.x() + math.cos(ang) * d, c.y() + math.sin(ang) * d)
        g.setColorAt(0.0, c1)
        g.setColorAt(1.0, c2)
        p.setBrush(g)
        p.drawPath(path)
        # thinking: one thin arc circling the orb
        if self.ring > 0.02:
            col = QColor(c2)
            col.setAlphaF(0.9 * self.ring)
            pen = QPen(col, 2.6)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            rr = self.r + 13
            start = int(-(t * 260) % 360 * 16)
            p.drawArc(int(c.x() - rr), int(c.y() - rr), int(2 * rr), int(2 * rr), start, 100 * 16)

# ---------------------------------------------------------------- the card that grows out of the orb
CARD_W = 248          # the card's width
CARD_PAD = 14         # room around the card inside its window, for the shadow
CARD_GAP = 14         # between the card and the orb: two small bubbles join them
CARD_LINGER = 6.0     # seconds a card stays after Spartacus stops talking (longer while the mouse is on it)
CARD_MAX = 120.0      # and never longer than this
BIRTH, DEATH = 0.5, 0.3            # seconds to grow out of the orb, and to shrink back into it
EDGE, ROW = 14, 20                 # inner margin, and the height of a line
INNER = CARD_W - 2 * EDGE
TEXT, DIM = QColor(30, 33, 42), QColor(112, 118, 134)
UP, DOWN, SUN, WARN = QColor(22, 150, 74), QColor(214, 48, 48), QColor(250, 176, 5), QColor(190, 112, 0)
KINDS = {"update": "updates", "social": "social", "promotion": "promotions", "forum": "forums",
         "person": "from people", "other": "others"}
WEATHER = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Fog",
           51: "Drizzle", 53: "Drizzle", 55: "Drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle",
           61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
           71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow", 80: "Showers", 81: "Showers",
           82: "Heavy showers", 85: "Snow showers", 86: "Snow showers", 95: "Thunderstorm", 96: "Thunderstorm",
           99: "Thunderstorm"}
GLYPHS = {"email": "", "calendar": "", "timer": "", "reminders": ""}   # Segoe icons


def _font(px, bold=False, family="Segoe UI"):
    f = QFont(family)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return f


def _readable(hue: float) -> QColor:
    """The orb's colour, dark enough to read on a white card (yellow and green need more than blue)."""
    v = 0.8
    while v > 0.35:
        c = QColor.fromHsvF(hue, 0.8, v)
        if 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF() < 0.36:
            return c
        v -= 0.05
    return QColor.fromHsvF(hue, 0.8, v)


def _back(x):
    """0 to 1 with a little overshoot: the card pops out of the orb."""
    return 1 + 2.4 * (x - 1) ** 3 + 1.4 * (x - 1) ** 2


def _cloud(x, y, w):
    path = QPainterPath()
    path.addRoundedRect(QRectF(x, y + w * 0.32, w, w * 0.36), w * 0.18, w * 0.18)
    for cx, cy, r in ((0.32, 0.38, 0.2), (0.6, 0.3, 0.27)):
        circle = QPainterPath()
        circle.addEllipse(QPointF(x + w * cx, y + w * cy), w * r, w * r)
        path = path.united(circle)
    return path


def _weather_icon(p, x, y, s, code, day):
    """Sun, moon, cloud, rain, snow, storm or fog, drawn in a square of side s (colours for a light card)."""
    code = int(code or 0)
    cloudy = code >= 2 and code not in (45, 48)
    if code in (0, 1, 2):                                  # the sun or the moon, behind a cloud when partly cloudy
        cx, cy, r = (x + s * 0.36, y + s * 0.34, s * 0.18) if code == 2 else (x + s / 2, y + s / 2, s * 0.24)
        if day:
            p.setPen(QPen(SUN, max(1.6, s * 0.05), Qt.SolidLine, Qt.RoundCap))
            for i in range(8):
                a = i * math.pi / 4
                p.drawLine(QPointF(cx + math.cos(a) * r * 1.45, cy + math.sin(a) * r * 1.45),
                           QPointF(cx + math.cos(a) * r * 1.9, cy + math.sin(a) * r * 1.9))
            p.setPen(Qt.NoPen)
            p.setBrush(SUN)
            p.drawEllipse(QPointF(cx, cy), r, r)
        else:
            moon, bite = QPainterPath(), QPainterPath()
            moon.addEllipse(QPointF(cx, cy), r * 1.2, r * 1.2)
            bite.addEllipse(QPointF(cx + r * 0.6, cy - r * 0.45), r * 1.05, r * 1.05)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(122, 132, 178))
            p.drawPath(moon.subtracted(bite))
    if code in (45, 48):                                   # fog: soft lines
        p.setPen(QPen(QColor(150, 156, 170), max(1.6, s * 0.06), Qt.SolidLine, Qt.RoundCap))
        for i, (a, b) in enumerate(((0.15, 0.85), (0.25, 0.95), (0.1, 0.75))):
            p.drawLine(QPointF(x + s * a, y + s * (0.38 + i * 0.16)), QPointF(x + s * b, y + s * (0.38 + i * 0.16)))
        return
    if not cloudy:
        return
    dark = code >= 51
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(132, 142, 162) if dark else QColor(178, 188, 206))
    top = y + (s * 0.12 if code == 2 else 0) - (s * 0.1 if dark else 0)
    p.drawPath(_cloud(x + s * (0.18 if code == 2 else 0.08), top + s * 0.1, s * (0.78 if code == 2 else 0.84)))
    below = top + s * 0.72
    if 95 <= code:                                         # storm: a bolt
        bolt = QPainterPath(QPointF(x + s * 0.52, below - s * 0.04))
        for px, py in ((0.38, 0.2), (0.5, 0.2), (0.42, 0.36), (0.62, 0.12), (0.5, 0.12)):
            bolt.lineTo(QPointF(x + s * px, below + s * py - s * 0.04))
        bolt.closeSubpath()
        p.setBrush(SUN)
        p.drawPath(bolt)
    elif 71 <= code <= 77 or code in (85, 86):             # snow: flakes
        p.setBrush(QColor(120, 160, 225))
        for px, py in ((0.3, 0.08), (0.5, 0.18), (0.7, 0.08), (0.4, 0.3), (0.6, 0.3)):
            p.drawEllipse(QPointF(x + s * px, below + s * py), s * 0.04, s * 0.04)
    elif code >= 51:                                       # rain: drops
        p.setPen(QPen(QColor(70, 140, 235), max(1.6, s * 0.05), Qt.SolidLine, Qt.RoundCap))
        for px in (0.32, 0.5, 0.68):
            p.drawLine(QPointF(x + s * px, below + s * 0.06), QPointF(x + s * (px - 0.06), below + s * 0.26))


def _arrow(p, x, y, s, color):
    """A small rising line: the stocks icon."""
    p.setPen(QPen(color, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    path = QPainterPath(QPointF(x, y + s * 0.8))
    for px, py in ((0.35, 0.45), (0.55, 0.62), (0.95, 0.15)):
        path.lineTo(QPointF(x + s * px, y + s * py))
    p.drawPath(path)
    p.drawLine(QPointF(x + s * 0.95, y + s * 0.15), QPointF(x + s * 0.66, y + s * 0.15))
    p.drawLine(QPointF(x + s * 0.95, y + s * 0.15), QPointF(x + s * 0.95, y + s * 0.44))


class Card(QWidget):
    """What Spartacus is talking about: grows out of the orb, floats above it, and goes back into it a few
    seconds after Spartacus stops talking, when the next card arrives, or when you click its ×.
    It stays while the mouse is on it, and never takes the focus from the window you're in."""

    def __init__(self, orb):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool |
                            Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.orb, self.kind, self.data = orb, None, {}
        self.born = self.arrived = self.leaving = 0.0
        self.linger_until = None
        self.hover = self.hover_x = False
        families = set(QFontDatabase.families())
        self.icons = "Segoe Fluent Icons" if "Segoe Fluent Icons" in families else "Segoe MDL2 Assets"
        self.timer = QTimer(self, interval=16, timeout=self.tick)

    # ---- what to show, and for how long
    def show_card(self, kind: str, data: dict):
        now = time.monotonic()
        same_stocks = kind == self.kind == "stocks" and not self.leaving and now - self.arrived < 4
        if same_stocks:                    # quotes asked together arrive one by one: one card for all of them
            new = {r["symbol"] for r in data["rows"]}
            data = {"rows": [r for r in self.data["rows"] if r["symbol"] not in new] + data["rows"]}
        else:
            self.born = now
        self.kind, self.data, self.arrived = kind, data, now
        self.leaving, self.linger_until = 0.0, None
        self.place()
        self.show()
        self.timer.start()

    def on_state(self, state: str):
        if not self.kind or self.leaving:
            return
        if state == "speaking":
            self.linger_until = None
        elif state in ("listening", "idle") and self.linger_until is None:
            self.linger_until = time.monotonic() + CARD_LINGER

    def tick(self):
        now = time.monotonic()
        held = self.hover and not self.leaving             # the mouse is on it: it stays
        if not self.leaving and not held and ((self.linger_until and now > self.linger_until)
                                              or now - self.arrived > CARD_MAX):
            self.leaving = now
        if self.leaving and now - self.leaving > DEATH:
            self.kind, self.hover, self.hover_x = None, False, False
            self.timer.stop()
            self.hide()
            return
        self.update()

    # ---- the mouse: the × closes it
    def close_rect(self) -> QRectF:
        r = self.rect_
        return QRectF(r.right() - EDGE - 12, r.top() + EDGE - 4, 20, 20)

    def _on_close(self, pos) -> bool:
        return self.close_rect().adjusted(-4, -4, 4, 4).contains(pos)

    def mouseMoveEvent(self, e):
        over = self._on_close(e.position())
        if over != self.hover_x:
            self.hover_x = over
            self.setCursor(Qt.PointingHandCursor if over else Qt.ArrowCursor)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._on_close(e.position()) and self.kind and not self.leaving:
            self.leaving = time.monotonic()

    def enterEvent(self, e):
        self.hover = True

    def leaveEvent(self, e):
        self.hover = self.hover_x = False
        self.setCursor(Qt.ArrowCursor)
        if self.linger_until is not None:              # a moment more, now that the mouse has left
            self.linger_until = max(self.linger_until, time.monotonic() + 3)

    # ---- size and place: right above the orb
    def height_needed(self) -> int:
        d, k = self.data, self.kind
        if k == "weather":
            return 2 * EDGE + 50
        if k == "timer":
            return 2 * EDGE + 30 + 34
        rows = len(d.get("rows") or d.get("sources") or [])
        h = 2 * EDGE + 28
        if k == "email":
            h += rows * 34 + (18 if d.get("rest") else 0)
        elif k == "legal":
            h += rows * 19 + (32 if d.get("warning") else 0) + (19 if d.get("status") == "not_found" else 0)
        else:
            h += rows * ROW + (18 if d.get("more") else 0)
        if d.get("text"):
            h += 34 if k == "calendar" and not rows else 20
        return h

    def place(self):
        self.h = self.height_needed()
        area = (self.orb.screen() or QApplication.primaryScreen()).availableGeometry()
        cx, cy = area.right() + 1 - CENTER_INSET, area.bottom() + 1 - CENTER_INSET      # the orb's centre
        card_bottom = cy - 34 - CARD_GAP
        right = area.right() + 1 - 14
        # the window reaches down to the orb: the card is drawn growing out of it
        self.setGeometry(right - CARD_W - CARD_PAD, card_bottom - self.h - CARD_PAD,
                         CARD_W + 2 * CARD_PAD, CARD_PAD + self.h + CARD_GAP + 34 + 14)
        self.rect_ = QRectF(CARD_PAD, CARD_PAD, CARD_W, self.h)
        self.anchor = QPointF(cx - self.x(), cy - self.y())

    # ---- drawing
    def paintEvent(self, _):
        if not self.kind:
            return
        now = time.monotonic()
        grow = min(1.0, (now - self.born) / BIRTH)
        scale, alpha = 0.08 + 0.92 * _back(grow), min(1.0, grow * 3)
        if self.leaving:                   # back into the orb
            k = min(1.0, (now - self.leaving) / DEATH)
            scale, alpha = scale * (1 - 0.85 * k * k), alpha * (1 - k)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setOpacity(max(0.0, alpha))
        p.translate(self.anchor)
        p.scale(scale, scale)
        p.translate(-self.anchor + QPointF(0, 1.2 * math.sin(now * 1.7)))     # it floats a little
        c1, c2 = self.orb.colors()
        accent = _readable(self.orb.hue)
        r = self.rect_
        # the two small bubbles between the orb and the card
        p.setPen(Qt.NoPen)
        for i, (dy, rad) in enumerate(((6, 3.6), (CARD_GAP - 2, 2.3))):
            p.setBrush(c1 if i else c2)
            p.drawEllipse(QPointF(self.anchor.x() - 5 - i * 3, r.bottom() + dy), rad, rad)
        # a soft shadow, a white body and a hairline border
        for grow_by, a in ((7, 8), (4, 12), (1, 18)):
            p.setBrush(QColor(20, 24, 40, a))
            p.drawRoundedRect(r.adjusted(-grow_by, -grow_by + 3, grow_by, grow_by + 3), 14 + grow_by, 14 + grow_by)
        body = QLinearGradient(r.topLeft(), r.bottomLeft())
        body.setColorAt(0, QColor(255, 255, 255, 246))
        body.setColorAt(1, QColor(246, 247, 251, 246))
        p.setBrush(body)
        p.setPen(QPen(QColor(20, 24, 40, 26), 1))
        p.drawRoundedRect(r, 14, 14)
        self._close(p)
        getattr(self, "_" + self.kind, lambda *a: None)(p, r.left() + EDGE, r.top() + EDGE, c1, accent)

    def _close(self, p):
        b = self.close_rect()
        if self.hover_x:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(20, 24, 40, 20))
            p.drawEllipse(b.center(), 10, 10)
        p.setPen(QPen(TEXT if self.hover_x else DIM, 1.4, Qt.SolidLine, Qt.RoundCap))
        c, k = b.center(), 3.6
        p.drawLine(QPointF(c.x() - k, c.y() - k), QPointF(c.x() + k, c.y() + k))
        p.drawLine(QPointF(c.x() - k, c.y() + k), QPointF(c.x() + k, c.y() - k))

    def _text(self, p, x, y, w, h, text, px, color, bold=False, align=Qt.AlignLeft, wrap=False):
        font = _font(px, bold)
        p.setFont(font)
        p.setPen(color)
        if wrap:
            p.drawText(QRectF(x, y, w, h), int(align | Qt.AlignVCenter | Qt.TextWordWrap), str(text))
            return
        shown = QFontMetrics(font).elidedText(str(text), Qt.ElideRight, int(w))
        p.drawText(QRectF(x, y, w, h), int(align | Qt.AlignVCenter), shown)

    def _header(self, p, x, y, c1, accent, title, aside="", glyph=None, mark=None):
        """A small chip in the orb's colour with an icon, the title, and a note on the right (before the ×).
        Returns the y below it."""
        tint = QColor(c1)
        tint.setAlpha(70)
        p.setPen(Qt.NoPen)
        p.setBrush(tint)
        p.drawRoundedRect(QRectF(x, y, 22, 22), 7, 7)
        if glyph:
            p.setFont(_font(12, family=self.icons))
            p.setPen(accent)
            p.drawText(QRectF(x, y, 22, 22), int(Qt.AlignCenter), glyph)
        elif mark:
            mark(p, x, y, accent)
        aside_w = QFontMetrics(_font(11)).horizontalAdvance(aside) + 6 if aside else 0
        self._text(p, x + 30, y, INNER - 30 - 22 - aside_w, 22, title, 13, TEXT, True)
        if aside:
            self._text(p, x + INNER - 22 - aside_w, y, aside_w, 22, aside, 11, DIM, align=Qt.AlignRight)
        return y + 28

    def _weather(self, p, x, y, c1, accent):
        d = self.data
        _weather_icon(p, x - 2, y + 1, 46, d.get("code"), d.get("day", 1))
        temp = f"{round(d['temp'])}°" if d.get("temp") is not None else "–"
        big = _font(28, True)
        tw = QFontMetrics(big).horizontalAdvance(temp)
        self._text(p, x + 52, y - 2, tw + 4, 34, temp, 28, TEXT, True)
        side = INNER - 58 - tw - 18
        self._text(p, x + 58 + tw, y + 1, side, 16, d.get("city", ""), 13, TEXT, True)
        self._text(p, x + 58 + tw, y + 17, side, 14, WEATHER.get(int(d.get("code") or 0), ""), 11, DIM)
        bits = []
        if d.get("high") is not None:
            bits.append(f"High {round(d['high'])}°  Low {round(d['low'])}°")
        if d.get("rain") is not None:
            bits.append(f"Rain {d['rain']}%")
        self._text(p, x + 52, y + 34, INNER - 52, 16, "  ·  ".join(bits), 11, DIM)

    def _email(self, p, x, y, c1, accent):
        d = self.data
        y = self._header(p, x, y, c1, accent, d.get("title", "Email"), glyph=GLYPHS["email"])
        for row in d.get("rows", []):
            self._text(p, x, y, INNER, 16, row["from"], 12, TEXT, True)
            self._text(p, x, y + 15, INNER, 15, row["subject"], 11, DIM)
            y += 34
        rest = d.get("rest") or {}
        if rest:
            line = "+ " + "  ·  ".join(f"{n} {KINDS.get(k, k)}" for k, n in sorted(rest.items(), key=lambda i: -i[1]))
            self._text(p, x, y - 2, INNER, 18, line, 11, accent)

    def _calendar(self, p, x, y, c1, accent):
        d = self.data
        y = self._header(p, x, y, c1, accent, d.get("title", "Calendar"), glyph=GLYPHS["calendar"])
        rows = d.get("rows", [])
        when_w = max([QFontMetrics(_font(12, True)).horizontalAdvance(r["when"]) for r in rows] + [0]) + 10
        when_w = min(when_w, INNER * 0.55)
        for row in rows:
            self._text(p, x, y, when_w, ROW, row["when"], 12, accent, True)
            self._text(p, x + when_w, y, INNER - when_w, ROW, row["title"], 12, TEXT)
            y += ROW
        if d.get("more"):
            self._text(p, x, y, INNER, 18, f"+ {d['more']} more", 11, DIM)
            y += 18
        if d.get("text"):
            self._text(p, x, y, INNER, 34 if not rows else 20, d["text"], 12, TEXT, wrap=not rows)

    def _stocks(self, p, x, y, c1, accent):
        y = self._header(p, x, y, c1, accent, "Markets", mark=lambda p, x, y, a: _arrow(p, x + 5, y + 5, 12, a))
        for row in self.data.get("rows", []):
            ch = float(row.get("change") or 0)
            self._text(p, x, y, 64, ROW, row["symbol"], 12, TEXT, True)
            self._text(p, x + 64, y, 90, ROW, row["price"], 12, TEXT)
            self._text(p, x + INNER - 74, y, 74, ROW, f"{'▲' if ch >= 0 else '▼'} {abs(ch):.2f}%", 12,
                       UP if ch >= 0 else DOWN, True, Qt.AlignRight)
            y += ROW

    def _timer(self, p, x, y, c1, accent):
        d = self.data
        y = self._header(p, x, y, c1, accent, d.get("label") or "Timer", glyph=GLYPHS["timer"])
        left = d.get("due", 0) - time.time()
        if left <= 0:
            text = "Done"
        else:
            h, m, s = int(left // 3600), int(left % 3600 // 60), int(left % 60)
            text = f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
        self._text(p, x, y, INNER, 34, text, 30, TEXT, True, Qt.AlignHCenter)

    def _reminders(self, p, x, y, c1, accent):
        d = self.data
        y = self._header(p, x, y, c1, accent, d.get("title", "Reminders"), glyph=GLYPHS["reminders"])
        for row in d.get("rows", []):
            when_w = min(QFontMetrics(_font(11)).horizontalAdvance(row["when"]) + 8, INNER * 0.5)
            self._text(p, x, y, INNER - when_w, ROW, row["text"] or "Timer", 12, TEXT)
            self._text(p, x + INNER - when_w, y, when_w, ROW, row["when"], 11, accent, align=Qt.AlignRight)
            y += ROW
        if d.get("text"):
            self._text(p, x, y, INNER, 20, d["text"], 12, DIM)

    def _legal(self, p, x, y, c1, accent):
        d = self.data

        def section(p, x, y, a):
            p.setFont(_font(14, True, "Georgia"))
            p.setPen(a)
            p.drawText(QRectF(x, y, 22, 22), int(Qt.AlignCenter), "§")
        mode = "fast · not checked" if d.get("mode") == "fast" else "checked"
        y = self._header(p, x, y, c1, accent, "Tunisian law", mode, mark=section)
        if d.get("status") == "not_found":
            self._text(p, x, y, INNER, 19, "No article found", 12, DIM)
            y += 19
        for label in d.get("sources", []):
            self._text(p, x, y, INNER, 19, label, 12, TEXT)
            y += 19
        if d.get("warning"):
            self._text(p, x, y + 2, INNER, 30, "⚠ " + d["warning"], 11, WARN, wrap=True)


DEMO_CARDS = [
    ("weather", {"city": "Sousse", "temp": 17.2, "code": 2, "day": 1, "high": 20.4, "low": 15.8, "rain": 40}),
    ("email", {"title": "15 unread", "rows": [{"from": "Sara Ben Ali", "subject": "Notes for tomorrow's meeting"},
                                              {"from": "Youssef", "subject": "Are we still on for Sunday?"}],
               "rest": {"update": 4, "social": 5, "promotion": 4}}),
    ("calendar", {"title": "Today", "rows": [{"when": "10:00", "title": "Project work"},
                                             {"when": "14:30", "title": "Call with the team"}], "text": ""}),
    ("stocks", {"rows": [{"symbol": "NVDA", "price": "$149.30", "change": -3.9},
                         {"symbol": "AAPL", "price": "$355.58", "change": 0.4}]}),
    ("timer", {"label": "Pasta", "due": time.time() + 600}),
    ("legal", {"mode": "agent", "status": "answer", "sources": ["Code pénal, art. 264", "Code pénal, art. 260"],
               "warning": ""}),
    ("weather", {"city": "Tunis", "temp": 9, "code": 63, "day": 0, "high": 13, "low": 8, "rain": 85}),
]


def main():
    app = QApplication(sys.argv)
    orb = Orb()
    card = Card(orb)
    sock = QUdpSocket()
    if not sock.bind(QHostAddress.LocalHost, PORT):          # another orb is already running
        return 0

    def handle(message: str):
        if message.startswith("{"):                          # a card (ui/orb_signal.card)
            try:
                m = json.loads(message)
                card.show_card(m["card"], m["data"])
            except (ValueError, KeyError, TypeError) as e:
                print(f"[orb] bad card: {type(e).__name__}", flush=True)
        else:
            orb.set_state(message)
            card.on_state(message)

    def read():
        while sock.hasPendingDatagrams():
            handle(bytes(sock.receiveDatagram().data()).decode("utf-8", errors="ignore").strip())
    sock.readyRead.connect(read)
    if "--demo" in sys.argv:
        # each card, in a loop: thinking, the card arrives, Spartacus talks about it, then listens (it fades)
        def play():
            for i, (kind, data) in enumerate(DEMO_CARDS):
                t = 300 + i * 12000
                QTimer.singleShot(t, lambda: handle("thinking"))
                QTimer.singleShot(t + 1000, lambda k=kind, d=data: handle(json.dumps(
                    {"card": k, "data": dict(d, due=time.time() + 600) if k == "timer" else d})))
                QTimer.singleShot(t + 1400, lambda: handle("speaking"))
                QTimer.singleShot(t + 5500, lambda: handle("listening"))
            QTimer.singleShot(len(DEMO_CARDS) * 12000, play)
        play()
    return app.exec()

if __name__ == "__main__":
    sys.exit(main())