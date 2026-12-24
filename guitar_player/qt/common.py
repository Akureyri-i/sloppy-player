"""Small widget helpers shared by the windows."""
from __future__ import annotations

import time

from PySide6.QtCore import QCoreApplication, QEventLoop, QRect, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication, QIcon, QPainter, QPainterPath, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFrame, QLabel, QListView, QPushButton, QSizePolicy, QSlider,
                               QSpinBox)

from .theme import font_families, mix
from .winstyle import round_corners

ICON_FONTS = ('Segoe Fluent Icons', 'Segoe MDL2 Assets')
GLYPHS = {'play': '\uf5b0', 'pause': '\uf8ae', 'stop': '\ue73b', 'listen': '\ue767', 'open': '\ue838',
          'settings': '\ue713', 'export': '\ue896', 'restart': '\ue72c', 'copy': '\ue8c8', 'paste': '\ue77f',
          'minimise': '\ue921', 'maximise': '\ue922', 'restore': '\ue923',
          'close': '\ue8bb'}


def icon_font(size):
    f = QFont(list(ICON_FONTS))
    f.setPixelSize(size)
    return f


def glyph_icon(name, colour, size=16, off=None):
    """Icon-font glyph rendered at device resolution, so it stays sharp at 150 %;
    off: its colour on a disabled button."""
    icon = QIcon()
    for mode, ink in ((QIcon.Normal, colour), (QIcon.Disabled, off or colour)):
        for ratio in (1, 1.25, 1.5, 2):
            pixmap = QPixmap(int(size*ratio), int(size*ratio))
            pixmap.setDevicePixelRatio(ratio)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.TextAntialiasing)
            painter.setFont(icon_font(size-1))
            painter.setPen(QColor(ink))
            painter.drawText(QRect(0, 0, size, size), Qt.AlignCenter, GLYPHS[name])
            painter.end()
            icon.addPixmap(pixmap, mode)
    return icon


def label(text='', role=None):
    widget = QLabel(text)
    if role:
        widget.setProperty('role', role)
    return widget


def rule():
    """A hairline between two groups."""
    line = QFrame(objectName='Rule')
    line.setFixedHeight(1)
    return line


def tabular_font(size=9):
    f = QFont(font_families())
    f.setPointSizeF(size)
    f.setFeature(QFont.Tag('tnum'), 1)
    return f


class LinkLabel(QLabel):
    """Underlined text that acts as a link; wraps, unlike a button. Tab reaches it."""
    clicked = Signal()

    def __init__(self, text=''):
        super().__init__(text)
        self.setProperty('role', 'link')
        self.setWordWrap(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)


def plain_start(window):
    """The window itself has the focus until Tab is pressed (or its bare ground clicked), so
    that no control opens with the focus ring. Buttons take the focus by Tab alone."""
    window.setFocusPolicy(Qt.ClickFocus)
    window.setFocus()


class IconButton(QPushButton):
    """Push button whose icon follows the palette. kind: 'primary' (the accent), 'key' (its
    text and icon in the accent), 'icon' (icon only: name says what it does)."""

    def __init__(self, text='', kind=None, icon=None, name=''):
        super().__init__()
        self.icon_name = icon
        self.set_text(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        if kind:
            self.setProperty('kind', kind)
        if name:
            self.setToolTip(name)
            self.setAccessibleName(name)
        self.setIconSize(QSize(16, 16))

    def set_text(self, text):
        self.setText(' '+text if self.icon_name and text else text)

    def set_icon(self, name):
        self.icon_name = name

    def set_kind(self, kind):
        self.setProperty('kind', kind)
        self.style().unpolish(self)
        self.style().polish(self)

    def set_palette(self, p):
        kind = self.property('kind')
        if self.icon_name:
            colour = p.on_accent if kind == 'primary' else p.text
            self.setIcon(glyph_icon(self.icon_name, colour, off=mix(p.text2, p.chrome, .45)))


class ComboBox(QComboBox):
    """Style sheets hide Fusion's arrow; draw a chevron in the palette colour. The wheel is
    left to the page around it."""

    def __init__(self, palette, items=()):
        super().__init__()
        self.p = palette
        self.setCursor(Qt.PointingHandCursor)
        # A plain list view lets the style sheet pad and round each item.
        self.setView(QListView())
        self.addItems(list(items))

    def set_palette(self, p):
        self.p = p
        self.update()

    def wheelEvent(self, event):
        event.ignore()

    def showPopup(self):
        super().showPopup()
        popup = self.view().window()
        popup.setMinimumWidth(self.width())
        round_corners(popup)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(self.p.text2), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        x, y = self.width()-20, self.height()/2
        path = QPainterPath()
        path.moveTo(x-4.5, y-2)
        path.lineTo(x, y+2.5)
        path.lineTo(x+4.5, y-2)
        painter.drawPath(path)


def copy_text(text):
    """Put text on the clipboard. Right after a copy another program (Windows clipboard
    history) opens the clipboard to fetch it, and a copy made then is lost without an
    error from Qt: read it back and copy again."""
    clipboard = QGuiApplication.clipboard()
    for _ in range(40):
        clipboard.setText(text)
        QCoreApplication.processEvents(QEventLoop.ExcludeUserInputEvents)      # lets the other one fetch
        if clipboard.text() == text:
            return
        time.sleep(.025)


class Slider(QSlider):
    """Horizontal slider that leaves the wheel to the panel it scrolls with: scrolling past
    it must not change the setting. centred: the groove is not filled up to the handle."""

    def __init__(self, centred=False):
        super().__init__(Qt.Horizontal)
        self.setProperty('centred', centred)

    def wheelEvent(self, event):
        event.ignore()


class ValueBox(QDoubleSpinBox):
    """Number box that leaves the wheel to the panel around it, like Slider."""

    def wheelEvent(self, event):
        event.ignore()


class NumberBox(QSpinBox):
    def wheelEvent(self, event):
        event.ignore()


class ElidedLabel(QLabel):
    """One line, cut with an ellipsis where it ends; the full text is then the tooltip. keep:
    what follows the last such separator is never cut."""

    def __init__(self, text='', role=None, keep=None):
        super().__init__()
        if role:
            self.setProperty('role', role)
        self.full, self.keep = '', keep
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.set_full_text(text)

    def set_full_text(self, text):
        self.full = text
        self._elide()

    def resizeEvent(self, event):
        self._elide()
        super().resizeEvent(event)

    def _elide(self):
        self.ensurePolished()
        metrics, text, tail = QFontMetrics(self.font()), self.full, ''
        if self.keep and self.keep in text:
            text, tail = text.rsplit(self.keep, 1)
            tail = self.keep+tail
        shown = metrics.elidedText(text, Qt.ElideRight, max(20, self.width()-metrics.horizontalAdvance(tail)))+tail
        self.setText(shown)
        self.setToolTip(self.full if shown != self.full else '')
