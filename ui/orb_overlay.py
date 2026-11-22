"""A small, minimal orb in the bottom-right corner while Spartacus is active. Its colour drifts slowly through
the rainbow. Separate process: it never takes focus and ignores the mouse.
    python ui/orb_overlay.py --demo    cycle through the states to see it
(started automatically by scripts/run_agent.py)   Needs: pip install PySide6-Essentials"""
import math
import random
import sys
import time


from PySide6.QtCore import Qt, QTimer, QPointF
from PySide6.QtGui import QColor, QPainter, QRadialGradient, QLinearGradient, QPainterPath, QPen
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

def main():
    app = QApplication(sys.argv)
    orb = Orb()
    sock = QUdpSocket()
    if not sock.bind(QHostAddress.LocalHost, PORT):          # another orb is already running
        return 0

    def read():
        while sock.hasPendingDatagrams():
            orb.set_state(bytes(sock.receiveDatagram().data()).decode(errors="ignore").strip())
    sock.readyRead.connect(read)
    if "--demo" in sys.argv:
        seq = ["listening", "thinking", "speaking", "listening", "idle"]
        def step(i=[0]):
            orb.set_state(seq[i[0] % len(seq)])
            i[0] += 1
        QTimer.singleShot(300, step)
        t = QTimer(interval=3000, timeout=step)
        t.start()
    return app.exec()

if __name__ == "__main__":
    sys.exit(main())