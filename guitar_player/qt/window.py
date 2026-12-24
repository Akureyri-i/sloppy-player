"""Main window layout. Behaviour lives in controller.py; this module only
builds widgets and exposes them.

Shared: the top bar (the piece, the game switch in the middle, opening a score, settings)
and the player bar (the F1-F3 keys, the whole piece as the progress bar with the status
under it, listening). Between them one of three pages: no piece yet (where to drop one),
or the page of the chosen game, which work differently.
Desert Bus is played like a keyboard and a change plays at once: the score on the left,
the arrangement always open on the right. Snowday is played like a guitar from a song in
the game: a bar for that song (曲谱模式: a change means importing it again), the neck
across the window and the song's steps under it; the arrangement opens on 调整.
The score panel and the arrangement controls are single widgets that move to the chosen
game's page.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import (QAbstractSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QMainWindow, QMenu, QScrollArea,
                               QStackedWidget, QStyledItemDelegate, QVBoxLayout, QWidget)

from ..i18n import tr
from ..midi import SCORE_SUFFIXES
from ..model import MENU_MODES
from .common import ElidedLabel, IconButton, LinkLabel, Slider, ValueBox, label, plain_start, rule, tabular_font
from .frame import Framed, WindowButtons
from .panel import ScorePanel
from .snowview import StepStrip
from .theme import CUT, DONE, PALETTES
from .widgets import Dot, GameSwitch, KeyButton, OptionList, Segmented, app_icon, font

GENERAL, SONG = 'general', 'song'      # Snowday's two ways to play (Config.snow_song)
EMPTY, DESERT, SNOW = range(3)         # pages
SHORT = 680                            # px: below this window height everything packs tighter
SNAP = 5                               # slider steps around 1x that count as 1x


def speed_at(step):
    """The speed slider: 1x in the middle, 0.25x and 4x at the ends, equal ratios in between."""
    return 1. if abs(step) <= SNAP else round(2**(step/100), 2)


def step_of(speed):
    return round(100*math.log2(speed))


class TrackDelegate(QStyledItemDelegate):
    """A track: its check box and name, how many notes it has on the right."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        painter.save()
        painter.setFont(font(9))
        painter.setPen(QColor(option.widget.palette_.text2))
        painter.drawText(option.rect, Qt.AlignRight | Qt.AlignVCenter, index.data(Qt.UserRole+1))
        painter.restore()

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        room = option.rect.width()-28-QFontMetrics(font(9)).horizontalAdvance(index.data(Qt.UserRole+1))-10
        option.text = QFontMetrics(option.font).elidedText(option.text, Qt.ElideRight, room)


