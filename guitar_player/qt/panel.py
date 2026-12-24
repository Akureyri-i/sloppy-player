"""The stage used by both the main window and the listening window: view tabs, legend and
the game's views. Desert Bus shows notes / keys / keyboard; Snowday shows fretboard / tab
/ notes (snowview.py). The minimap belongs to it too, but each window puts it in its own
player bar. Each window owns its own panel, so their positions never affect each other.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy, QStackedLayout, QVBoxLayout, QWidget

from ..i18n import tr
from ..model import GAMES
from ..visual import VisualScore, fret_positions, song_steps
from .keyboardview import KeyboardView
from .scoreview import KEYS, NOTES, DetailView, Minimap, draw_cross, draw_ring
from .snowview import BOARD, TAB, FretboardView, TabView
from .theme import CUT, readable_on
from .widgets import Segmented, font

KEYBOARD = 'keyboard'
VIEWS = (BOARD, TAB, NOTES, KEYS, KEYBOARD)     # shown as tr('view.<view>')
GAME_VIEWS = {'desert_bus': (NOTES, KEYS, KEYBOARD), 'snow_day': (BOARD, TAB, NOTES)}
ORIGINAL, ARRANGED = 'original', 'arranged'


class Legend(QWidget):
    """What the marks of the shown view mean; in the notes view also which colour is which
    string. A narrow window leaves out the last ones."""

    def __init__(self, palette):
        super().__init__()
        self.p = palette
        self.items = ()
        self.strings = ''
        self.setFixedHeight(24)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_items(self, items, strings=''):
        self.items, self.strings = tuple(items), strings
        self.update()

    def set_palette(self, p):
        self.p = p
        self.update()

    def paintEvent(self, _):
        p, painter = self.p, QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        text_font = font(9)
        painter.setFont(text_font)
        metrics = painter.fontMetrics()
        keys = 21*len(self.strings)+14 if self.strings else 0
        widths = [metrics.horizontalAdvance(tr(key))+46 for _, key in self.items]
        shown = len(widths)
        while shown and keys+sum(widths[:shown]) > self.width():
            shown -= 1
        x, middle = self.width()-keys-sum(widths[:shown])+16., self.height()/2
        painter.setFont(font(8.5, QFont.DemiBold))
        for i, key in enumerate(self.strings):
            box = QRectF(x, middle-8, 18, 16)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(p.notes[i]))
            painter.drawRoundedRect(box, 4, 4)
            painter.setPen(QColor(readable_on(p.notes[i])))
            painter.drawText(box, Qt.AlignCenter, key.upper())
            x += 21
        x += 14 if self.strings else 0
        painter.setFont(text_font)
        for (mark, key), width in zip(self.items[:shown], widths):
            self._mark(painter, mark, QPointF(x+10, middle))
            painter.setPen(QColor(p.text2))
            painter.drawText(QRectF(x+26, 0, width, self.height()), Qt.AlignVCenter, tr(key))
            x += width

    def _mark(self, painter, mark, c):
        p = self.p
        bar = QRectF(c.x()-10, c.y()-4, 20, 8)
        painter.setBrush(Qt.NoBrush)
        if mark in ('sounding', 'sounding-dot'):
            box = QRectF(c.x()-7, c.y()-3.5, 14, 7) if mark == 'sounding' else QRectF(c.x()-4.5, c.y()-4.5, 9, 9)
            draw_ring(painter, box, 3 if mark == 'sounding' else 4.5, p, p.stage, width=1.8, gap=1.4)
            painter.setBrush(QColor(p.text2))
            painter.drawRoundedRect(box, box.height()/2, box.height()/2)
        elif mark in ('held', 'next'):
            pen = QPen(QColor(p.text if mark == 'held' else p.text2), 1.6)
            if mark == 'next':
                pen.setDashPattern([2.2, 1.7])
            painter.setPen(pen)
            painter.drawEllipse(c, 6, 6)
        elif mark == 'hand':
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(p.faint))
            painter.drawRoundedRect(QRectF(c.x()-5, c.y()-8, 10, 16), 3, 3)
        elif mark in ('x', 'x-off'):
            draw_cross(painter, c.x(), c.y(), 4.5, p.text, mark == 'x')
        elif mark == 'cut':
            painter.setPen(QPen(QColor(CUT[p.dark]), 1.4, Qt.DashLine))
            painter.drawRoundedRect(bar, 3, 3)
        elif mark == 'cut-cross':
            draw_cross(painter, c.x(), c.y(), 4.5, CUT[p.dark])
        else:
            painter.setPen(QPen(QColor(p.text2), 1.3, Qt.DashLine if mark == 'dropped' else Qt.SolidLine))
            painter.drawRoundedRect(bar, 3, 3)


class Countdown(QWidget):
    """Over the stage before a performance: the seconds left and what to do meanwhile."""

    def __init__(self, palette, parent):
        super().__init__(parent)
        self.p = palette
        self.seconds = 0
        self.hide()

    def show_seconds(self, seconds):
        """seconds: whole seconds left; 0 hides it."""
        if seconds != self.seconds:
            self.seconds = seconds
            self.setVisible(bool(seconds))
            self.raise_()
            self.update()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self.p.stage))
        middle = self.height()/2
        painter.setPen(QColor(self.p.text))
        painter.setFont(font(84, QFont.DemiBold))
        painter.drawText(QRectF(0, middle-120, self.width(), 130), Qt.AlignCenter, str(self.seconds))
        painter.setFont(font(14, QFont.DemiBold))
        painter.drawText(QRectF(0, middle+18, self.width(), 30), Qt.AlignCenter, tr('main.switch_to_roblox'))
        painter.setPen(QColor(self.p.text2))
        painter.setFont(font(10))
        painter.drawText(QRectF(0, middle+48, self.width(), 24), Qt.AlignCenter, tr('main.cancel_hint'))


class ScorePanel(QFrame):
    seek = Signal(float)
    view_changed = Signal(str)
    source_changed = Signal(str)

    def __init__(self, palette, show_source=False, parent=None):
        super().__init__(parent, objectName='Stage')
        self.p = palette
        self.show_source = show_source
        self.marks = VisualScore()
        self.position = 0.
        self.arrangement = None
        self.original = self.arranged = VisualScore()
        self.seekable = True
        self.game = 'desert_bus'
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.bar = QHBoxLayout()
        self.bar.setContentsMargins(20, 0, 20, 0)
        self.bar.setSpacing(16)
        self.view_switch = Segmented({view: tr('view.'+view) for view in VIEWS}, current=NOTES, look='Tabs')
        self.source_switch = Segmented({ARRANGED: tr('view.arranged'), ORIGINAL: tr('view.original')})
        self.bar.addWidget(self.view_switch)
        self.legend = Legend(palette)
        self.bar.addWidget(self.legend, 1)
        self.bar.addWidget(self.source_switch)
        if not show_source:
            self.source_switch.hide()
        layout.addLayout(self.bar)
        self.detail = DetailView(palette)
        self.keyboard = KeyboardView(palette)
        self.board = FretboardView(palette)
        self.tab = TabView(palette)
        self.views = QStackedLayout()
        layout.addLayout(self.views, 1)            # first: it shows a view the moment it gets one
        for view in (self.detail, self.keyboard, self.board, self.tab):
            self.views.addWidget(view)
        self.minimap = Minimap(palette)
        self.countdown = Countdown(palette, self)
        self.steps = None

        self.view_switch.changed.connect(self.set_view)
        self.source_switch.changed.connect(self._source_changed)
        self.minimap.seek.connect(self._seek)
        self.minimap.zoom.connect(self._zoom)
        self.minimap.edge.connect(self._edge)
        for view in (self.detail, self.tab):
            view.seek.connect(self._seek)
            view.window_changed.connect(self._window_changed)
        self.set_game(self.game, NOTES)

    # -- state ----------------------------------------------------------
    def set_palette(self, p):
        self.p = p
        for widget in (self.detail, self.keyboard, self.board, self.tab, self.minimap, self.legend):
            widget.set_palette(p)
        self.countdown.p = p

    def set_message(self, text):
        """What the score views say while they have nothing to show."""
        for view in (self.detail, self.tab):
            view.set_message(text)

    def set_arrangement(self, arrangement, original, arranged, marks=None):
        self.arrangement = arrangement
        self.original, self.arranged = original, arranged
        self.marks = marks or VisualScore()
        self._refresh()

    def view(self):
        return self.view_switch.value()

    def source(self):
        return self.source_switch.value()

    def set_game(self, game, view=None):
        """Offer the game's views and show one of them (the game's first if view is not one)."""
        self.game = game
        for option, button in self.view_switch.buttons.items():
            button.setVisible(option in GAME_VIEWS[game])
        self.set_view(view)

    def set_view(self, view):
        if view not in GAME_VIEWS[self.game]:
            view = GAME_VIEWS[self.game][0]
        self.view_switch.set_value(view)
        widget = {KEYBOARD: self.keyboard, BOARD: self.board, TAB: self.tab}.get(view, self.detail)
        self.views.setCurrentWidget(widget)
        if widget is self.detail:
            self.detail.set_mode(view)
        self._sync_minimap()
        self._sync_legend()
        self.view_changed.emit(view)

    def set_source(self, source):
        self.source_switch.set_value(source)
        self._refresh()

    def set_position(self, position):
        if position == self.position:
            return
        self.position = position
        for view in (self.detail, self.keyboard, self.board, self.tab):
            view.set_position(position)
        self._sync_minimap()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.countdown.resize(self.size())

    # -- internals ------------------------------------------------------
    def _source_changed(self, source):
        self._refresh()
        self.source_changed.emit(source)

    def _refresh(self):
        original = self.show_source and self.source() == ORIGINAL
        notes = self.original if original else self.arranged
        bounds = self.arrangement.config.bounds if self.arrangement else (41, 84)
        tuning = self.arrangement.config.tuning if self.arrangement else GAMES[self.game].tuning
        self.detail.set_scores(notes, self.arranged, bounds, show_range=bool(notes.notes),
                               marks=None if original else self.marks)
        self.keyboard.set_score(self.arranged, tuning)
        self.board.set_score(self.arranged, tuning)
        moves = fret_positions(self.arrangement)
        self.steps = song_steps(self.arrangement)
        self.board.set_moves(moves, self.steps)
        self.tab.set_tab(self.arranged, moves, self.board.tuning, self.steps)
        self.minimap.set_score(notes)
        self._sync_minimap()
        self._sync_legend()

    def _sync_legend(self):
        original = self.show_source and self.source() == ORIGINAL
        view, strings = self.view(), ''
        crosses = self.original.crosses if original else self.arranged.crosses
        cut = any(n.cut is not None for n in self.arranged.notes)
        items = []
        if view == NOTES:
            items = [('sounding', 'legend.sounding')]
            if not original:                      # the original's colours are its tracks
                strings = ''.join(GAMES[self.game].string_keys)
                kinds = {n.lane for n in self.marks.notes}
                items += [('moved', 'legend.moved')]*(0 in kinds)+[('dropped', 'legend.dropped')]*(1 in kinds)
        elif view == TAB:
            items = [('sounding', 'legend.sounding')]+[('cut', 'legend.cut')]*cut
        elif view == BOARD:
            items = [('sounding-dot', 'legend.sounding'), ('held', 'legend.held') if self.steps else ('hand', 'legend.hand'),
                     ('next', 'legend.next_step' if self.steps else 'legend.next_fret')]+[('cut-cross', 'legend.cut_short')]*cut
        if crosses and view in (NOTES, TAB):
            played = any(c.played for c in crosses)
            items.append(('x', 'legend.x') if played else ('x-off', 'legend.x_off'))
        if not (self.arranged.notes or self.original.notes):
            items, strings = [], ''
        self.legend.set_items(items, strings)

    def _window_changed(self, *_):
        self._sync_minimap()

    def _sync_minimap(self):
        view = self.views.currentWidget()
        window = view.time_window() if isinstance(view, DetailView) and self.minimap.score.notes else (0., 0.)
        self.minimap.set_position(self.position, window)

    def _zoom(self, factor):
        view = self.views.currentWidget()
        if isinstance(view, DetailView):
            view.zoom_by(factor)

    def _edge(self, side, t):
        view = self.views.currentWidget()
        if isinstance(view, DetailView):
            view.drag_edge(side, t)

    def _seek(self, position):
        if self.seekable:
            self.seek.emit(position)
