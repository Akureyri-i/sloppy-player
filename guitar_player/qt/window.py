"""Main window layout. Behaviour lives in controller.py; this module only
builds widgets and exposes them.

The two games work differently, so they get two layouts.
Shared: the top bar (the game switch in the middle, opening a score, settings) and the
player bar (transport, the whole piece as the progress bar, listening, status, F1-F3).
Desert Bus is played like a keyboard and a change plays at once: the score on the left,
the arrangement always open on the right. Snowday is played like a guitar from a song in
the game: the steps of that song on top (指法谱), the fretboard, the song's import state,
and a short arrangement summary whose controls open on 调整 (in 曲谱模式 a change means
importing the song again).
The song head, the score panel and the arrangement controls are single widgets that
move to the chosen game's page.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QListWidget, QMainWindow, QMenu, QScrollArea,
                               QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from ..i18n import tr
from ..midi import SCORE_SUFFIXES
from ..model import MENU_MODES
from .common import ElidedLabel, IconButton, LinkLabel, Slider, ValueBox, label, tabular_font
from .panel import ScorePanel
from .snowview import StepStrip
from .theme import CUT, DEFAULT, palette as find_palette
from .widgets import GameSwitch, Keycap, RoundButton, Segmented, app_icon
from .winstyle import tint_title_bar

GENERAL, SONG = 'general', 'song'      # Snowday's two ways to play (Config.snow_song)
SHORT = 700                            # px: below this window height the Snowday page packs tighter
STATUS = 190                           # px: the longest status text in the player bar of the smallest window
SNOW_ROWS = 114                        # px: the Snowday page's title row, margins and gaps
CARDS = 256                            # px: the cards beside the fretboard, their text 32 less
CARD_TEXT = CARDS-32


class StatTile(QFrame):
    """A number, an optional total after it, and what it counts."""

    def __init__(self, caption):
        super().__init__(objectName='Stat')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(11, 8, 11, 8)
        layout.setSpacing(0)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.value = label('', 'stat')
        self.total = label('', 'secondary')
        row.addWidget(self.value)
        row.addWidget(self.total, 0, Qt.AlignBottom)
        row.addStretch(1)
        layout.addLayout(row)
        self.caption = label(caption, 'secondary')
        layout.addWidget(self.caption)

    def set_values(self, value, total=''):
        self.value.setText(value)
        self.total.setText(total)
        self.total.setVisible(bool(total))


class ArrangementControls(QWidget):
    """How the piece is arranged: Desert Bus shows it in its side panel, Snowday in the
    popup that 调整 opens."""

    def __init__(self, palette):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(label(tr('main.mode'), 'label'))
        self.mode_switch = Segmented({mode: tr('mode.'+mode) for mode in MENU_MODES}, accent=True)
        layout.addWidget(self.mode_switch)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.played_tile = StatTile(tr('stat.played'))
        self.moved_tile = StatTile(tr('stat.moved'))
        tiles.addWidget(self.played_tile, 1)
        tiles.addWidget(self.moved_tile, 1)
        layout.addSpacing(2)
        layout.addLayout(tiles)
        self.summary = label('', 'secondary')
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.model_hint = LinkLabel(tr('main.model_hint'))
        self.model_hint.hide()
        layout.addWidget(self.model_hint)
        layout.addSpacing(10)

        self.simplify_value = label('0%', 'value')
        self.simplify_slider = Slider()
        self.simplify_slider.setRange(0, 20)
        self._slider_block(layout, tr('main.simplify'), self.simplify_value, self.simplify_slider,
                           (tr('main.simplify_none'), tr('main.simplify_most')))
        layout.addSpacing(8)
        self.speed_box = ValueBox(objectName='Value')
        self.speed_box.setRange(.25, 4.)
        self.speed_box.setSingleStep(.05)
        self.speed_box.setDecimals(2)
        self.speed_box.setSuffix('×')
        self.speed_box.setValue(1.)
        self.speed_box.setAlignment(Qt.AlignRight)
        self.speed_box.setFixedWidth(70)
        self.speed_box.setKeyboardTracking(False)
        self.speed_slider = Slider()
        self.speed_slider.setRange(25, 400)
        self.speed_slider.setValue(100)
        self._slider_block(layout, tr('main.speed'), self.speed_box, self.speed_slider, ('0.25×', '4×'))
        layout.addSpacing(8)
        layout.addWidget(label(tr('main.tracks'), 'label'))
        self.track_list = QListWidget(objectName='TrackList')
        self.track_list.setFixedHeight(40)
        layout.addWidget(self.track_list)
        self.restore_button = IconButton(tr('main.restore'), 'ghost')
        self.restore_button.hide()
        layout.addWidget(self.restore_button, 0, Qt.AlignLeft)

    def set_short(self, short):
        """A short window leaves out the slider ends."""
        for scale in self.scales:
            scale.setVisible(not short)

    def _slider_block(self, layout, title, value_widget, slider, ends):
        row = QHBoxLayout()
        row.addWidget(label(title, 'label'))
        row.addStretch(1)
        row.addWidget(value_widget)
        layout.addLayout(row)
        layout.addWidget(slider)
        scale = QWidget()
        row = QHBoxLayout(scale)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(label(ends[0], 'hint'))
        row.addStretch(1)
        row.addWidget(label(ends[1], 'hint'))
        layout.addWidget(scale)
        self.scales = getattr(self, 'scales', [])+[scale]


class MainWindow(QMainWindow):
    file_dropped = Signal(str)
    closing = Signal()

    def __init__(self, palette=None):
        super().__init__()
        self.setWindowTitle('Sloppy Player')
        self.setWindowIcon(app_icon())
        self.resize(1120, 720)
        self.setMinimumSize(900, 600)
        self.setAcceptDrops(True)
        self.p = palette or find_palette(DEFAULT)
        self.buttons = []
        self.game = None
        self._build()
        self.apply_palette(self.p)
        self.set_game('desert_bus')

    # -- layout ---------------------------------------------------------
    def _build(self):
        root = QWidget(objectName='Root')
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_top())

        # Shared parts, placed on the chosen game's page by set_game.
        self.head = QWidget()
        head = QVBoxLayout(self.head)
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(2)
        self.title = ElidedLabel(tr('main.no_song'), 'title')
        self.subtitle = label('', 'secondary')
        head.addWidget(self.title)
        head.addWidget(self.subtitle)
        self.panel = ScorePanel(self.p, footer=False)
        self.controls = ArrangementControls(self.p)
        for name in ('mode_switch', 'summary', 'model_hint', 'simplify_value', 'simplify_slider', 'speed_box',
                     'speed_slider', 'track_list', 'restore_button', 'played_tile', 'moved_tile'):
            setattr(self, name, getattr(self.controls, name))
        self.buttons.append(self.restore_button)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_desert())
        self.pages.addWidget(self._build_snow())
        outer.addWidget(self.pages, 1)
        outer.addWidget(self._build_player())

    def _build_top(self):
        bar = QFrame(objectName='TopBar')
        bar.setFixedHeight(64)
        grid = QGridLayout(bar)
        grid.setContentsMargins(22, 0, 22, 0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(2, 1)
        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = label()
        logo.setPixmap(app_icon().pixmap(28, 28))
        brand.addWidget(logo)
        brand.addWidget(label('Sloppy Player', 'brand'))
        brand.addStretch(1)
        grid.addLayout(brand, 0, 0)
        self.game_switch = GameSwitch(self.p)
        grid.addWidget(self.game_switch, 0, 1)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        self.open_button = self._button(actions, tr('main.open'), icon='open')
        self.paste_button = self._button(actions, '', icon='paste')
        self.paste_button.setToolTip(tr('main.paste'))
        self.settings_button = self._button(actions, '', icon='settings')
        self.settings_button.setToolTip(tr('main.settings'))
        for button in (self.paste_button, self.settings_button):
            button.setProperty('kind', 'icon')
        grid.addLayout(actions, 0, 2)
        return bar

    def _build_desert(self):
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(22, 2, 22, 18)
        row.setSpacing(18)
        self.desert_stage = QVBoxLayout()
        self.desert_stage.setSpacing(14)
        row.addLayout(self.desert_stage, 1)
        inspector = QFrame(objectName='Card')
        # Wide enough for the three arrangement names in every language.
        inspector.setFixedWidth(max(276, self.controls.mode_switch.sizeHint().width()+48))
        column = QVBoxLayout(inspector)
        column.setContentsMargins(0, 16, 0, 16)
        column.setSpacing(8)
        body, self.inspector = self._scroll()
        self.inspector.setContentsMargins(18, 0, 14, 0)
        self.inspector.addStretch(1)
        column.addWidget(body, 1)
        buttons = QVBoxLayout()
        buttons.setContentsMargins(18, 0, 18, 0)
        column.addLayout(buttons)
        self.export_button = self._button(buttons, tr('main.export'), icon='export')
        self.export_menu = QMenu(self)
        self.export_midi = self.export_menu.addAction(tr('export.menu_midi'))
        self.export_musicxml = self.export_menu.addAction(tr('export.menu_musicxml'))
        self.export_sheet = self.export_menu.addAction(tr('export.menu_sheet'))
        self.export_song = self.export_menu.addAction(tr('export.menu_song'))
        self.export_button.clicked.connect(lambda: self._show_export(self.export_button))
        row.addWidget(inspector)
        return page

    def _build_snow(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(22, 2, 22, 18)
        column.setSpacing(12)
        self.snow_head = QHBoxLayout()
        self.snow_head.setSpacing(10)
        self.snow_head.addStretch(1)
        style = QHBoxLayout()
        style.setSpacing(10)
        style.addWidget(label(tr('main.play_style'), 'label'))
        self.style_switch = Segmented({GENERAL: tr('style.general'), SONG: tr('style.song')}, accent=True)
        style.addWidget(self.style_switch)
        self.snow_head.addLayout(style)
        column.addLayout(self.snow_head)

        self.strip_card = QFrame(objectName='Card')
        strip = QVBoxLayout(self.strip_card)
        strip.setContentsMargins(2, 0, 2, 0)
        self.strip = StepStrip(self.p)
        strip.addWidget(self.strip)
        column.addWidget(self.strip_card)

        self.snow_main = QHBoxLayout()
        self.snow_main.setSpacing(16)
        side = QWidget()
        side.setFixedWidth(CARDS)
        cards = QVBoxLayout(side)
        cards.setContentsMargins(0, 0, 0, 0)
        cards.setSpacing(14)
        cards.addWidget(self._build_song_card())
        cards.addWidget(self._build_arrangement_card())
        cards.addStretch(1)
        self.snow_main.addWidget(side)
        column.addLayout(self.snow_main, 1)

        # 调整: the arrangement controls in a popup beside the summary.
        self.popover = QFrame(self, Qt.Popup)
        self.popover.setObjectName('Popover')
        self.popover.setFixedWidth(312)
        frame = QVBoxLayout(self.popover)
        frame.setContentsMargins(0, 16, 0, 16)
        body, self.popover_layout = self._scroll()
        self.popover_layout.setContentsMargins(18, 0, 14, 0)
        self.popover_note = label(tr('main.adjust_note'), 'note')
        self.popover_note.setWordWrap(True)
        self.popover_layout.addWidget(self.popover_note)
        frame.addWidget(body)
        self.popover_body = body
        return page

    @staticmethod
    def _scroll():
        """A scroll area for content that a short window cannot hold; (area, its layout)."""
        area = QScrollArea(objectName='SideScroll')
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget(objectName='SideContent')
        area.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setSpacing(8)
        return area, layout

    def _build_song_card(self):
        card = QFrame(objectName='Card')
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        self.song_label = label(tr('song.in_game'), 'label')
        layout.addWidget(self.song_label)
        self.song_name = label('', 'song')
        layout.addWidget(self.song_name)
        self.song_meta = label('', 'secondary')
        self.song_meta.setWordWrap(True)
        layout.addWidget(self.song_meta)
        self.song_status = label('')
        self.song_status.setWordWrap(True)
        self.song_status.setTextFormat(Qt.RichText)
        layout.addWidget(self.song_status)
        self.song_note = label('', 'secondary')
        self.song_note.setWordWrap(True)
        layout.addWidget(self.song_note)
        buttons = QHBoxLayout()
        buttons.setSpacing(12)
        self.copy_button = IconButton(tr('song.copy'), 'soft', 'copy')
        self.buttons.append(self.copy_button)
        buttons.addWidget(self.copy_button)
        self.snow_setup = LinkLabel(tr('song.setup'))      # wraps when a language needs the room
        buttons.addWidget(self.snow_setup, 1)
        layout.addSpacing(4)
        layout.addLayout(buttons)
        self.song_card = card
        return card

    def _build_arrangement_card(self):
        card = QFrame(objectName='Card')
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(7)
        top = QHBoxLayout()
        top.setSpacing(14)
        top.addWidget(label(tr('main.arrangement'), 'label'))
        top.addStretch(1)
        self.adjust_link = LinkLabel(tr('main.adjust'))
        self.adjust_link.setWordWrap(False)
        top.addWidget(self.adjust_link)
        self.snow_export = LinkLabel(tr('main.export'))
        self.snow_export.setWordWrap(False)
        self.snow_export.clicked.connect(lambda: self._show_export(self.snow_export))
        top.addWidget(self.snow_export)
        layout.addLayout(top)
        self.arrangement_short = label('', 'value')
        self.arrangement_short.setWordWrap(True)
        layout.addWidget(self.arrangement_short)
        self.arrangement_lines = QWidget()
        grid = QGridLayout(self.arrangement_lines)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(7)
        self.arrangement_values = {}
        for row, key in enumerate(('main.mode', 'main.simplify', 'main.speed', 'main.played')):
            grid.addWidget(label(tr(key), 'secondary'), row, 0)
            value = label('', 'value')
            grid.addWidget(value, row, 1, Qt.AlignRight)
            self.arrangement_values[key] = value
        layout.addWidget(self.arrangement_lines)
        self.arrangement_card = card
        return card

    def _build_player(self):
        bar = QFrame(objectName='PlayerBar')
        bar.setFixedHeight(76)
        row = QHBoxLayout(bar)
        row.setContentsMargins(22, 0, 22, 0)
        row.setSpacing(10)
        self.play_button = RoundButton('play_solid', 'play', tr('main.play'))
        self.pause_button = RoundButton('pause_solid', tip=tr('main.pause'))
        self.stop_button = RoundButton('stop_solid', tip=tr('main.stop'))
        for button in (self.play_button, self.pause_button, self.stop_button):
            row.addWidget(button)
        row.addSpacing(6)
        self.time_label = label('0:00', 'secondary')
        self.duration_label = label('0:00', 'secondary')
        for clock_label in (self.time_label, self.duration_label):
            clock_label.setFont(tabular_font())
            clock_label.setMinimumWidth(34)
            clock_label.setAlignment(Qt.AlignCenter)
        row.addWidget(self.time_label)
        self.panel.minimap.setFixedHeight(38)
        row.addWidget(self.panel.minimap, 1)
        row.addWidget(self.duration_label)
        row.addSpacing(6)
        self.listen_button = self._button(row, tr('main.listen'), 'ghost', 'listen')
        self.status = ElidedLabel('', 'secondary')
        self.status.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self.set_status('')
        row.addWidget(self.status)
        self.keycaps = []
        for key, text in (('F1', tr('main.key_play')), ('F2', tr('main.key_pause')), ('F3', tr('main.key_stop'))):
            cap = Keycap(key, self.p)
            cap.setFixedSize(30, 26)
            self.keycaps.append(cap)
            row.addSpacing(4)
            row.addWidget(cap)
            row.addWidget(label(text, 'secondary'))
        return bar

    def _button(self, layout, text, kind=None, icon=None):
        widget = IconButton(text, kind, icon)
        layout.addWidget(widget)
        self.buttons.append(widget)
        return widget

    def set_status(self, text):
        """The status beside the keys, as wide as its text up to STATUS px (more in a wider
        window), then cut short."""
        self.status.ensurePolished()
        limit = STATUS+max(0, self.width()-900)//2
        self.status.setFixedWidth(min(limit, QFontMetrics(self.status.font()).horizontalAdvance(text)+6) if text else 0)
        self.status.set_full_text(text)

    def _show_export(self, anchor):
        self.export_menu.exec(anchor.mapToGlobal(QPoint(0, anchor.height())))

    # -- the game's page ----------------------------------------------------
    def set_game(self, game):
        """The page of the game: its layout, with the song head, the score panel and the
        arrangement controls moved onto it, and its export formats."""
        self.game = game
        self.game_switch.set_value(game)
        self.popover.hide()
        if game == 'snow_day':
            self.pages.setCurrentIndex(1)
            self.snow_head.insertWidget(0, self.head, 1)
            self.snow_main.insertWidget(0, self.panel, 1)
            self.popover_layout.insertWidget(0, self.controls)
        else:
            self.pages.setCurrentIndex(0)
            self.desert_stage.insertWidget(0, self.head)
            self.desert_stage.insertWidget(1, self.panel, 1)
            self.inspector.insertWidget(0, self.controls)
        self.controls.show()
        self.export_sheet.setVisible(game == 'desert_bus')     # ml3czus sheets are Desert Bus only
        self._fit_height()

    def show_adjust(self):
        """The arrangement controls beside the summary card, over the fretboard."""
        content = self.popover_body.widget()
        self.popover_body.setFixedHeight(min(content.sizeHint().height(), self.height()-120))
        self.popover.adjustSize()
        card = self.arrangement_card
        corner = card.mapToGlobal(QPoint(-self.popover.width()-12, card.height()))
        top = max(self.mapToGlobal(QPoint(0, 70)).y(), corner.y()-self.popover.height())
        self.popover.move(corner.x(), top)
        self.popover.show()

    def set_song_card(self, name='', meta='', status='', tone='muted', button=None, primary=False, note=''):
        """The game's song: its name (the part after ' · ' in the accent colour), what it
        holds, where it stands ('ok', 'warn' or 'muted') and a note under that, and the
        copy button's text (None: no button)."""
        self.song_name.setToolTip(name)
        if ' · ' in name:
            # One line: a long title is cut, its code never is.
            title, code = name.rsplit(' · ', 1)
            self.song_name.ensurePolished()
            metrics = QFontMetrics(self.song_name.font())
            title = metrics.elidedText(title, Qt.ElideRight, CARD_TEXT-metrics.horizontalAdvance(' · '+code)-4)
            name = f'{escape(title)} · <span style="color:{self.p.accent}">{code}</span>'
        self.song_name.setText(name)
        self.song_name.setVisible(bool(name))
        self.song_meta.setText(meta)
        self.song_meta.setVisible(bool(meta))
        colour = {'ok': '#0f8a5f' if not self.p.dark else '#4ade80', 'warn': CUT[self.p.dark]}.get(tone, self.p.text2)
        text_colour = colour if tone == 'warn' else self.p.text2
        self.song_status.setText(f'<span style="color:{colour}">●</span>&nbsp; '
                                 f'<span style="color:{text_colour}">{status}</span>' if status else '')
        self.song_status.setVisible(bool(status))
        self.song_note.setText(note)
        self.song_note.setVisible(bool(note))
        # Wrapped text: keep every line.
        for widget in (self.song_meta, self.song_status, self.song_note):
            widget.ensurePolished()
            widget.setMinimumHeight(widget.heightForWidth(CARD_TEXT) if widget.text() else 0)
        self.copy_button.setVisible(button is not None)
        if button is not None:
            self.copy_button.setText(' '+button)
            self.copy_button.setProperty('kind', 'primary' if primary else 'soft')
            self.copy_button.style().unpolish(self.copy_button)
            self.copy_button.style().polish(self.copy_button)
            self.copy_button.set_palette(self.p)
            self.copy_button.setMinimumWidth(self.copy_button.sizeHint().width())
        self._fit_height()

    def set_arrangement_summary(self, mode='', simplify='', speed='', played=''):
        for key, value in zip(('main.mode', 'main.simplify', 'main.speed', 'main.played'), (mode, simplify, speed, played)):
            self.arrangement_values[key].setText(value)
        self.arrangement_short.setText(' · '.join(v for v in (mode, simplify, speed) if v))

    def _fit_height(self):
        short = self.height() < SHORT
        self.strip_card.setFixedHeight(112 if short else 150)
        self.song_label.setVisible(not short)
        # The arrangement in full where both cards have room for it, else in one line.
        brief = short
        for brief in ((True,) if short else (False, True)):
            self.arrangement_lines.setVisible(not brief)
            self.arrangement_short.setVisible(brief)
            needed = sum(card.layout().totalMinimumSize().height() for card in (self.song_card, self.arrangement_card))
            if needed <= self.pages.height()-self.strip_card.height()-SNOW_ROWS:
                break
        self.controls.set_short(short)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_height()
        self.set_status(self.status.full)

    # -- appearance -----------------------------------------------------
    def apply_palette(self, p):
        self.p = p
        self.game_switch.set_palette(p)
        for widget in self.buttons:
            widget.set_palette(p)
        for button in (self.play_button, self.pause_button, self.stop_button):
            button.set_palette(p)
        for cap in self.keycaps:
            cap.set_palette(p)
        self.strip.set_palette(p)
        self.panel.set_palette(p)
        tint_title_bar(self, p)

    def showEvent(self, event):
        super().showEvent(event)
        tint_title_bar(self, self.p)

    # -- drag and drop ----------------------------------------------------
    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if urls and urls[0].toLocalFile().lower().endswith(SCORE_SUFFIXES):
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.file_dropped.emit(event.mimeData().urls()[0].toLocalFile())

    def closeEvent(self, event):
        self.closing.emit()
        super().closeEvent(event)
