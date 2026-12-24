"""Windows without the system's title bar: the program's own top bar takes its place.

They stay ordinary Windows windows (title bar and sizing border in their style), so the
shadow, round corners, snapping, the system menu, animations and the taskbar work as in any
other. Only two of Windows' questions are answered here: how much of the window is ours (all
but the invisible sizing borders at the sides) and what is under the mouse (an empty part of
the top bar moves the window; its upper edge sizes it; the maximise button offers the snap
layouts of Windows 11).
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractButton, QDialog, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import tr
from .common import GLYPHS, IconButton, icon_font, label, plain_start
from .theme import mix
from .winstyle import tint_title_bar

WM_NCCALCSIZE, WM_NCHITTEST, WM_NCMOUSEMOVE, WM_NCLBUTTONDOWN, WM_NCLBUTTONUP, WM_NCMOUSELEAVE = (
    0x83, 0x84, 0xa0, 0xa1, 0xa2, 0x2a2)
HTCLIENT, HTCAPTION, HTMAXBUTTON, HTTOP, HTTOPLEFT, HTTOPRIGHT = 1, 2, 9, 12, 13, 14
SM_CXSIZEFRAME, SM_CYSIZEFRAME, SM_CXPADDEDBORDER = 32, 33, 92
TME_LEAVE, TME_NONCLIENT = 2, 16

user32 = ctypes.WinDLL('user32')
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.IsZoomed.argtypes = user32.GetDpiForWindow.argtypes = [wintypes.HWND]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('dwFlags', wintypes.DWORD), ('hwndTrack', wintypes.HWND),
                ('dwHoverTime', wintypes.DWORD)]


class WindowButton(QAbstractButton):
    """Minimise, maximise or close, as high as the bar it is in."""

    def __init__(self, icon, name, palette):
        super().__init__()
        self.p, self.icon_name = palette, icon
        self.hot = False                 # the mouse is over the maximise button (Windows tells)
        self.set_name(name)
        self.setFixedWidth(46)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.NoFocus)

    def set_name(self, name):
        self.setAccessibleName(name)
        self.setToolTip(name)

    def set_hot(self, hot):
        if hot != self.hot:
            self.hot = hot
            self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, _):
        p, painter = self.p, QPainter(self)
        ink = p.text if self.window().isActiveWindow() else p.text2
        if self.hot or self.underMouse():
            fill = '#c42b1c' if self.icon_name == 'close' else mix(p.chrome, p.text, .1)
            painter.fillRect(self.rect(), QColor(mix(fill, p.chrome, .2) if self.isDown() else fill))
            ink = '#ffffff' if self.icon_name == 'close' else p.text
        painter.setPen(QColor(ink))
        painter.setFont(icon_font(10))
        painter.drawText(QRectF(self.rect()), Qt.AlignCenter, GLYPHS[self.icon_name])


class WindowButtons(QWidget):
    """The buttons at the right end of a window's top bar; dialogs only close."""

    def __init__(self, window, palette, sizing=True):
        super().__init__()
        self.maximise = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.buttons = []
        if sizing:
            self.maximise = WindowButton('maximise', tr('window.maximise'), palette)
            minimise = WindowButton('minimise', tr('window.minimise'), palette)
            minimise.clicked.connect(window.showMinimized)
            self.maximise.clicked.connect(window.toggle_maximised)
            self.buttons += [minimise, self.maximise]
        close = WindowButton('close', tr('window.close'), palette)
        close.clicked.connect(window.close)
        self.buttons.append(close)
        for button in self.buttons:
            row.addWidget(button)

    def show_state(self, maximised):
        if self.maximise:
            self.maximise.icon_name = 'restore' if maximised else 'maximise'
            self.maximise.set_name(tr('window.restore' if maximised else 'window.maximise'))
        self.update()
        for button in self.buttons:
            button.update()

    def set_palette(self, p):
        for button in self.buttons:
            button.p = p
            button.update()


