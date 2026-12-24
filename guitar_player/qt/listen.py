"""Listening window: check an arrangement by ear before playing it in the game.

It keeps its own position, separate from the main window's start point, and
remembers where you stopped for each song while the program is open.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ..i18n import tr
from ..sample_preview import CUSTOM, DEFAULT as DEFAULT_TIMBRE
from .common import ElidedLabel, IconButton, label, plain_start, tabular_font
from .frame import Framed, WindowButtons
from .panel import ARRANGED, KEYBOARD, ORIGINAL, ScorePanel
from .scoreview import KEYS, NOTES, clock
from .snowview import BOARD, TAB
from .widgets import Segmented, app_icon


class ListenWindow(Framed, QWidget):
    closed = Signal()
    started = Signal()
    timbre_chosen = Signal(str)       # sample_preview.DEFAULT or CUSTOM

    def __init__(self, audio, palette, parent=None):
        super().__init__(parent, Qt.Window)
        self.setObjectName('Root')
        self.setWindowTitle(tr('listen.title'))
        self.setWindowIcon(app_icon())
        self.audio = audio
        self.p = palette
        self.arrangement = None
        self.position = 0.
        self._was_playing = False
        self._resume_after_seek = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        head = QWidget()
        head.setFixedHeight(60)
        top = QHBoxLayout(head)
        top.setContentsMargins(20, 0, 0, 0)
        top.setSpacing(16)
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addStretch(1)
        self.title = ElidedLabel('', 'title')
        words.addWidget(self.title)
        words.addWidget(label(tr('listen.title'), 'small'))
        words.addStretch(1)
        top.addLayout(words, 1)
        top.addWidget(label(tr('listen.timbre'), 'small'))
        self.timbre = Segmented({DEFAULT_TIMBRE: tr('timbre.default'), CUSTOM: tr('timbre.custom')})
        self.timbre.changed.connect(self.timbre_chosen.emit)
        top.addWidget(self.timbre)
        buttons = WindowButtons(self, palette)
        top.addWidget(buttons)
        self.set_bar(head, buttons)
        layout.addWidget(head)
        self.panel = ScorePanel(palette, show_source=True)
        layout.addWidget(self.panel, 1)
        bar = QHBoxLayout()
        bar.setContentsMargins(20, 12, 20, 12)
        bar.setSpacing(8)
        self.play_button = IconButton(tr('listen.play'), 'primary', 'play')
        self.restart_button = IconButton(tr('listen.restart'), icon='restart')
        bar.addWidget(self.play_button)
        bar.addWidget(self.restart_button)
        bar.addSpacing(8)
        progress = QVBoxLayout()
        progress.setSpacing(4)
        progress.addWidget(self.panel.minimap)
        under = QHBoxLayout()
        self.message = ElidedLabel('', 'small')
        under.addWidget(self.message, 1)
        self.time_label = label('0:00 / 0:00', 'small')
        self.time_label.setFont(tabular_font())
        under.addWidget(self.time_label)
        progress.addLayout(under)
        bar.addLayout(progress, 1)
        layout.addLayout(bar)
        self.buttons = (self.play_button, self.restart_button)

        self.timer = QTimer(self, interval=16, timeout=self._tick)
        self.seek_timer = QTimer(self, singleShot=True, interval=160, timeout=self._resume)
        self.play_button.clicked.connect(self.toggle)
        self.restart_button.clicked.connect(lambda: self.seek(0.))
        self.panel.seek.connect(self.seek)
        self.panel.source_changed.connect(self._source_changed)
        self.setMinimumSize(760, 480)
        self.start_size(940, 600)
        self.apply_palette(palette)
        plain_start(self)

    # -- appearance -----------------------------------------------------
    def apply_palette(self, p):
        self.p = p
        for widget in (*self.buttons, self.panel):
            widget.set_palette(p)
        self.tint(p)

    def showEvent(self, event):
        super().showEvent(event)
        self.tint(self.p)

    # -- content --------------------------------------------------------
    def set_game(self, game, view=None):
        self.panel.set_game(game, view)
        self._sync_views()

    def set_arrangement(self, arrangement, original, arranged, marks, title, position=0.):
        self.stop()
        self.arrangement = arrangement
        self.title.set_full_text(title)
        # Played as written: the original and the arrangement sound the same.
        same = not marks.notes
        if same:
            self.panel.source_switch.set_value(ARRANGED)
        self.panel.source_switch.setVisible(not same)
        self.panel.set_arrangement(arrangement, original, arranged, marks)
        self._source_changed(self.panel.source())
        self.set_position(min(position, arrangement.duration))

    def set_position(self, position):
        self.position = max(0., position)
        self.panel.set_position(self.position)
        duration = self.arrangement.duration if self.arrangement else 0
        self.time_label.setText(f'{clock(self.position)} / {clock(duration)}')

    # -- transport --------------------------------------------------------
    @property
    def playing(self):
        return self.audio.playing

    def toggle(self):
        if self.playing:
            self.stop()
        else:
            self.play()

    def play(self):
        if not self.arrangement:
            return
        start = 0. if self.position >= self.arrangement.duration-.05 else self.position
        try:
            self.audio.play(self.arrangement, start=start, original=self.panel.source() == ORIGINAL)
        except Exception as exc:
            self.message.set_full_text(tr('listen.failed', error=exc))
            return
        self.message.set_full_text('')
        self._was_playing = True
        self.timer.start()
        self._set_play_button(True)
        self.started.emit()

    def stop(self):
        """Stop sound and keep the place, so pressing play continues from here."""
        self.seek_timer.stop()
        self._resume_after_seek = False
        if self.audio.playing:
            self.audio.stop()
            self.set_position(self.audio.position)
        self._was_playing = False
        self.timer.stop()
        self._set_play_button(False)

    def seek(self, position):
        if not self.arrangement:
            return
        resume = self.playing or self._resume_after_seek
        if self.audio.playing:
            self.audio.stop()
        self.set_position(min(position, self.arrangement.duration))
        if resume:
            # Dragging sends many seeks; restart the sound once the drag settles.
            self._resume_after_seek = True
            self.seek_timer.start()

    def _resume(self):
        if self._resume_after_seek:
            self._resume_after_seek = False
            self.play()

    def _tick(self):
        if self.audio.playing:
            self.set_position(self.audio.position)
            return
        if self._resume_after_seek:
            return
        # Reached the end or failed.
        self.set_position(self.audio.position)
        self.timer.stop()
        self._was_playing = False
        self._set_play_button(False)
        if self.audio.error:
            self.message.set_full_text(tr('listen.failed', error=self.audio.error))

    def _set_play_button(self, playing):
        self.play_button.set_icon('pause' if playing else 'play')
        self.play_button.set_text(tr('listen.pause' if playing else 'listen.play'))
        self.play_button.set_palette(self.p)

    def _sync_views(self):
        # The original score has no string/key data; keep its views to notes.
        original = self.panel.source() == ORIGINAL
        for view in (KEYS, KEYBOARD, BOARD, TAB):
            self.panel.view_switch.buttons[view].setEnabled(not original)
        if original and self.panel.view() != NOTES:
            self.panel.set_view(NOTES)

    def _source_changed(self, source):
        self._sync_views()
        if self.playing:
            self.stop()
            self.play()

    # -- keyboard and closing ---------------------------------------------
    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space:
            self.toggle()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        self.stop()
        self.closed.emit()
        super().closeEvent(event)
