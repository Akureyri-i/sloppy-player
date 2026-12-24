"""Text box for ml3czus-autoplayer sheets: paste one in to open it, or copy the
arrangement out as one (the sheet box of that player takes it as it is)."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QPlainTextEdit, QVBoxLayout

from ..i18n import tr
from .common import IconButton, copy_text, label
from .frame import Dialog
from .widgets import app_icon


class SheetDialog(Dialog):
    opened = Signal(str)              # pasted sheet text, to open
    save_requested = Signal()         # save the shown sheet as a .txt file

    def __init__(self, palette, parent=None, text=None, note=''):
        """text: the sheet to show for copying; None: an empty box to paste one into."""
        self.pasting = text is None
        super().__init__(palette, tr('sheet.paste_title' if self.pasting else 'sheet.export_title'), parent)
        self.setWindowIcon(app_icon())
        self.start_size(720, 510)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(20, 4, 20, 16)
        layout.setSpacing(12)
        hint = label(tr('sheet.paste_hint' if self.pasting else 'sheet.export_hint'), 'secondary')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        if note:
            info = label(note, 'secondary')
            info.setWordWrap(True)
            layout.addWidget(info)
        self.text = QPlainTextEdit(objectName='Sheet')
        self.text.setLineWrapMode(QPlainTextEdit.NoWrap)
        if not self.pasting:
            self.text.setPlainText(text)
            self.text.setReadOnly(True)
        layout.addWidget(self.text, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        if self.pasting:
            self.open_button = IconButton(tr('sheet.open'), 'primary', 'open')
            self.open_button.clicked.connect(self._open)
            self.text.textChanged.connect(lambda: self.open_button.setEnabled(bool(self.text.toPlainText().strip())))
            self.open_button.setEnabled(False)
            self.buttons = [self.open_button]
        else:
            self.copy_button = IconButton(tr('sheet.copy'), 'primary', 'copy')
            self.copy_button.clicked.connect(self.copy)
            self.save_button = IconButton(tr('sheet.save'), icon='export')
            self.save_button.clicked.connect(self.save_requested.emit)
            self.buttons = [self.copy_button, self.save_button]
        for button in self.buttons:
            row.addWidget(button)
        close = IconButton(tr('sheet.close'))
        close.clicked.connect(self.close)
        self.buttons.append(close)
        row.addWidget(close)
        layout.addLayout(row)
        for button in self.buttons:
            button.set_palette(palette)

    def copy(self):
        copy_text(self.text.toPlainText())
        self.copy_button.set_text(tr('sheet.copied'))

    def _open(self):
        self.opened.emit(self.text.toPlainText())
        self.close()
