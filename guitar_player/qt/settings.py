"""Settings window: appearance, arrangement details, keys, listening.

Every setting is a row: what it is (and, where the name does not say it, what it does) on
the left, its control on the right. The groups say what they apply to: this piece, or all.
Widgets only; controller.py fills them and reacts to changes, so every change applies at
once and there is no OK/Cancel step.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QScrollArea, QSizePolicy,
                               QStackedLayout, QVBoxLayout, QWidget)

from ..i18n import tr
from ..model import ARRANGERS
from ..sample_preview import CUSTOM, DEFAULT as DEFAULT_TIMBRE, VOLUME_RANGE
from .common import ComboBox, ElidedLabel, IconButton, NumberBox, Slider, label, plain_start, rule
from .frame import Dialog
from .theme import GAME, PALETTES, SHARED
from .widgets import Segmented, Switch, app_icon, font

PAGES = ('appearance', 'arrangement', 'keys', 'listening')


class Swatch(QWidget):
    """A choice of colours: the tones, accent and string colours of a palette. GAME shows both
    games' palettes, one half each."""
    clicked = Signal()

    def __init__(self, colours):
        super().__init__()
        self.palettes = [PALETTES['desert'], PALETTES['snow']] if colours == GAME else [PALETTES[colours]]
        self.name = tr('theme.'+colours)
        self.checked = False
        self.ring = '#000000'
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAccessibleName(self.name)
        self.setMinimumWidth(94)
        self.setFixedHeight(112 if colours == GAME else 84)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def isChecked(self):
        return self.checked

    def setChecked(self, checked):
        self.checked = checked
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        frame = QPainterPath()
        frame.addRoundedRect(box, 9, 9)
        painter.setClipPath(frame)
        half = box.width()/len(self.palettes)
        for i, p in enumerate(self.palettes):
            left = box.left()+i*half
            if i:                                  # the second game's half, cut slantwise
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(p.stage))
                painter.drawPolygon(QPolygonF([QPointF(left+14, box.top()), QPointF(box.right(), box.top()),
                                               QPointF(box.right(), box.bottom()), QPointF(left-14, box.bottom())]))
            else:
                painter.fillRect(box, QColor(p.stage))
            left += 26 if i else 12
            for k, colour in enumerate(p.notes):
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(colour))
                painter.drawRoundedRect(QRectF(left+k*12, box.top()+14+(k*5 % 3)*8, 16, 5), 2.5, 2.5)
            if len(self.palettes) > 1:
                painter.setPen(QColor(p.text))
                painter.setFont(font(9))
                painter.drawText(QRectF(left, box.bottom()-24, half, 18), Qt.AlignVCenter, tr('game.'+('snow_day' if i else 'desert_bus')))
        p = self.palettes[0]
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.accent))
        if len(self.palettes) == 1:
            painter.drawRoundedRect(QRectF(box.right()-24, box.bottom()-19, 14, 9), 3, 3)
            painter.setPen(QColor(p.text))
            painter.setFont(font(9))
            painter.drawText(QRectF(box.left()+12, box.bottom()-25, box.width()-40, 20), Qt.AlignVCenter, self.name)
        painter.setClipping(False)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(p.line), 1))
        painter.drawRoundedRect(box, 9, 9)
        if self.checked or self.hasFocus():
            painter.setPen(QPen(QColor(self.ring), 2.4 if self.checked else 1.4))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1.6, 1.6, -1.6, -1.6), 12, 12)


