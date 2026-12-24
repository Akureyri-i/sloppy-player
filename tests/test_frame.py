"""The program's own title bars: what Windows is told about them, and that opening a window
opens just that window. No window is shown."""
import ctypes
from ctypes import wintypes
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget

from guitar_player.arrange import arrange
from guitar_player.model import Config
from guitar_player.playback import KeyboardDriver, Player
from guitar_player.prefs import Preferences
from guitar_player.qt import frame
from guitar_player.qt.app import application
from guitar_player.qt.controller import Controller
from guitar_player.qt.frame import MessageDialog
from guitar_player.qt.settings import SettingsWindow
from guitar_player.qt.theme import palette
from guitar_player.qt.window import MainWindow
from tests.test_core import note, song


class ShownWindows(QObject):
    """Every widget shown as a window of its own."""

    def __init__(self):
        super().__init__()
        self.names = []

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Show and isinstance(widget, QWidget) and widget.isWindow():
            self.names.append(type(widget).__name__)
        return False


class OneWindowTest(unittest.TestCase):
    def test_opening_a_window_flashes_no_other(self):
        app = application()
        watch = ShownWindows()
        with tempfile.TemporaryDirectory() as folder:
            app.installEventFilter(watch)
            try:
                c = Controller(preferences=Preferences(Path(folder)/'prefs.json'),
                               player=Player(driver=KeyboardDriver(MagicMock()), focus_check=lambda: True),
                               audio=MagicMock(playing=False, position=0., error='', kind='default', soundfont=None),
                               global_hotkeys=False, focus_check=lambda: True, preload_model=False)
                self.assertEqual(watch.names, [])
                c.song = song([note(i, 60+i, start=i*.2) for i in range(8)])
                c.digest = 'digest'
                c._arranged(arrange(c.song, Config(arranger='legacy')))
                for name, open_ in (('SettingsWindow', c.open_settings), ('ListenWindow', c.open_listen),
                                    ('SheetDialog', c.paste_sheet), ('SnowSetupDialog', c.open_snow_setup)):
                    watch.names.clear()
                    open_()
                    self.assertEqual(watch.names, [name])
                c.close()
                c.window.deleteLater()
            finally:
                app.removeEventFilter(watch)


@unittest.skipUnless(sys.platform == 'win32', 'Windows only')
class TitleBarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def show(self, window):
        self.addCleanup(window.deleteLater)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        self.app.processEvents()
        return window

    def fit(self, window):
        """Windows' own window as large as the widget: Qt leaves it alone while it is not shown
        on the screen. The sides keep their sizing border; the top must not add anything."""
        if self.app.platformName() != 'windows':
            self.skipTest('needs real windows, not QT_QPA_PLATFORM=offscreen')
        ratio, border = window.devicePixelRatioF(), window._grip(int(window.winId()), True)
        ctypes.windll.user32.SetWindowPos(wintypes.HWND(int(window.winId())), None, 0, 0, round(window.width()*ratio)+2*border,
                                          round(window.height()*ratio)+border, 0x16)      # no move, no activation
        self.app.processEvents()
        return window

    def client_size(self, window):
        rect = wintypes.RECT()
        ctypes.windll.user32.GetClientRect(wintypes.HWND(int(window.winId())), ctypes.byref(rect))
        ratio = window.devicePixelRatioF()
        return round(rect.right/ratio), round(rect.bottom/ratio)

    def hit(self, window, x, y):
        """What Windows is told is at that place of the window."""
        origin, ratio = wintypes.POINT(0, 0), window.devicePixelRatioF()
        hwnd = int(window.winId())
        frame.user32.ClientToScreen(hwnd, ctypes.byref(origin))
        msg = wintypes.MSG(hwnd, frame.WM_NCHITTEST, 0, (round(origin.y+y*ratio) & 0xffff) << 16 | round(origin.x+x*ratio) & 0xffff)
        return window._hit(msg)

    def over(self, window, child):
        at = child.mapTo(window, child.rect().center())
        return self.hit(window, at.x(), at.y())

    def test_the_whole_window_is_ours(self):
        for window in (MainWindow(palette()), SettingsWindow(palette())):
            self.fit(self.show(window))
            self.assertEqual(self.client_size(window), (window.width(), window.height()))     # no title bar taken off

    def test_the_top_bar_moves_the_window_and_its_controls_work(self):
        w = self.show(MainWindow(palette()))
        w.set_song('A piece', '2 tracks')
        self.fit(w)
        minimise, maximise, close = w.window_buttons.buttons
        beside = w.game_switch.mapTo(w, QPoint(-20, 20))
        self.assertEqual(self.hit(w, beside.x(), beside.y()), frame.HTCAPTION)
        self.assertEqual(self.over(w, w.title), frame.HTCAPTION)
        self.assertEqual(self.over(w, maximise), frame.HTMAXBUTTON)
        for control in (w.game_switch, w.open_button, w.paste_button, w.settings_button, minimise, close):
            self.assertEqual(self.over(w, control), frame.HTCLIENT, control)
        self.assertEqual(self.hit(w, 400, 300), frame.HTCLIENT)
        self.assertEqual([self.hit(w, x, 1) for x in (2, 400, w.width()-2)], [frame.HTTOPLEFT, frame.HTTOP, frame.HTTOPRIGHT])
        # A name that was cut keeps the mouse for its tooltip.
        w.set_song('A very long name '*12)
        self.app.processEvents()
        self.assertEqual(self.over(w, w.title), frame.HTCLIENT)

    def test_the_window_buttons(self):
        w = self.show(MainWindow(palette()))
        minimise, maximise, close = w.window_buttons.buttons
        self.assertEqual(maximise.height(), 60)                 # up to the edge of the screen
        with patch.object(w, 'showMaximized') as grow:
            w.toggle_maximised()
        grow.assert_called_once()
        w.window_buttons.show_state(True)
        self.assertEqual((maximise.icon_name, maximise.accessibleName()), ('restore', '向下还原'))
        QTest.mouseClick(close, Qt.LeftButton)
        self.assertFalse(w.isVisible())
        s = self.show(SettingsWindow(palette()))
        self.assertEqual(len(s.window_buttons.buttons), 1)      # a dialog only closes
        QTest.mouseClick(s.window_buttons.buttons[0], Qt.LeftButton)
        self.assertFalse(s.isVisible())

    def test_a_message_shows_all_its_text(self):
        from guitar_player.i18n import tr
        for key in ('error.midi.type2', 'error.keys_blocked', 'calibration.message'):
            d = self.show(MessageDialog(palette(), 'Title', tr(key)))
            words = next(w for w in d.body.children() if getattr(w, 'text', None) and w.text() == tr(key))
            self.assertGreaterEqual(words.height(), words.heightForWidth(words.width()), key)
            self.assertLessEqual(words.geometry().bottom(), d.body.height())


if __name__ == '__main__':
    unittest.main()