class ArrangementControls(QWidget):
    """How the piece is arranged: Desert Bus shows it in its side panel, Snowday in the
    popup that 调整 opens. The result keeps two fixed rows, and the notes on it come last, so
    that nothing moves under the pointer while a piece is arranged again."""

    def __init__(self, palette):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(label(tr('main.mode'), 'label'))
        layout.addSpacing(4)
        self.mode_switch = OptionList({mode: (tr('mode.'+mode), tr('mode_note.'+mode)) for mode in MENU_MODES}, palette)
        layout.addWidget(self.mode_switch)
        layout.addSpacing(8)
        layout.addWidget(rule())
        layout.addSpacing(8)
        grid = QGridLayout()
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(0, 1)
        self.result = {}
        for row, key in enumerate(('result.played', 'result.moved')):
            grid.addWidget(label(tr(key), 'secondary'), row, 0)
            self.result[key] = label('', 'value')
            grid.addWidget(self.result[key], row, 1, Qt.AlignRight)
        layout.addLayout(grid)
        layout.addSpacing(8)
        layout.addWidget(rule())
        layout.addSpacing(6)

        sliders = QGridLayout()
        sliders.setHorizontalSpacing(10)
        sliders.setVerticalSpacing(8)
        sliders.setColumnStretch(1, 1)
        self.simplify_slider = Slider()
        self.simplify_slider.setRange(0, 20)
        self.simplify_slider.setAccessibleName(tr('main.simplify'))
        self.simplify_value = label('0%', 'value')
        self.simplify_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.speed_slider = Slider(centred=True)
        self.speed_slider.setRange(-200, 200)
        self.speed_slider.setAccessibleName(tr('main.speed'))
        self.speed_box = ValueBox(objectName='Value')
        self.speed_box.setRange(.25, 4.)
        self.speed_box.setSingleStep(.05)
        self.speed_box.setDecimals(2)
        self.speed_box.setSuffix('×')
        self.speed_box.setValue(1.)
        self.speed_box.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.speed_box.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.speed_box.setFixedWidth(50)
        self.speed_box.lineEdit().setTextMargins(0, 0, -4, 0)      # its text ends where the 简化 percentage does
        self.speed_box.setKeyboardTracking(False)
        self.speed_box.setAccessibleName(tr('main.speed'))
        for row, (name, slider, value) in enumerate(((tr('main.simplify'), self.simplify_slider, self.simplify_value),
                                                     (tr('main.speed'), self.speed_slider, self.speed_box))):
            sliders.addWidget(QLabel(name), row, 0)
            sliders.addWidget(slider, row, 1)
            sliders.addWidget(value, row, 2)
        layout.addLayout(sliders)
        layout.addSpacing(12)
        layout.addWidget(label(tr('main.tracks'), 'label'))
        layout.addSpacing(2)
        self.track_list = QListWidget()
        self.track_list.setAccessibleName(tr('main.tracks'))
        self.track_list.setTextElideMode(Qt.ElideRight)
        self.track_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.track_list.setItemDelegate(TrackDelegate(self.track_list))
        self.track_list.palette_ = palette
        self.track_list.setFixedHeight(30)
        layout.addWidget(self.track_list)
        layout.addSpacing(8)
        self.summary = label('', 'small')
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        layout.addSpacing(6)
        self.restore_button = IconButton(tr('main.restore'))
        self.restore_button.hide()
        layout.addWidget(self.restore_button, 0, Qt.AlignLeft)

    def set_result(self, played='', moved=''):
        self.result['result.played'].setText(played)
        self.result['result.moved'].setText(moved)

    def set_waiting(self, waiting):
        """The numbers shown belong to the previous arrangement: grey until the new one."""
        for widget in (*self.result.values(), self.summary):
            widget.setEnabled(not waiting)

    def set_palette(self, p):
        self.mode_switch.set_palette(p)
        self.track_list.palette_ = p
        self.restore_button.set_palette(p)


