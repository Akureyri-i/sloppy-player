"""Snowday's import steps. 通用模式: the song whose step k holds every string at fret k
(export.snow_day_import_code), imported once. 曲谱模式: the piece's own song
(snowsong.song_code), imported again when its arrangement changes. The code is copied,
not shown: the player never needs to read it."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from ..export import snow_day_import_code
from ..i18n import tr
from .common import IconButton, copy_text, label, plain_start
from .frame import Dialog
from .widgets import app_icon

WIDTH = 560


class SnowSetupDialog(Dialog):
    """song: (code, name) of a piece's own song; None for the shared fret song."""
    copied = Signal()

    def __init__(self, palette, parent=None, song=None):
        super().__init__(palette, tr('song.title' if song else 'snow.title'), parent)
        self.song = song
        self.code = song[0] if song else snow_day_import_code()
        self.setWindowIcon(app_icon())
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(20, 6, 20, 18)
        layout.setSpacing(18)
        steps = label(tr('song.steps', name=song[1]) if song else tr('snow.steps'))
        steps.setWordWrap(True)
        steps.setMinimumHeight(steps.heightForWidth(WIDTH-40))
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
        self.start_size(WIDTH, self.sizeHint().height())
        plain_start(self)

    def copy(self):
        copy_text(self.code)
        self.copy_button.set_text(tr('snow.copied'))
        self.copied.emit()
