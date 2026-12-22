"""Small reusable controls: segmented switch, game switch, round player buttons, keycap, app icon."""
from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QFontMetricsF, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton, QWidget

from ..i18n import tr
from .common import glyph_icon
from .theme import PALETTES, font_families, game_palette, mix

LOGO = Path(__file__).with_name('logo.svg')


class Segmented(QFrame):
    """Mutually exclusive options {value: shown text}; emits the chosen value."""
    changed = Signal(str)

    def __init__(self, options, current=None, parent=None, accent=False):
        super().__init__(parent)
        self.setObjectName('Segmented')
        if accent:              # the chosen option filled with the accent colour (a setting, not a view)
            self.setProperty('accent', 'true')
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        self.group = QButtonGroup(self)
        self.buttons = {}
        for option, text in options.items():
            button = QPushButton(text)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            # Wide enough for the checked state's semibold text (style sheet: padding 14px, border 1px).
            bold = QFont(button.font())
            bold.setWeight(QFont.DemiBold)
            button.setMinimumWidth(QFontMetrics(bold).horizontalAdvance(text) + 30)
            self.group.addButton(button)
            layout.addWidget(button)
            self.buttons[option] = button
        self.set_value(current or next(iter(options)))
        self.group.buttonClicked.connect(lambda button: self.changed.emit(self.value()))

    def value(self):
        return next((option for option, button in self.buttons.items() if button.isChecked()), '')

    def set_value(self, option):
        if option in self.buttons:
            self.buttons[option].setChecked(True)


def draw_bus(painter, centre, r, colour):
    pen = QPen(QColor(colour), max(1.4, r*.13))
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    body = QRectF(centre.x()-r*.8, centre.y()-r*.85, r*1.6, r*1.45)
    painter.drawRoundedRect(body, r*.28, r*.28)
    painter.drawLine(QPointF(body.left(), centre.y()), QPointF(body.right(), centre.y()))
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(colour))
    for dx in (-.45, .45):
        painter.drawEllipse(QPointF(centre.x()+r*dx, centre.y()+r*.3), r*.12, r*.12)
        painter.drawRoundedRect(QRectF(centre.x()+r*dx-r*.16, body.bottom()-1, r*.32, r*.3), 2, 2)


def draw_snowflake(painter, centre, r, colour):
    pen = QPen(QColor(colour), max(1.4, r*.14))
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
    """The game to play, in the middle of the top bar: two halves with the game's icon.
    The chosen half is raised and takes that game's colour (Desert Bus: the palette's
    accent; Snowday: its ice blue)."""
    changed = Signal(str)
    GAMES = (('desert_bus', draw_bus), ('snow_day', draw_snowflake))
    PAD = 4

    def __init__(self, palette, current='desert_bus', parent=None):
        super().__init__(parent)
        self.p = palette
        self.current = current
        self.setFixedHeight(46)
        self.setCursor(Qt.PointingHandCursor)
        self._fit()

    def _font(self, chosen):
        f = QFont(font_families())
        f.setPointSizeF(10.5)
        f.setWeight(QFont.Bold if chosen else QFont.Normal)
        return f

    def _widths(self):
        return [QFontMetricsF(self._font(True)).horizontalAdvance(tr('game.'+game))+66 for game, _ in self.GAMES]

    def _fit(self):
        self.setFixedWidth(int(sum(self._widths())+2*self.PAD+self.PAD))

    def set_palette(self, palette):
        self.p = palette
        self.update()

    def set_value(self, game):
        self.current = game
        self.update()

    def _halves(self):
        boxes, x = [], float(self.PAD)
        for width in self._widths():
            boxes.append(QRectF(x, self.PAD, width, self.height()-2*self.PAD))
            x += width+self.PAD
        return boxes

    def mousePressEvent(self, event):
        for (game, _), box in zip(self.GAMES, self._halves()):
            if box.contains(event.position()) and game != self.current:
                self.set_value(game)
                self.changed.emit(game)

    def paintEvent(self, _):
        p = self.p
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(mix(p.bg, p.text, .10 if p.dark else .06)))
        painter.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 12, 12)
        for (game, icon), box in zip(self.GAMES, self._halves()):
            colour = game_palette(PALETTES[p.name], game).accent
            chosen = game == self.current
            if chosen:
                shadow = QColor('#000000')
                shadow.setAlphaF(.10 if not p.dark else .3)
                painter.setBrush(shadow)
                painter.drawRoundedRect(box.translated(0, 1), 9, 9)
                painter.setBrush(QColor(p.surface))
                painter.drawRoundedRect(box, 9, 9)
            name = tr('game.'+game)
            font = self._font(chosen)
            width = QFontMetricsF(font).horizontalAdvance(name)
            start = box.center().x()-(width+28)/2
            icon(painter, QPointF(start+9, box.center().y()), 9, colour if chosen else p.text2)
            painter.setFont(font)
            painter.setPen(QColor(colour if chosen else p.text2))
            painter.drawText(QRectF(start+26, box.top(), width+4, box.height()), Qt.AlignVCenter, name)
            painter.setPen(Qt.NoPen)


class RoundButton(QPushButton):
    """Icon-only round button of the player bar: 'play' is the large accent one."""

    def __init__(self, icon, kind='flat', tip=''):
        super().__init__()
        self.setObjectName('Round')
        self.setProperty('kind', kind)
        self.icon_name = icon
        size = 46 if kind == 'play' else 36
        self.setFixedSize(size, size)
        self.setIconSize(QSize(20, 20) if kind == 'play' else QSize(16, 16))
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tip)
        self.p = None

    def set_icon(self, name):
        self.icon_name = name
        if self.p:
            self.set_palette(self.p)

    def set_palette(self, p):
        self.p = p
        self.setIcon(glyph_icon(self.icon_name, p.on_accent if self.property('kind') == 'play' else p.text2,
                                20 if self.property('kind') == 'play' else 16))


class Keycap(QWidget):
    """Display-only rounded key with a shallow lower edge."""

    def __init__(self, text, palette, parent=None):
        super().__init__(parent)
        self.text = text
        self.palette_ = palette
        self.setFixedSize(34, 30)

    def set_palette(self, palette):
        self.palette_ = palette
        self.update()

    def paintEvent(self, _):
        p = self.palette_
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        body = QRectF(.5, .5, self.width()-1, self.height()-1)
        painter.setPen(QColor(p.border))
        painter.setBrush(QColor(p.border))
        painter.drawRoundedRect(body, 6, 6)
        face = QRectF(.5, .5, self.width()-1, self.height()-4)
        painter.setBrush(QColor(p.surface))
        painter.drawRoundedRect(face, 6, 6)
        font = QFont(font_families())
        font.setPointSizeF(9)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(p.accent))
        painter.drawText(face, Qt.AlignCenter, self.text)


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
