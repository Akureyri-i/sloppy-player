"""The score card used by both the main window and the listening window:
view switch, the game's views and the minimap seek bar. Desert Bus shows
notes / keys / keyboard; Snowday shows fretboard / tab / notes (snowview.py).
Each window owns its own panel, so their positions never affect each other.
The main window puts the minimap and the transport in its player bar (footer=False).
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy, QStackedLayout, QVBoxLayout, QWidget

from ..i18n import tr
from ..visual import VisualScore, fret_positions, song_steps
from .keyboardview import KeyboardView
from .scoreview import KEYS, NOTES, DetailView, Minimap, draw_cross, font
from .snowview import BOARD, TAB, FretboardView, TabView
from .theme import CUT, mix
from .widgets import Segmented

KEYBOARD = 'keyboard'
VIEWS = (BOARD, TAB, NOTES, KEYS, KEYBOARD)     # shown as tr('view.<view>')
GAME_VIEWS = {'desert_bus': (NOTES, KEYS, KEYBOARD), 'snow_day': (BOARD, TAB, NOTES)}
ORIGINAL, ARRANGED = 'original', 'arranged'


class MarkLegend(QWidget):
    """Key for the shading and change outlines in the notes view, and for the marks of
    the Snowday views: notes cut short (tab); the hand and the next step (fretboard)."""
    RANGE = (None, 'legend.range')
    MARKS = ((Qt.SolidLine, 'legend.moved'), (Qt.DashLine, 'legend.dropped'))
    SNOW = {TAB: (('cut', 'legend.cut'),), BOARD: (('hand', 'legend.hand'), ('next', 'legend.next_fret'))}
    SONG = {TAB: (('cut', 'legend.cut'),),
            BOARD: (('held', 'legend.held'), ('sounding', 'legend.sounding'), ('ring', 'legend.next_step'))}

    def __init__(self, palette):
        super().__init__()
        self.p = palette
        self.items = (self.RANGE,)
        self.setFixedHeight(24)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        # Hidden in the keys/keyboard views, it still holds the space, so the view
        # switch keeps the same size and place in every view.
        policy.setRetainSizeWhenHidden(True)
        self.setSizePolicy(policy)

    def set_marks(self, shown, view=NOTES, song=False, crosses=()):
        if view in self.SNOW:
            self.items = (self.SONG if song else self.SNOW)[view]
        else:
            self.items = (self.RANGE, *self.MARKS) if shown else (self.RANGE,)
        if crosses and view in (NOTES, TAB):
            played = any(c.played for c in crosses)
            self.items += (('x' if played else 'x-off', 'legend.x' if played else 'legend.x_off'),)
        self.update()

    def set_palette(self, p):
        self.p = p
        self.update()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setFont(font(9))
        metrics = painter.fontMetrics()
        x = self.width()
        for style, key in reversed(self.items):
            text = tr(key)
            width = metrics.horizontalAdvance(text)
            if x-width-30 < 0:
                break   # narrow window: show only the items that fit
            x -= width
            painter.setPen(QColor(self.p.text2))
            painter.drawText(QRectF(x, 0, width, self.height()), Qt.AlignVCenter, text)
            x -= 30
            ink = QColor(self.p.text2)
            if style == 'cut':
                painter.setPen(QPen(QColor(CUT[self.p.dark]), 1.4, Qt.DashLine))
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(QRectF(x, self.height()/2-4, 24, 8), 3, 3)
            elif style in ('x', 'x-off'):
                draw_cross(painter, x+17, self.height()/2, 4.5, self.p.text, style == 'x')
            elif style in ('next', 'hand'):
                painter.setPen(QPen(QColor(self.p.accent), 1.4, Qt.DashLine if style == 'next' else Qt.SolidLine))
                painter.setBrush(Qt.NoBrush if style == 'next' else QColor(mix(self.p.surface, self.p.accent, .14)))
                painter.drawRoundedRect(QRectF(x+8, 5, 14, self.height()-10), 4, 4)
            elif style in ('held', 'sounding', 'ring'):
                centre = QPointF(x+15, self.height()/2)
                if style == 'held':
                    painter.setPen(QPen(QColor(self.p.accent), 1.6))
                    painter.setBrush(QColor(mix(self.p.surface, self.p.accent, .14)))
                elif style == 'sounding':
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor(self.p.notes[3 % len(self.p.notes)]))
                else:
                    painter.setPen(QPen(QColor(self.p.accent), 1.4, Qt.DashLine))
                    painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(centre, 6.5, 6.5)
            elif style is None:
                # Same tint DetailView uses outside the playable range.
                ink = QColor(self.p.text)
                ink.setAlphaF(.06 if not self.p.dark else .09)
                painter.setPen(QPen(QColor(self.p.border), 1))
                painter.setBrush(ink)
                painter.drawRoundedRect(QRectF(x, self.height()/2-6, 24, 12), 3, 3)
            else:
                ink.setAlphaF(.7)
                painter.setPen(QPen(ink, 1.2, style))
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(QRectF(x, self.height()/2-4, 24, 8), 3, 3)
            x -= 16


class ScorePanel(QFrame):
    seek = Signal(float)
    view_changed = Signal(str)
    source_changed = Signal(str)

    def __init__(self, palette, show_source=False, footer=True, parent=None):
        super().__init__(parent, objectName='Card')
        self.p = palette
        self.show_source = show_source
        self.marks = VisualScore()
        self.position = 0.
        self.arrangement = None
        self.original = self.arranged = VisualScore()
        self.seekable = True
        self.game = 'desert_bus'
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        self.bar = QHBoxLayout()
        self.view_switch = Segmented({view: tr('view.'+view) for view in VIEWS}, current=NOTES)
        self.source_switch = Segmented({ARRANGED: tr('view.arranged'), ORIGINAL: tr('view.original')})
        self.bar.addWidget(self.view_switch)
        # The legend takes the free width and draws right-aligned.
        self.legend = MarkLegend(palette)
        self.bar.addWidget(self.legend, 1)
        self.bar.addWidget(self.source_switch)
        self.source_switch.setVisible(show_source)
        layout.addLayout(self.bar)
        self.detail = DetailView(palette)
        self.keyboard = KeyboardView(palette)
        self.board = FretboardView(palette)
        self.tab = TabView(palette)
        self.views = QStackedLayout()
        for view in (self.detail, self.keyboard, self.board, self.tab):
            self.views.addWidget(view)
        layout.addLayout(self.views, 1)
        self.minimap = Minimap(palette)
        self.transport = QHBoxLayout()
        self.transport.setSpacing(8)
        if footer:
            layout.addWidget(self.minimap)
            layout.addLayout(self.transport)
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

    def set_arrangement(self, arrangement, original, arranged, marks=None):
        self.arrangement = arrangement
        self.original, self.arranged = original, arranged
        self.marks = marks or VisualScore()
        self._refresh()

    def clear(self):
        self.arrangement = None
        self.original = self.arranged = self.marks = VisualScore()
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
        self.position = position
        for view in (self.detail, self.keyboard, self.board, self.tab):
            view.set_position(position)
        self._sync_minimap()

    # -- internals ------------------------------------------------------
    def _source_changed(self, source):
        self._refresh()
        self.source_changed.emit(source)

    def _refresh(self):
        original = self.show_source and self.source() == ORIGINAL
        notes = self.original if original else self.arranged
        bounds = self.arrangement.config.bounds if self.arrangement else (41, 84)
        tuning = self.arrangement.config.tuning if self.arrangement else None
        self.detail.set_scores(notes, self.arranged, bounds, show_range=bool(notes.notes),
                               marks=None if original else self.marks)
        if tuning:
            self.keyboard.set_score(self.arranged, tuning)
            self.board.set_score(self.arranged, tuning)
        else:
            self.keyboard.set_score(self.arranged)
        moves = fret_positions(self.arrangement)
        self.steps = song_steps(self.arrangement)
        self.board.set_moves(moves, self.steps)
        self.tab.set_tab(self.arranged, moves, self.board.tuning, self.steps)
        self.minimap.set_score(notes)
        self._sync_minimap()
        self._sync_legend()

    def _sync_legend(self):
        original = self.show_source and self.source() == ORIGINAL
        view = self.view()
        crosses = self.original.crosses if original else self.arranged.crosses
        self.legend.set_marks(bool(self.marks.notes) and not original, view, bool(self.steps), crosses)
        self.legend.setVisible(view in (NOTES, *MarkLegend.SNOW) and bool(self.arranged.notes or self.original.notes))

    def _window_changed(self, *_):
        self._sync_minimap()

    def _sync_minimap(self):
        view = self.views.currentWidget()
        window = view.time_window() if isinstance(view, DetailView) else (0., 0.)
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
