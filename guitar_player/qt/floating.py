"""The small window over the game while a piece is played: its name, how far it is, pause
and stop. It stays on top and never takes the focus: a click on it leaves Roblox in front,
where the keys go (and where losing the focus would pause the piece). Drag it anywhere."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter
from PySide6.QtWidgets import QAbstractButton, QWidget

from ..i18n import tr
from .common import GLYPHS, icon_font
from .scoreview import clock
from .theme import mix
from .widgets import font


class FloatingButton(QAbstractButton):
    def __init__(self, key, icon, parent):
        super().__init__(parent)
        self.key, self.icon_name = key, icon
        self.main = False                # the one thing to press next, in the accent
        self.setFixedSize(58, 34)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)

    def set_face(self, icon, name, main=False):
        if (icon, name, main) != (self.icon_name, self.accessibleName(), self.main):
            self.icon_name, self.main = icon, main
            self.setAccessibleName(name)
            self.setToolTip(name)
            self.update()

    def paintEvent(self, _):
        p, painter = self.parent().p, QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        fill, ink = (p.accent, p.on_accent) if self.main else (p.raised, p.text)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(mix(fill, ink, .14 if self.isDown() else .07 if self.underMouse() else 0)))
        painter.drawRoundedRect(QRectF(self.rect()), 8, 8)
        painter.setPen(QColor(ink if self.main else p.text2))
        painter.setFont(font(9, QFont.DemiBold))
        painter.drawText(QRectF(11, 0, 20, self.height()), Qt.AlignVCenter, self.key)
        painter.setPen(QColor(ink))
        painter.setFont(icon_font(12))
        painter.drawText(QRectF(32, 0, 16, self.height()), Qt.AlignCenter, GLYPHS[self.icon_name])


class FloatingWindow(QWidget):
    pause = Signal()
    stop = Signal()
    moved = Signal(QPoint)
    MARGIN = 24                          # px from the top of the screen, where it first appears

    def __init__(self, palette):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle('Sloppy Player')
        self.setFixedSize(372, 72)
        self.p = palette
        self.title = ''
        self.seconds = 0                 # of the countdown; 0: playing or paused
        self.paused = False
        self.position = self.duration = 0.
        self._grab = None
        self.pause_button = FloatingButton('F2', 'pause', self)
        self.stop_button = FloatingButton('F3', 'stop', self)
        self.pause_button.clicked.connect(self.pause.emit)
        self.stop_button.clicked.connect(self.stop.emit)
        self.stop_button.move(self.width()-self.stop_button.width()-12, 12)
        self.pause_button.move(self.stop_button.x()-self.pause_button.width()-8, 12)

    def set_palette(self, p):
        self.p = p
        self.update()

    def place(self, at=None):
        """Where it was left, if that is still on a screen; else at the top of the main one."""
        area = QGuiApplication.primaryScreen().availableGeometry()
        if at is None or not any(s.availableGeometry().contains(at+QPoint(40, 20)) for s in QGuiApplication.screens()):
            at = QPoint(area.center().x()-self.width()//2, area.top()+self.MARGIN)
        self.move(at)

    def show_state(self, title, seconds, paused, position, duration):
        """seconds: whole seconds of the countdown left, 0 once the piece plays."""
        state = (title, seconds, paused, int(position), int(duration), round(self._bar()*position/duration) if duration else 0)
        if state != getattr(self, '_state', None):
            self._state = state
            self.title, self.seconds, self.paused, self.position, self.duration = title, seconds, paused, position, duration
            self.pause_button.setVisible(not seconds)
            self.pause_button.set_face('play' if paused else 'pause', tr('main.resume' if paused else 'main.pause'), paused)
            self.stop_button.set_face('stop', tr('main.cancel' if seconds else 'main.stop'))
            self.stop_button.move(self.stop_button.x(), 19 if seconds else 12)
            self.update()

    def _bar(self):
        return self.width()-28

    def paintEvent(self, _):
        p, painter = self.p, QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.chrome))
        painter.drawRoundedRect(QRectF(self.rect()), 12, 12)
        left, top = 16., 12.
        if self.seconds:
            painter.setPen(QColor(p.text))
            painter.setFont(font(24, QFont.DemiBold))
            painter.drawText(QRectF(left, 0, 30, self.height()), Qt.AlignVCenter, str(self.seconds))
            left, top = left+38, 16.
            note = tr('main.switch_to_roblox')
        else:
            note = f'{clock(self.position)} / {clock(self.duration)}'
            if self.paused:
                note = f'{tr("floating.paused")} · {note}'
        room = (self.stop_button if self.seconds else self.pause_button).x()-left-10
        painter.setPen(QColor(p.text))
        name = font(10, QFont.DemiBold)
        painter.setFont(name)
        painter.drawText(QRectF(left, top, room, 20), Qt.AlignVCenter, QFontMetricsF(name).elidedText(self.title, Qt.ElideRight, room))
        painter.setPen(QColor(p.text2))
        painter.setFont(font(9))
        painter.drawText(QRectF(left, top+20, room, 18), Qt.AlignVCenter, note)
        if not self.seconds:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(p.sunken))
            painter.drawRoundedRect(QRectF(16, 59, self._bar(), 4), 2, 2)
            painter.setBrush(QColor(p.accent))
            painter.drawRoundedRect(QRectF(16, 59, max(4., self._bar()*min(1., self.position/max(self.duration, .01))), 4), 2, 2)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._grab = event.globalPosition().toPoint()-self.pos()

    def mouseMoveEvent(self, event):
        if self._grab is not None:
            self.move(event.globalPosition().toPoint()-self._grab)

    def mouseReleaseEvent(self, event):
        if self._grab is not None:
            self._grab = None
            self.moved.emit(self.pos())