class MainWindow(Framed, QMainWindow):
    file_dropped = Signal(str)
    closing = Signal()

    def __init__(self, palette=None):
        super().__init__()
        self.setWindowTitle('Sloppy Player')
        self.setWindowIcon(app_icon())
        self.setAcceptDrops(True)
        self.p = palette or PALETTES['desert']
        self.buttons = []
        self.game = None
        self.has_song = False
        self._build()
        self.setMinimumSize(900, 600)
        self.start_size(1120, 720)
        self.apply_palette(self.p)
        self.set_game('desert_bus')
        plain_start(self)

    # -- layout ---------------------------------------------------------
    def _build(self):
        root = QWidget(objectName='Root')
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_top())
        self.panel = ScorePanel(self.p)
        self.controls = ArrangementControls(self.p)
        for name in ('mode_switch', 'summary', 'simplify_value', 'simplify_slider', 'speed_box',
                     'speed_slider', 'track_list', 'restore_button'):
            setattr(self, name, getattr(self.controls, name))
        self._build_export()
        self.pages = QStackedWidget()
        for page in (self._build_empty(), self._build_desert(), self._build_snow()):
            self.pages.addWidget(page)
        outer.addWidget(self.pages, 1)
        outer.addWidget(self._build_player())
        self.drop_hint = label(tr('main.drop'), 'heading')
        self.drop_hint.setObjectName('Stage')
        self.drop_hint.setAlignment(Qt.AlignCenter)
        self.drop_hint.setParent(root)
        self.drop_hint.hide()

    def _build_top(self):
        bar = QWidget()
        bar.setFixedHeight(60)
        grid = QGridLayout(bar)
        grid.setContentsMargins(20, 0, 0, 0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(2, 1)
        self.head = QWidget()
        head = QVBoxLayout(self.head)
        head.setContentsMargins(0, 0, 16, 0)
        head.setSpacing(0)
        head.addStretch(1)
        self.title = ElidedLabel(tr('main.no_song'), 'title')
        self.subtitle = label('', 'small')
        self.subtitle.hide()
        head.addWidget(self.title)
        head.addWidget(self.subtitle)
        head.addStretch(1)
        grid.addWidget(self.head, 0, 0)
        self.game_switch = GameSwitch(self.p)
        grid.addWidget(self.game_switch, 0, 1)
        actions = QHBoxLayout()
        actions.setSpacing(4)
        actions.addStretch(1)
        self.open_button = self._button(actions, IconButton(tr('main.open'), icon='open'))
        actions.addSpacing(4)
        self.paste_button = self._button(actions, IconButton(kind='icon', icon='paste', name=tr('main.paste')))
        self.settings_button = self._button(actions, IconButton(kind='icon', icon='settings', name=tr('main.settings')))
        actions.addSpacing(8)
        buttons = WindowButtons(self, self.p)
        actions.addWidget(buttons)
        grid.addLayout(actions, 0, 2)
        self.set_bar(bar, buttons)
        return bar

    def _build_empty(self):
        page = QFrame(objectName='Stage')
        layout = QVBoxLayout(page)
        layout.setSpacing(4)
        layout.addStretch(1)
        layout.addWidget(label(tr('empty.title'), 'heading'), 0, Qt.AlignHCenter)
        layout.addWidget(label(tr('empty.formats'), 'secondary'), 0, Qt.AlignHCenter)
        layout.addSpacing(16)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch(1)
        self.empty_open = self._button(row, IconButton(tr('main.open'), 'primary', 'open'))
        self.empty_paste = self._button(row, IconButton(tr('main.paste'), icon='paste'))
        row.addStretch(1)
        layout.addLayout(row)
        layout.addSpacing(14)
        self.empty_setup = LinkLabel(tr('empty.setup'))
        self.empty_setup.setWordWrap(False)
        layout.addWidget(self.empty_setup, 0, Qt.AlignHCenter)
        layout.addStretch(1)
        return page

    def _build_desert(self):
        page = QWidget()
        self.desert_row = QHBoxLayout(page)
        self.desert_row.setContentsMargins(0, 0, 0, 0)
        self.desert_row.setSpacing(0)
        side = QWidget()
        # Wide enough for the three arrangement names and notes in every language.
        side.setFixedWidth(max(288, self.controls.mode_switch.sizeHint().width()+34))
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 12, 0, 14)
        column.setSpacing(10)
        body, self.side_layout = self._scroll()
        self.side_layout.setContentsMargins(16, 0, 14, 0)
        self.side_layout.addStretch(1)
        column.addWidget(body, 1)
        foot = QHBoxLayout()
        foot.setContentsMargins(16, 0, 16, 0)
        self.export_button = self._button(foot, IconButton(tr('main.export'), icon='export'))
        self.export_button.clicked.connect(lambda: self._show_export(self.export_button))
        column.addLayout(foot)
        self.desert_row.addWidget(side)
        return page

    def _build_snow(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(rule())
        column.addWidget(self._build_song_bar())
        self.notice = label('', 'notice')
        self.notice.setWordWrap(True)
        self.notice.hide()
        holder = QHBoxLayout()
        holder.setContentsMargins(20, 0, 20, 0)
        holder.addWidget(self.notice)
        column.addLayout(holder)
        self.notice_gap = QWidget()
        self.notice_gap.setFixedHeight(10)
        self.notice_gap.hide()
        column.addWidget(self.notice_gap)
        self.snow_stage = QVBoxLayout()
        column.addLayout(self.snow_stage, 1)
        self.strip = StepStrip(self.p)
        column.addWidget(self.strip)

        # 调整: the arrangement controls in a popup under its button.
        self.popover = QFrame(self, Qt.Popup)
        self.popover.setObjectName('Popover')
        self.popover.setFixedWidth(max(312, self.controls.mode_switch.sizeHint().width()+40))
        frame = QVBoxLayout(self.popover)
        frame.setContentsMargins(0, 14, 0, 14)
        frame.setSpacing(0)
        self.popover_body, self.popover_layout = self._scroll()
        self.popover_layout.setContentsMargins(18, 0, 16, 0)
        self.popover_note = label(tr('main.adjust_note'), 'small')
        self.popover_note.setWordWrap(True)
        self.popover_layout.addWidget(self.popover_note)
        frame.addWidget(self.popover_body)
        return page

    def _build_song_bar(self):
        """How the piece is played and, in 曲谱模式, its song in the game: name, size, whether
        its code has been copied; the arrangement and export on the right."""
        bar = QWidget()
        bar.setFixedHeight(58)
        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 0, 14, 0)
        row.setSpacing(12)
        self.style_label = label(tr('main.play_style'), 'small')
        row.addWidget(self.style_label)
        self.style_switch = Segmented({GENERAL: tr('style.general'), SONG: tr('style.song')})
        row.addWidget(self.style_switch)
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addStretch(1)
        self.song_name = ElidedLabel('', 'value', keep=' · ')
        self.song_status = ElidedLabel('', 'small')
        words.addWidget(self.song_name)
        words.addWidget(self.song_status)
        words.addStretch(1)
        row.addSpacing(4)
        row.addLayout(words, 1)
        self.copy_button = self._button(row, IconButton(tr('song.copy'), 'key', 'copy'))
        self.snow_setup = LinkLabel(tr('song.setup'))
        self.snow_setup.setWordWrap(False)
        row.addWidget(self.snow_setup)
        row.addSpacing(8)
        self.adjust_button = self._button(row, IconButton(tr('main.adjust')))
        self.snow_export = self._button(row, IconButton(tr('main.export')))
        self.snow_export.clicked.connect(lambda: self._show_export(self.snow_export))
        self.song_bar = bar
        return bar

    def _build_export(self):
        self.export_menu = QMenu(self)
        self.export_midi = self.export_menu.addAction(tr('export.menu_midi'))
        self.export_musicxml = self.export_menu.addAction(tr('export.menu_musicxml'))
        self.export_sheet = self.export_menu.addAction(tr('export.menu_sheet'))
        self.export_song = self.export_menu.addAction(tr('export.menu_song'))

    @staticmethod
    def _scroll():
        """A scroll area for content that a short window cannot hold; (area, its layout)."""
        area = QScrollArea(objectName='SideScroll')
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFocusPolicy(Qt.NoFocus)
        content = QWidget(objectName='SideContent')
        area.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setSpacing(8)
        return area, layout

    def _build_player(self):
        bar = QWidget()
        bar.setFixedHeight(88)
        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 0, 14, 0)
        row.setSpacing(8)
        self.play_button = KeyButton('F1', 'play', tr('main.play'), self.p, primary=True)
        self.pause_button = KeyButton('F2', 'pause', tr('main.pause'), self.p)
        self.stop_button = KeyButton('F3', 'stop', tr('main.stop'), self.p)
        for button in (self.play_button, self.pause_button, self.stop_button):
            row.addWidget(button)
        row.addSpacing(10)
        progress = QVBoxLayout()
        progress.setSpacing(4)
        progress.addStretch(1)
        progress.addWidget(self.panel.minimap)
        under = QHBoxLayout()
        under.setSpacing(7)
        self.status_dot = Dot()
        self.status = ElidedLabel('', 'small')
        self.time_label = label('0:00', 'small')
        self.time_label.setFont(tabular_font())
        under.addWidget(self.status_dot)
        under.addWidget(self.status, 1)
        under.addWidget(self.time_label)
        progress.addLayout(under)
        progress.addStretch(1)
        row.addLayout(progress, 1)
        row.addSpacing(10)
        self.listen_button = self._button(row, IconButton(tr('main.listen'), icon='listen'))
        return bar

    def _button(self, layout, widget):
        layout.addWidget(widget)
        self.buttons.append(widget)
        return widget

    # -- texts ----------------------------------------------------------
    def set_song(self, title, subtitle=''):
        self.title.set_full_text(title)
        self.subtitle.setText(subtitle)
        self.subtitle.setVisible(bool(subtitle))

    def set_status(self, text, live=False):
        """The line under the progress bar; live: a performance is on."""
        self.status.set_full_text(text)
        self.status_dot.setVisible(bool(text))
        self.status_dot.set_colour(self.p.accent if live else self.p.text2)

    def set_song_bar(self, name='', status='', tone='muted', button=None, primary=False, notice=''):
        """The game's song: its name (a long title is cut, the code after ' · ' never is), a
        line under it ('ok', 'warn' or 'muted'), the copy button's text (None: no button) and
        what needs more words, on a line of its own under the bar."""
        self.song_name.set_full_text(name)
        self.song_status.set_full_text(status)
        colour = {'ok': DONE[self.p.dark], 'warn': CUT[self.p.dark]}.get(tone, self.p.text2)
        self.song_status.setStyleSheet(f'color: {colour};')
        self.copy_button.setVisible(button is not None)
        if button is not None:
            self.copy_button.set_text(button)
            self.copy_button.set_kind('primary' if primary else 'key')
            self.copy_button.set_palette(self.p)
        self.notice.setText(notice)
        self.notice.setVisible(bool(notice))
        self.notice_gap.setVisible(bool(notice))

    def set_adjust_summary(self, text):
        """What the 调整 button changes, in a word each."""
        self._adjust = text
        self._fit_adjust()

    _adjust = ''

    def _fit_adjust(self):
        wide = self.width() >= 1040 and self._adjust
        self.adjust_button.set_text(f'{self._adjust}   {tr("main.adjust")}' if wide else tr('main.adjust'))
        self.adjust_button.setToolTip('' if wide else self._adjust)

    def _show_export(self, anchor):
        self.export_menu.exec(anchor.mapToGlobal(QPoint(0, anchor.height()+4)))

    # -- pages --------------------------------------------------------------
    def set_game(self, game):
        """The page of the game, with the score panel and the arrangement controls moved onto
        it, and its export formats."""
        self.game = game
        self.game_switch.set_value(game)
        self.popover.hide()
        if game == 'snow_day':
            self.snow_stage.addWidget(self.panel)
            self.popover_layout.insertWidget(0, self.controls)
        else:
            self.desert_row.insertWidget(0, self.panel, 1)
            self.side_layout.insertWidget(0, self.controls)
        self.controls.show()
        self.panel.show()
        self.export_sheet.setVisible(game == 'desert_bus')     # ml3czus sheets are Desert Bus only
        self.empty_setup.setVisible(game == 'snow_day')
        self.show_page()
        self._fit()

    def show_page(self, has_song=None):
        """The game's page, or where to open a piece while there is none."""
        if has_song is not None:
            self.has_song = has_song
        self.pages.setCurrentIndex((SNOW if self.game == 'snow_day' else DESERT) if self.has_song else EMPTY)

    def show_adjust(self):
        """The arrangement controls under the 调整 button."""
        content = self.popover_body.widget()
        self.popover.ensurePolished()
        corner = self.adjust_button.mapToGlobal(QPoint(self.adjust_button.width(), self.adjust_button.height()+6))
        room = self.mapToGlobal(QPoint(0, self.height())).y()-corner.y()-40
        self.popover_body.setFixedHeight(min(content.sizeHint().height(), max(260, room)))
        self.popover.adjustSize()
        self.popover.move(corner.x()-self.popover.width(), corner.y())
        self.popover.show()

    def _fit(self):
        short = self.height() < SHORT
        self.strip.setFixedHeight(124 if short else 152)
        self.controls.mode_switch.set_tight(short)
        self.style_label.setVisible(self.width() >= 1000)
        self._fit_adjust()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()
        self.drop_hint.setGeometry(self.centralWidget().rect())

    # -- appearance -----------------------------------------------------
    def apply_palette(self, p):
        self.p = p
        for widget in (self.game_switch, self.controls, self.play_button, self.pause_button, self.stop_button, self.strip,
                       self.panel, *self.buttons):
            widget.set_palette(p)
        self.tint(p)

    def showEvent(self, event):
        super().showEvent(event)
        self.tint(self.p)

    # -- drag and drop ----------------------------------------------------
    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if urls and urls[0].toLocalFile().lower().endswith(SCORE_SUFFIXES):
            event.acceptProposedAction()
            self.drop_hint.raise_()
            self.drop_hint.show()

    def dragLeaveEvent(self, event):
        self.drop_hint.hide()

    def dropEvent(self, event):
        self.drop_hint.hide()
        self.file_dropped.emit(event.mimeData().urls()[0].toLocalFile())

    def closeEvent(self, event):
        self.closing.emit()
        super().closeEvent(event)