class Framed:
    """Mixed into a top-level widget. set_bar tells which part of it is the title bar."""
    top_bar = None
    window_buttons = None

    def set_bar(self, bar, buttons):
        self.top_bar, self.window_buttons = bar, buttons

    def start_size(self, width, height):
        """The size to open with. Windows has to know the window first: until then Qt adds the
        height of a title bar."""
        self.winId()
        self.resize(width, height)

    def toggle_maximised(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def tint(self, p):
        self.window_buttons.set_palette(p)
        tint_title_bar(self, p)

    # -- what Windows asks ----------------------------------------------
    def nativeEvent(self, kind, message):
        msg = wintypes.MSG.from_address(int(message))
        what = msg.message
        if what == WM_NCCALCSIZE and msg.wParam:
            rect = ctypes.cast(msg.lParam, ctypes.POINTER(wintypes.RECT))[0]
            top = rect.top
            user32.DefWindowProcW(msg.hWnd, what, msg.wParam, msg.lParam)
            # A maximised window reaches beyond the screen by its sizing border.
            rect.top = top+self._grip(msg.hWnd, True) if user32.IsZoomed(msg.hWnd) else top
            return True, 0
        if what == WM_NCHITTEST and self.top_bar:
            return True, self._hit(msg)
        if self.top_bar and self.window_buttons.maximise:
            button = self.window_buttons.maximise
            if what == WM_NCMOUSEMOVE:
                over = msg.wParam == HTMAXBUTTON
                if over and not button.hot:
                    track = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), TME_LEAVE | TME_NONCLIENT, msg.hWnd, 0)
                    user32.TrackMouseEvent(ctypes.byref(track))
                button.set_hot(over)
            elif what == WM_NCMOUSELEAVE:
                button.set_hot(False)
            elif what in (WM_NCLBUTTONDOWN, WM_NCLBUTTONUP) and msg.wParam == HTMAXBUTTON:
                if what == WM_NCLBUTTONUP:
                    button.set_hot(False)
                    self.toggle_maximised()
                return True, 0
        return False, 0

    @staticmethod
    def _grip(hwnd, padded=False):
        """Thickness of the sizing border, in the screen's pixels."""
        dpi = user32.GetDpiForWindow(hwnd)
        return (user32.GetSystemMetricsForDpi(SM_CYSIZEFRAME, dpi)
                + (user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi) if padded else 0))

    def _hit(self, msg):
        found = user32.DefWindowProcW(msg.hWnd, WM_NCHITTEST, msg.wParam, msg.lParam)
        if found != HTCLIENT:                      # the sizing borders outside our part
            return found
        origin = wintypes.POINT(0, 0)
        user32.ClientToScreen(msg.hWnd, ctypes.byref(origin))
        x = ctypes.c_short(msg.lParam & 0xffff).value-origin.x
        y = ctypes.c_short(msg.lParam >> 16 & 0xffff).value-origin.y
        ratio = self.devicePixelRatioF()
        if y < self._grip(msg.hWnd) and not self.isMaximized():
            corner = 2*self._grip(msg.hWnd, True)
            return HTTOPLEFT if x < corner else HTTOPRIGHT if x > self.width()*ratio-corner else HTTOP
        at = QPoint(int(x/ratio), int(y/ratio))
        if not self.top_bar.geometry().contains(self.top_bar.parentWidget().mapFrom(self, at)):
            return HTCLIENT
        child = self.childAt(at)
        if child is self.window_buttons.maximise and child is not None:
            return HTMAXBUTTON
        while child is not None and child is not self.top_bar:
            # A control, or a name that was cut: its tooltip needs the mouse (dragging it: mousePressEvent).
            if isinstance(child, WindowButton) or child.focusPolicy() != Qt.NoFocus or child.toolTip():
                return HTCLIENT
            child = child.parentWidget()
        return HTCAPTION

    # -- what Qt tells --------------------------------------------------
    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton and self._on_bar(event):
            self.windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, event):
        super().mouseDoubleClickEvent(event)
        if event.button() == Qt.LeftButton and self.window_buttons.maximise and self._on_bar(event):
            self.toggle_maximised()

    def _on_bar(self, event):
        return self.top_bar.rect().contains(self.top_bar.mapFrom(self, event.position().toPoint()))

    def changeEvent(self, event):
        super().changeEvent(event)
        if self.window_buttons and event.type() in (QEvent.WindowStateChange, QEvent.ActivationChange):
            self.window_buttons.show_state(self.isMaximized())


class Dialog(Framed, QDialog):
    """A dialog with its name and a close button in a bar at the top; its content goes into
    self.body."""

    def __init__(self, palette, title, parent=None):
        super().__init__(parent)
        self.setObjectName('Root')
        self.setWindowTitle(title)
        self.p = palette
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        bar = QWidget()
        bar.setFixedHeight(40)
        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 0, 0, 0)
        row.addWidget(label(title, 'value'), 1)
        buttons = WindowButtons(self, palette, sizing=False)
        row.addWidget(buttons)
        outer.addWidget(bar)
        self.body = QWidget()
        outer.addWidget(self.body, 1)
        self.set_bar(bar, buttons)

    def showEvent(self, event):
        super().showEvent(event)
        self.tint(self.p)


class MessageDialog(Dialog):
    """Something the user has to know: a sentence or two, and one button."""

    def __init__(self, palette, title, text, parent=None):
        super().__init__(palette, title, parent)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(20, 8, 20, 18)
        layout.setSpacing(18)
        words = label(text)
        words.setWordWrap(True)
        words.setTextInteractionFlags(Qt.TextSelectableByMouse)
        words.setFixedWidth(400)
        layout.addWidget(words)
        done = IconButton(tr('window.ok'), 'primary')
        done.setDefault(True)
        done.setMinimumWidth(88)
        done.clicked.connect(self.accept)
        layout.addWidget(done, 0, Qt.AlignRight)
        self.start_size(self.sizeHint().width(), self.sizeHint().height())
        plain_start(self)
