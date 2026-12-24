"""Controls of the player: switches, the choice of arrangement, the F1-F3 keys, app icon."""
from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QFontMetricsF, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from ..i18n import tr
from .common import GLYPHS, icon_font
from .theme import font_families, mix

LOGO = Path(__file__).with_name('logo.svg')


def font(size, weight=QFont.Normal):
    f = QFont(font_families())
    f.setPointSizeF(size)
    f.setWeight(weight)
    return f


class Choice(QFrame):
    """Mutually exclusive options {value: button}; emits the chosen value."""
    changed = Signal(str)

    def __init__(self, layout):
        super().__init__()
        self.setLayout(layout)
        self.group = QButtonGroup(self)
        self.buttons = {}

    def add(self, option, button):
        button.setCheckable(True)
        button.setCursor(Qt.PointingHandCursor)
        self.group.addButton(button)
        self.layout().addWidget(button)
        self.buttons[option] = button

    def start(self, current):
        self.set_value(current or next(iter(self.buttons)))
        self.group.buttonClicked.connect(lambda button: self.changed.emit(self.value()))

    def value(self):
        return next((option for option, button in self.buttons.items() if button.isChecked()), '')

    def set_value(self, option):
        if option in self.buttons:
            self.buttons[option].setChecked(True)


class Segmented(Choice):
    """Options side by side. look: 'Segmented' (a setting, in a groove), 'Tabs' (a view, as
    underlined text) or 'Nav' (pages, one under the other)."""

    def __init__(self, options, current=None, look='Segmented'):
        super().__init__(QVBoxLayout() if look == 'Nav' else QHBoxLayout())
        self.setObjectName(look)
        layout = self.layout()
        margin = 3 if look == 'Segmented' else 0
        layout.setContentsMargins(margin, margin, margin, margin)
        layout.setSpacing({'Segmented': 2, 'Tabs': 18, 'Nav': 2}[look])
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        for option, text in options.items():
            button = QPushButton(text)
            button.setFocusPolicy(Qt.TabFocus)
            # Room for the checked state's semibold text, so nothing moves when it changes.
            bold = QFont(button.font())
            bold.setWeight(QFont.DemiBold)
            button.setMinimumWidth(QFontMetrics(bold).horizontalAdvance(text)+{'Segmented': 28, 'Tabs': 2, 'Nav': 30}[look])
            self.add(option, button)
        self.start(current)