class SettingsWindow(Dialog):
    colours_chosen = Signal(str)         # theme.GAME, or the name of a shared palette
    timbre_chosen = Signal(str)          # sample_preview.DEFAULT or CUSTOM
    language_chosen = Signal(str)        # a language file's code
    pack_requested = Signal()            # the user wants to pick an .sfz file
    volume_changed = Signal(float)       # dB set by hand for this pack / instrument

    def __init__(self, palette, parent=None):
        super().__init__(palette, tr('settings.title'), parent)
        self.setWindowIcon(app_icon())
        self.setModal(False)
        self.switches = []
        layout = QHBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        side = QVBoxLayout()
        side.setContentsMargins(8, 4, 12, 14)
        self.tabs = Segmented({page: tr('settings.page.'+page) for page in PAGES}, look='Nav')
        self.tabs.setMinimumWidth(136)
        side.addWidget(self.tabs)
        side.addStretch(1)
        layout.addLayout(side)
        stage = QFrame(objectName='Stage')
        self.pages = QStackedLayout(stage)
        layout.addWidget(stage, 1)
        for build in (self._appearance, self._arrangement, self._keys, self._listening):
            self.pages.addWidget(build())
        self.tabs.changed.connect(self.show_page)
        self.setMinimumSize(640, 460)
        self.start_size(740, 640)
        self.apply_palette(palette)
        plain_start(self)

    # -- building blocks --------------------------------------------------
    def _page(self):
        area = QScrollArea(objectName='SideScroll')
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFocusPolicy(Qt.NoFocus)
        page = QWidget(objectName='SideContent')
        area.setWidget(page)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 16, 24, 20)
        layout.setSpacing(0)
        return area, layout

    @staticmethod
    def _group(layout, text):
        if layout.count():
            layout.addSpacing(18)
        layout.addWidget(label(text, 'label'))
        layout.addSpacing(2)

    @staticmethod
    def _row(layout, name, *controls, note='', under=(), last=False):
        """One setting; under: more widgets below its name. Returns the widget that holds the
        row (to hide it), its .note the label with the explanation."""
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        row = QHBoxLayout()
        row.setContentsMargins(0, 9, 0, 9)
        row.setSpacing(10)
        words = QVBoxLayout()
        words.setSpacing(0)
        title = QLabel(name)
        title.setWordWrap(True)
        words.addWidget(title)
        holder.note = label(note, 'small')
        holder.note.setWordWrap(True)
        if not note:
            holder.note.hide()
        for widget in (holder.note, *under):
            words.addWidget(widget)
        row.addLayout(words, 1)
        for control in controls:
            row.addWidget(control, 0, Qt.AlignVCenter)
            control.setAccessibleName(control.accessibleName() or name)
        column.addLayout(row)
        if not last:
            column.addWidget(rule())
        layout.addWidget(holder)
        return holder

    def _switch(self, name):
        switch = Switch(name, self.p)
        self.switches.append(switch)
        return switch

    # -- pages ------------------------------------------------------------
    def _appearance(self):
        page, layout = self._page()
        self._group(layout, tr('settings.colours'))
        layout.addSpacing(4)
        self.swatches = {name: Swatch(name) for name in (GAME, *SHARED)}
        for name, swatch in self.swatches.items():
            swatch.clicked.connect(lambda name=name: self.colours_chosen.emit(name))
        layout.addWidget(self.swatches[GAME])
        layout.addSpacing(2)
        layout.addWidget(label(tr('theme.game')), 0, Qt.AlignHCenter)
        layout.addSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(4)
        for name in SHARED:
            row.addWidget(self.swatches[name], 1)
        layout.addLayout(row)
        self._group(layout, tr('settings.window'))
        self.floating = self._switch(tr('settings.floating'))
        self._row(layout, tr('settings.floating'), self.floating, note=tr('settings.floating_note'))
        self.language = ComboBox(self.p, [])
        self.language.setMinimumWidth(190)
        self.language.activated.connect(lambda i: self.language_chosen.emit(self.language.itemData(i)))
        self.restart_button = IconButton(tr('settings.restart'), icon='restart')
        self.language_row = self._row(layout, tr('settings.language'), self.restart_button, self.language,
                                      note=tr('settings.language_restart'), last=True)
        self.show_restart(False)
        layout.addStretch(1)
        return page

    def set_languages(self, names, chosen):
        """names: {code: the language's own name}."""
        self.language.clear()
        for code, name in sorted(names.items(), key=lambda item: item[1].casefold()):
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(chosen)))

    def show_restart(self, shown):
        self.language_row.note.setVisible(shown)
        self.restart_button.setVisible(shown)

    def _arrangement(self):
        page, layout = self._page()
        self._group(layout, tr('settings.this_piece'))
        self.engine = ComboBox(self.p, [])
        for arranger in ARRANGERS:
            self.engine.addItem(tr('arranger.'+arranger), arranger)
        self.octave = ComboBox(self.p, [tr('settings.auto')]+[f'{i:+d}' if i else '0' for i in range(-5, 6)])
        self.voices = ComboBox(self.p, [tr('settings.unlimited')]+[str(i) for i in range(1, 25)])
        self.melody = ComboBox(self.p, [tr('settings.auto')])
        self.combos = (self.engine, self.octave, self.voices, self.melody)
        for combo in self.combos:
            combo.setFixedWidth(210)
        self.drums = self._switch(tr('settings.drums'))
        self._row(layout, tr('settings.engine'), self.engine)
        self._row(layout, tr('settings.octave'), self.octave)
        self._row(layout, tr('settings.voices'), self.voices, note=tr('settings.voices_note'))
        self._row(layout, tr('settings.melody'), self.melody, note=tr('settings.melody_note'))
        self._row(layout, tr('settings.drums'), self.drums, last=True)

        layout.addSpacing(18)
        row = QHBoxLayout()
        row.addWidget(label(tr('settings.details'), 'label'))
        row.addStretch(1)
        self.report_button = IconButton(tr('settings.export_report'), icon='export')
        row.addWidget(self.report_button)
        layout.addLayout(row)
        layout.addSpacing(8)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(170)
        self.details.setAccessibleName(tr('settings.details'))
        layout.addWidget(self.details, 1)
        return page

    def show_page(self, page):
        self.tabs.set_value(page)
        self.pages.setCurrentIndex(PAGES.index(page))

    def _number(self, low, high, suffix):
        box = NumberBox()
        box.setRange(low, high)
        box.setSuffix(suffix)
        box.setFixedWidth(max(110, QFontMetrics(font(10)).horizontalAdvance(tr('settings.unlimited'))+30))
        box.setAlignment(Qt.AlignRight)
        box.setKeyboardTracking(False)
        return box

    def _keys(self):
        page, layout = self._page()
        self._group(layout, tr('settings.all_pieces'))
        self.hold = self._number(5, 100, ' ms')
        self.gap = self._number(0, 50, ' ms')
        self.delay = self._number(0, 250, ' ms')
        self.repeat = self._number(0, 250, ' ms')
        self.repeat.setSpecialValueText(tr('settings.unlimited'))
        self.tuning = self._number(-12, 12, ' '+tr('settings.semitones'))
        self.spins = (self.hold, self.gap, self.delay, self.repeat, self.tuning)
        self._row(layout, tr('settings.hold'), self.hold)
        self._row(layout, tr('settings.gap'), self.gap)
        self._row(layout, tr('settings.delay'), self.delay, note=tr('settings.delay_note'))
        self._row(layout, tr('settings.repeat'), self.repeat)
        self.calibrate_button = IconButton(tr('settings.calibrate'))
        self._row(layout, tr('settings.tuning'), self.calibrate_button, self.tuning, note=tr('settings.tuning_note'))
        self.end_guard = self._switch(tr('settings.end_guard'))
        self.end_guard_row = self._row(layout, tr('settings.end_guard'), self.end_guard, note=tr('settings.end_guard_note'))
        self.guard = self._switch(tr('settings.focus_guard'))
        self.hotkeys = self._switch(tr('settings.hotkeys'))
        self._row(layout, tr('settings.focus_guard'), self.guard)
        self._row(layout, tr('settings.hotkeys'), self.hotkeys, note=tr('settings.hotkeys_note'), last=True)
        layout.addStretch(1)
        return page

    def _listening(self):
        page, layout = self._page()
        self._group(layout, tr('settings.timbre'))
        self.timbre = Segmented({DEFAULT_TIMBRE: tr('timbre.default'), CUSTOM: tr('timbre.custom')})
        self.timbre.changed.connect(self.timbre_chosen.emit)
        self.timbre_row = self._row(layout, tr('settings.timbre_used'), self.timbre, note=' ')
        self.pack_path = ElidedLabel('', 'small')
        self.pack_button = IconButton(tr('settings.choose_pack'), icon='open')
        self.pack_button.clicked.connect(self.pack_requested.emit)
        self.pack_status = label('', 'small')
        self.pack_status.setWordWrap(True)
        self._row(layout, tr('settings.pack'), self.pack_button, under=(self.pack_path, self.pack_status))
        # SF2 / SF3 banks hold many instruments; SFZ packs have no choice to make.
        self.instrument = ComboBox(self.p, [])
        self.instrument.setFixedWidth(280)
        self.instrument_row = self._row(layout, tr('settings.instrument'), self.instrument)
        self.instrument_row.hide()
        # Half-dB steps. It always shows the volume in use, the automatic match included.
        self.volume = Slider()
        self.volume.setRange(int(VOLUME_RANGE[0]*2), int(VOLUME_RANGE[1]*2))
        self.volume.setTracking(False)          # applied and saved once the handle is let go
        self.volume.setPageStep(6)
        self.volume.setFixedWidth(200)
        self.volume_value = label('0 dB', 'value')
        self.volume_value.setFixedWidth(62)
        self.volume_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.volume.sliderMoved.connect(lambda v: self._show_db(v/2))
        self.volume.valueChanged.connect(self._volume_set)
        self.auto_volume = QCheckBox(tr('settings.auto_volume'))
        self.auto_volume.setFocusPolicy(Qt.TabFocus)
        self.volume_row = QWidget()
        column = QVBoxLayout(self.volume_row)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self._row(column, tr('settings.volume'), self.volume, self.volume_value, last=True)
        column.addWidget(self.auto_volume)
        self.volume_row.hide()
        layout.addWidget(self.volume_row)
        layout.addStretch(1)
        return page

    def _show_db(self, db):
        self.volume_value.setText(f'{db:+.1f} dB' if abs(db) >= .05 else '0 dB')

    def _volume_set(self, value):
        self._show_db(value/2)
        self.volume_changed.emit(value/2)

    def show_volume(self, db, auto):
        """db: the volume in use (dB), or None when the default (MIDI) timbre is in use;
        auto: whether that is the automatic match."""
        self.volume_row.setVisible(db is not None)
        if db is None:
            return
        for widget in (self.volume, self.auto_volume):
            widget.blockSignals(True)
        self.volume.setValue(round(db*2))
        self.auto_volume.setChecked(auto)
        for widget in (self.volume, self.auto_volume):
            widget.blockSignals(False)
        self._show_db(db)

    def show_timbre(self, kind, path, status, presets=None, chosen=None):
        """presets: [(bank, preset, name)] of an SF2 / SF3 bank, else None."""
        self.timbre.set_value(kind)
        self.timbre_row.note.setText(tr('timbre.custom_note' if kind == CUSTOM else 'timbre.default_note'))
        self.pack_path.set_full_text(str(path) if path else tr('settings.no_pack'))
        self.pack_status.setText(status)
        self.pack_status.setVisible(bool(status))
        self.instrument.blockSignals(True)
        self.instrument.clear()
        for bank, preset, name in presets or ():
            self.instrument.addItem(f'{bank:03d}:{preset:03d}  {name}', (bank, preset))
            if (bank, preset) == chosen:
                self.instrument.setCurrentIndex(self.instrument.count()-1)
        self.instrument.blockSignals(False)
        self.instrument_row.setVisible(bool(presets))

    # -- appearance -------------------------------------------------------
    def show_colours(self, chosen):
        for name, swatch in self.swatches.items():
            swatch.setChecked(name == chosen)

    def apply_palette(self, p):
        self.p = p
        for widget in (*self.combos, self.instrument, self.language, *self.switches, self.report_button,
                       self.calibrate_button, self.pack_button, self.restart_button):
            widget.set_palette(p)
        for swatch in self.swatches.values():
            swatch.ring = p.text
            swatch.update()
        self.tint(p)
