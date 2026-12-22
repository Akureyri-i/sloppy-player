"""Snowday's import steps. 通用模式: the song whose step k holds every string at fret k
(export.snow_day_import_code), imported once. 曲谱模式: the piece's own song
(snowsong.song_code), imported again when its arrangement changes. The code is copied,
not shown: the player never needs to read it."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout

from ..export import snow_day_import_code
from ..i18n import tr
from .common import IconButton, copy_text, label
from .widgets import app_icon
from .winstyle import tint_title_bar

WIDTH = 560


class SnowSetupDialog(QDialog):
    """song: (code, name) of a piece's own song; None for the shared fret song."""
    copied = Signal()

    def __init__(self, palette, parent=None, song=None):
        super().__init__(parent)
        self.setObjectName('Root')
        self.p = palette
        self.song = song
        self.code = song[0] if song else snow_day_import_code()
        self.setWindowTitle(tr('song.title' if song else 'snow.title'))
        self.setWindowIcon(app_icon())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(18)
        steps = label(tr('song.steps', name=song[1]) if song else tr('snow.steps'))
        steps.setWordWrap(True)
        steps.setMinimumHeight(steps.heightForWidth(WIDTH-48))
        layout.addWidget(steps)
        row = QHBoxLayout()
        row.addStretch(1)
        self.copy_button = IconButton(tr('song.copy' if song else 'snow.copy'), 'primary', 'copy')
        self.copy_button.clicked.connect(self.copy)
        self.close_button = IconButton(tr('snow.close'))
        self.close_button.clicked.connect(self.close)
        for button in (self.copy_button, self.close_button):
            button.set_palette(palette)
            row.addWidget(button)
        layout.addLayout(row)
        self.resize(WIDTH, self.sizeHint().height())

    def copy(self):
        copy_text(self.code)
        self.copy_button.setText(' '+tr('snow.copied'))
        self.copied.emit()

    def showEvent(self, event):
        super().showEvent(event)
        tint_title_bar(self, self.p)