class OptionRow(QAbstractButton):
    """A radio button with a line on what it does."""

    def __init__(self, text, note, palette):
        super().__init__()
        self.setText(text)
        self.note = note
        self.p = palette
        self.setAccessibleDescription(note)
        self.setFocusPolicy(Qt.TabFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.tight = False

    def sizeHint(self):
        return QSize(self._wide(), 46 if self.tight else 50)

    minimumSizeHint = sizeHint

    def _wide(self):
        return int(max(QFontMetricsF(font(10, QFont.DemiBold)).horizontalAdvance(self.text()),
                       QFontMetricsF(font(9)).horizontalAdvance(self.note)))+48

    def paintEvent(self, _):
        p, painter = self.p, QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if self.isChecked() or self.underMouse() or self.hasFocus():
            painter.setPen(QPen(QColor(p.text2), 1.5) if self.hasFocus() else Qt.NoPen)
            painter.setBrush(QColor(p.raised if self.isChecked() else mix(p.chrome, p.raised, .45)))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        centre = QPointF(19, self.height()/2-9)
        if self.isChecked():
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(p.accent))
            painter.drawEllipse(centre, 8, 8)
            painter.setBrush(QColor(p.raised))
            painter.drawEllipse(centre, 3.4, 3.4)
        else:
            painter.setPen(QPen(QColor(p.text2), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(centre, 7.2, 7.2)
        painter.setPen(QColor(p.text if self.isEnabled() else mix(p.text2, p.chrome, .45)))
        painter.setFont(font(10, QFont.DemiBold))
        painter.drawText(QRectF(37, centre.y()-10, self.width()-42, 20), Qt.AlignVCenter, self.text())
        painter.setPen(QColor(p.text2))
        painter.setFont(font(9))
        painter.drawText(QRectF(37, centre.y()+9, self.width()-42, 18), Qt.AlignVCenter, self.note)


class OptionList(Choice):
    """Options one under the other, each with its note: {value: (name, note)}."""

    def __init__(self, options, palette):
        super().__init__(QVBoxLayout())
        self.layout().setContentsMargins(0, 0, 0, 0)
        self.layout().setSpacing(0)
        for option, (text, note) in options.items():
            self.add(option, OptionRow(text, note, palette))
        self.start(None)

    def set_palette(self, p):
        for button in self.buttons.values():
            button.p = p
            button.update()

    def set_tight(self, tight):
        for button in self.buttons.values():
            if button.tight != tight:
                button.tight = tight
                button.updateGeometry()


def draw_bus(painter, centre, r, colour):
    pen = QPen(QColor(colour), max(1.4, r*.17))
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    body = QRectF(centre.x()-r*.8, centre.y()-r*.85, r*1.6, r*1.45)
    painter.drawRoundedRect(body, r*.28, r*.28)
    painter.drawLine(QPointF(body.left(), centre.y()), QPointF(body.right(), centre.y()))
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(colour))
    for dx in (-.45, .45):
        painter.drawEllipse(QPointF(centre.x()+r*dx, centre.y()+r*.3), r*.13, r*.13)
        painter.drawRoundedRect(QRectF(centre.x()+r*dx-r*.16, body.bottom()-1, r*.32, r*.3), 2, 2)


def draw_snowflake(painter, centre, r, colour):
    pen = QPen(QColor(colour), max(1.4, r*.17))
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    for k in range(6):
        a = math.radians(90+60*k)
        painter.drawLine(centre, QPointF(centre.x()+r*math.cos(a), centre.y()-r*math.sin(a)))
        mid = QPointF(centre.x()+r*.55*math.cos(a), centre.y()-r*.55*math.sin(a))
        for side in (-1, 1):
            b = a+side*math.radians(40)
            painter.drawLine(mid, QPointF(mid.x()+r*.32*math.cos(b), mid.y()-r*.32*math.sin(b)))


class GameSwitch(QWidget):
    """The game to play, in the middle of the top bar: the chosen half is raised, its icon in
    the accent. The arrow keys switch it too."""
    changed = Signal(str)
    GAMES = (('desert_bus', draw_bus), ('snow_day', draw_snowflake))
    PAD = 3

    def __init__(self, palette, current='desert_bus', parent=None):
        super().__init__(parent)
        self.p = palette
        self.current = current
        self.setFixedHeight(40)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAccessibleName(tr('main.game'))
        self.setFixedWidth(int(sum(self._widths())+3*self.PAD))

    def _widths(self):
        return [QFontMetricsF(font(10, QFont.DemiBold)).horizontalAdvance(tr('game.'+game))+62 for game, _ in self.GAMES]

    def set_palette(self, palette):
        self.p = palette
        self.update()

    def set_value(self, game):
        self.current = game
        self.setAccessibleDescription(tr('game.'+game))
        self.update()

    def _halves(self):
        boxes, x = [], float(self.PAD)
        for width in self._widths():
            boxes.append(QRectF(x, self.PAD, width, self.height()-2*self.PAD))
            x += width+self.PAD
        return boxes

    def _choose(self, game):
        if game != self.current:
            self.set_value(game)
            self.changed.emit(game)

    def mousePressEvent(self, event):
        for (game, _), box in zip(self.GAMES, self._halves()):
            if box.contains(event.position()):
                self._choose(game)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            self._choose(self.GAMES[event.key() == Qt.Key_Right][0])
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _):
        p, painter = self.p, QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(p.text2), 1.5) if self.hasFocus() else Qt.NoPen)
        painter.setBrush(QColor(p.sunken))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.8, .8, -.8, -.8), 9, 9)
        for (game, icon), box in zip(self.GAMES, self._halves()):
            chosen = game == self.current
            if chosen:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(p.raised))
                painter.drawRoundedRect(box, 7, 7)
            name = tr('game.'+game)
            face = font(10, QFont.DemiBold if chosen else QFont.Normal)
            start = box.center().x()-(QFontMetricsF(face).horizontalAdvance(name)+26)/2
            icon(painter, QPointF(start+8, box.center().y()), 8, p.accent if chosen else p.text2)
            painter.setFont(face)
            painter.setPen(QColor(p.text if chosen else p.text2))
            painter.drawText(QRectF(start+26, box.top(), box.width(), box.height()), Qt.AlignVCenter, name)


class KeyButton(QAbstractButton):
    """F1, F2 or F3 as a key to press: raised while it does something, held down while the
    piece plays (F1), an outline while it does nothing."""

    def __init__(self, key, icon, text, palette, primary=False):
        super().__init__()
        self.key, self.icon_name = key, icon
        self.p = palette
        self.primary = primary
        self.setText(text)
        self.setAccessibleName(f'{text} {key}')
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.held = False
        width = max(QFontMetricsF(font(10, QFont.DemiBold)).horizontalAdvance(name) for name in (text, tr('main.resume')))
        self.setFixedSize(int(max(100 if primary else 80, width+44)), 54)

    def set_palette(self, p):
        self.p = p
        self.update()

    def set_face(self, icon, text):
        if (icon, text) != (self.icon_name, self.text()):
            self.icon_name = icon
            self.setText(text)
            self.setAccessibleName(f'{text} {self.key}')
            self.update()

    def set_held(self, held):
        if held != self.held:
            self.held = held
            self.update()

    def paintEvent(self, _):
        p, painter = self.p, QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        live = self.isEnabled() or self.held
        down = self.held or self.isDown()
        face = box.adjusted(0, 3 if down else 0, 0, 0 if down else -4)
        fill, edge, ink = (p.accent, p.edge, p.on_accent) if self.primary else (p.raised, p.cap_edge, p.text)
        if live:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(edge))
            painter.drawRoundedRect(box, 10, 10)
            painter.setBrush(QColor(mix(fill, ink, .07) if self.underMouse() and not self.held else fill))
            painter.drawRoundedRect(face, 10, 10)
        else:
            painter.setPen(QPen(QColor(p.line), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(face, 10, 10)
            ink = p.text2
        if self.hasFocus():
            painter.setPen(QPen(QColor(ink), 1.4))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(face.adjusted(3, 3, -3, -3), 7, 7)
        painter.setPen(QColor(ink if self.primary or not live else p.text2))
        painter.setFont(font(8.5, QFont.DemiBold))
        painter.drawText(QRectF(face.left()+11, face.top()+5, 40, 15), Qt.AlignVCenter, self.key)
        painter.setPen(QColor(ink))
        painter.setFont(icon_font(12))
        painter.drawText(QRectF(face.left()+11, face.top()+21, 14, 20), Qt.AlignCenter, GLYPHS[self.icon_name])
        painter.setFont(font(10, QFont.DemiBold))
        painter.drawText(QRectF(face.left()+30, face.top()+21, face.width()-30, 20), Qt.AlignVCenter, self.text())


class Switch(QCheckBox):
    """An on / off setting; its row says what it is."""

    def __init__(self, name, palette):
        super().__init__()
        self.p = palette
        self.setAccessibleName(name)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(38, 22)
        self.setFocusPolicy(Qt.TabFocus)

    def set_palette(self, p):
        self.p = p
        self.update()

    def hitButton(self, _):
        return True

    def paintEvent(self, _):
        p, painter = self.p, QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor(p.text2), 1.5))
        painter.setBrush(QColor(p.text) if self.isChecked() else Qt.NoBrush)
        painter.drawRoundedRect(box, box.height()/2, box.height()/2)
        if self.hasFocus():
            painter.setPen(QPen(QColor(p.chrome), 1))
            painter.drawRoundedRect(box.adjusted(2, 2, -2, -2), box.height()/2-2, box.height()/2-2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.chrome if self.isChecked() else p.text2))
        painter.drawEllipse(QPointF(box.right()-10 if self.isChecked() else box.left()+10, box.center().y()), 6, 6)


class Dot(QWidget):
    """The mark before the status line."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(8, 14)
        self.colour = '#000000'

    def set_colour(self, colour):
        self.colour = colour
        self.update()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self.colour))
        painter.drawEllipse(QPointF(4, 7.5), 3.5, 3.5)


def draw_key(painter, rect, text, p, edge=None, fill=None, ink=None, size=10):
    """A key cap: edge is its lower side (a string's colour), fill the face when it is lit."""
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(edge or p.cap_edge))
    painter.drawRoundedRect(rect, 6, 6)
    face = rect.adjusted(0, 0, 0, -max(3., rect.height()*.12))
    painter.setBrush(QColor(fill or p.raised))
    painter.drawRoundedRect(face, 6, 6)
    painter.setPen(QColor(ink or p.text))
    painter.setFont(font(size, QFont.DemiBold))
    painter.drawText(face, Qt.AlignCenter, text)


def app_icon():
    """The logo (logo.svg), rendered at each icon size so it stays sharp."""
    renderer = QSvgRenderer(str(LOGO))
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(pixmap)
    return icon
