"""Colour tokens, contrast checks and the Qt style sheet.

A palette is flat: three tones (chrome around the stage, the stage the score is on,
raised controls), two inks, one accent, and a colour for each of the six strings. A
string keeps its colour in every view; state is shown another way: what is played
fades into the stage (gone), what sounds is ringed in the accent. The accent marks the
play key, the playhead and the main choice, nothing else.

Each game has a palette of its own ('desert', 'snow'), used by default (GAME: colours
follow the game). The other palettes serve both games; Snowday then swaps in an ice-blue
accent. tests/test_qt_theme.py keeps every text and mark readable on what it sits on.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import tempfile

from .. import i18n


def font_families():
    """Segoe UI for Latin and Cyrillic; the CJK face that matches the interface language."""
    cjk = ('Microsoft JhengHei UI', 'Microsoft YaHei UI') if i18n.current == 'zh-TW' else ('Microsoft YaHei UI',)
    return ['Segoe UI Variable Text', 'Segoe UI', *cjk]


def mix(a, b, amount):
    """Blend colour a toward b."""
    a, b = a.lstrip('#'), b.lstrip('#')
    parts = (round(int(a[i:i+2], 16)*(1-amount)+int(b[i:i+2], 16)*amount) for i in (0, 2, 4))
    return '#'+''.join(f'{v:02x}' for v in parts)


@dataclass(frozen=True)
class Palette:
    name: str        # id; the shared ones are shown as tr('theme.<name>')
    dark: bool
    chrome: str      # top bar, side panel, player bar
    stage: str       # the score's background
    raised: str      # buttons, the chosen option
    sunken: str      # the groove of switches and sliders
    line: str
    text: str
    text2: str       # secondary text: captions, labels
    accent: str
    on_accent: str
    notes: tuple[str, ...]      # by string, low to high

    @property
    def surfaces(self):
        return self.chrome, self.stage, self.raised, self.sunken

    @property
    def edge(self):
        """The lower edge of an accent key."""
        return mix(self.accent, '#000000', .32)

    @property
    def cap_edge(self):
        return mix(self.chrome, '#000000', .45) if self.dark else mix(self.line, self.text, .16)

    @property
    def band(self):
        """Every other row of the score."""
        return mix(self.stage, self.text, .035) if self.dark else mix(self.stage, self.chrome, .45)

    @property
    def outside(self):
        """Beyond the guitar's range."""
        return mix(self.stage, self.chrome, .85)

    @property
    def board(self):
        return mix(self.chrome, '#000000', .1) if self.dark else self.chrome

    @property
    def faint(self):
        """Marks that only orient: the part of the piece still to come, idle strings."""
        return mix(self.text2, self.stage, .38)

    def gone(self, note):
        """A string's colour once the note is over."""
        return mix(note, self.stage, .66)


PALETTES = {p.name: p for p in (
    # Desert Bus: pale sand, one true red; string colours like mineral pigments.
    Palette('desert', False, chrome='#e8dcc7', stage='#f7f1e6', raised='#fffaf1', sunken='#d8c9af', line='#d5c6ab',
            text='#241d17', text2='#5f5243', accent='#c61f27', on_accent='#ffffff',
            notes=('#5853a3', '#078eb7', '#01784a', '#a07d18', '#844100', '#af5a7e')),
    # Snowday: deep indigo, one warm light; string colours like cold light.
    Palette('snow', True, chrome='#1c1e52', stage='#262964', raised='#383c86', sunken='#131540', line='#3d418c',
            text='#f3f2ff', text2='#bcbff0', accent='#ffc469', on_accent='#2d1b04',
            notes=('#a088d2', '#62c3ee', '#12a194', '#a8b460', '#c87560', '#f59ebc')),
    # Light: neutral, indigo accent.
    Palette('frost', False, chrome='#e7e9f1', stage='#f8f9fc', raised='#ffffff', sunken='#d6d9e5', line='#ced2df',
            text='#151922', text2='#4b5262', accent='#4a4ed3', on_accent='#ffffff',
            notes=('#4a4ed3', '#0d7f72', '#bb5a0e', '#bf3a74', '#1d6fb0', '#687a10')),
    # Light: rice paper, cinnabar accent.
    Palette('paper', False, chrome='#ede5d8', stage='#fbf8f1', raised='#fffdf9', sunken='#ddd2c0', line='#d8ccb8',
            text='#221b13', text2='#594a39', accent='#b0411d', on_accent='#ffffff',
            notes=('#b0411d', '#2d7656', '#8a6710', '#3c64a3', '#9a3d6c', '#6656a6')),
    # Dark: graphite, cool and quiet.
    Palette('night', True, chrome='#17181d', stage='#1f2127', raised='#30333d', sunken='#0c0d10', line='#363943',
            text='#eceef3', text2='#aeb3c1', accent='#8f93f8', on_accent='#15164a',
            notes=('#8f93f8', '#4fd1c0', '#f5a95b', '#f07fb0', '#6cb6f5', '#b9d36a')),
    # Dark: stage-lit wood, amber accent.
    Palette('amber', True, chrome='#1b1611', stage='#251e17', raised='#3b3127', sunken='#100c09', line='#43382c',
            text='#f4ece2', text2='#c8b8a5', accent='#f0a63c', on_accent='#2a1700',
            notes=('#f0a63c', '#e5795f', '#7fc4a8', '#d9c25e', '#8fb2e8', '#d68fc0')),
    # Dark: deep navy with rhythm-game neon.
    Palette('neon', True, chrome='#0e1122', stage='#161b33', raised='#283158', sunken='#070915', line='#2f3864',
            text='#eaf0ff', text2='#afb9da', accent='#3ee0d0', on_accent='#032b28',
            notes=('#3ee0d0', '#ff5fa2', '#9a88ff', '#ffd166', '#5fb3ff', '#7ee081')),
)}
GAME = 'game'                                            # the choice "follow the game"
OF_GAME = {'desert_bus': 'desert', 'snow_day': 'snow'}
SHARED = tuple(name for name in PALETTES if name not in OF_GAME.values())
DEFAULT = GAME
# Snowday's ice blue (accent, label on it) in each shared palette, so that the two games
# still look different.
SNOW = {'frost': ('#0a73a3', '#ffffff'), 'paper': ('#1f6a96', '#ffffff'), 'night': ('#63c4f0', '#05263a'),
        'amber': ('#7cc7ea', '#05263a'), 'neon': ('#a9c8ff', '#0b1a3a')}
# Notes cut short by the next note on their string, warnings (light, dark palettes); a task done.
CUT = {False: '#a53706', True: '#fb923c'}
DONE = {False: '#0b6e4b', True: '#4ade80'}


def palette(colours=GAME, game='desert_bus'):
    """The palette for the chosen colours (GAME, or a shared palette's name) and the game."""
    if colours not in SHARED:
        return PALETTES[OF_GAME[game]]
    if game != 'snow_day':
        return PALETTES[colours]
    accent, on_accent = SNOW[colours]
    return replace(PALETTES[colours], accent=accent, on_accent=on_accent)


def _channel(value):
    value /= 255
    return value/12.92 if value <= .03928 else ((value+.055)/1.055)**2.4


def luminance(colour):
    colour = colour.lstrip('#')
    r, g, b = (_channel(int(colour[i:i+2], 16)) for i in (0, 2, 4))
    return .2126*r+.7152*g+.0722*b


def contrast(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high+.05)/(low+.05)


def readable_on(fill):
    """Label colour for text drawn on a coloured block (fret keys on note chips)."""
    dark, light = '#1b1720', '#ffffff'
    return dark if contrast(fill, dark) >= contrast(fill, light) else light


def _check_image(colour):
    """Tick mark for check boxes; style sheets can only take images from files."""
    folder = Path(tempfile.gettempdir())/'midi-guitar-player'
    folder.mkdir(exist_ok=True)
    path = folder/f'check-{colour.lstrip("#")}.svg'
    if not path.exists():
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
                        f'<path d="M3.5 8.5l3 3 6-7" fill="none" stroke="{colour}" stroke-width="2" '
                        'stroke-linecap="round" stroke-linejoin="round"/></svg>', encoding='utf-8')
    return path.as_posix()


def style_sheet(p: Palette) -> str:
    hover = mix(p.raised, p.text, .06)
    pressed = mix(p.raised, p.text, .12)
    off = mix(p.text2, p.chrome, .45)
    field = p.stage if p.dark else p.raised
    return f"""
* {{ color: {p.text}; }}
QMainWindow, QDialog, #Root {{ background: {p.chrome}; }}
#Stage {{ background: {p.stage}; }}
QLabel {{ background: transparent; }}
QLabel[role="secondary"] {{ color: {p.text2}; }}
QLabel[role="small"] {{ color: {p.text2}; font-size: 9pt; }}
QLabel[role="title"] {{ font-size: 12pt; font-weight: 600; }}
QLabel[role="heading"] {{ font-size: 15pt; font-weight: 600; }}
QLabel[role="label"] {{ color: {p.text2}; font-size: 9pt; font-weight: 600; }}
QLabel[role="value"] {{ font-weight: 600; }}
QLabel[role="notice"] {{ background: {p.sunken}; border-radius: 8px; padding: 8px 12px; }}
QLabel[role="link"] {{ text-decoration: underline; }}
QLabel[role="link"]:focus {{ background: {p.raised}; }}
#SideScroll, #SideContent {{ background: transparent; border: none; }}
#Rule {{ background: {p.line}; }}
#Popover {{ background: {p.chrome}; border: 1px solid {p.line}; border-radius: 12px; }}
QPushButton {{
    background: {p.raised}; border: 2px solid transparent; border-radius: 8px; padding: 5px 13px; min-height: 22px;
}}
QPushButton:hover {{ background: {hover}; }}
QPushButton:pressed {{ background: {pressed}; }}
QPushButton:focus {{ border-color: {p.text2}; }}
QPushButton:disabled {{ color: {off}; }}
QPushButton[kind="primary"] {{ background: {p.accent}; color: {p.on_accent}; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: {mix(p.accent, p.text, .12)}; }}
QPushButton[kind="primary"]:disabled {{ background: {p.sunken}; color: {off}; }}
QPushButton[kind="key"] {{ font-weight: 600; }}
QPushButton[kind="icon"] {{ background: transparent; padding: 5px 7px; }}
QPushButton[kind="icon"]:hover {{ background: {p.raised}; }}
#Segmented {{ background: {p.sunken}; border-radius: 9px; }}
#Segmented QPushButton {{ background: transparent; border-radius: 7px; padding: 3px 12px; min-height: 20px; color: {p.text2}; }}
#Segmented QPushButton:hover {{ color: {p.text}; }}
#Segmented QPushButton:checked {{ background: {p.raised}; color: {p.text}; font-weight: 600; }}
#Segmented QPushButton:disabled {{ color: {off}; }}
#Tabs QPushButton {{
    background: transparent; color: {p.text2}; border: none; border-radius: 0; border-bottom: 2px solid transparent;
    border-top: 2px solid transparent; padding: 0; min-height: 38px;
}}
#Tabs QPushButton:hover, #Tabs QPushButton:focus {{ color: {p.text}; }}
#Tabs QPushButton:focus {{ border-bottom-color: {p.text2}; }}
#Tabs QPushButton:checked {{ color: {p.text}; font-weight: 600; border-bottom-color: {p.text}; }}
#Tabs QPushButton:disabled {{ color: {off}; }}
#Nav QPushButton {{ background: transparent; color: {p.text2}; text-align: left; padding: 5px 12px; }}
#Nav QPushButton:hover {{ color: {p.text}; }}
#Nav QPushButton:checked {{ background: {p.raised}; color: {p.text}; font-weight: 600; }}
QComboBox {{
    background: {field}; border: 1px solid {p.line}; border-radius: 8px; padding: 5px 12px; min-height: 22px;
    combobox-popup: 0;
}}
QComboBox:hover, QComboBox:focus {{ border-color: {p.text2}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBoxPrivateContainer {{ background: {p.raised}; border: 1px solid {p.line}; }}
QComboBox QAbstractItemView {{ background: {p.raised}; border: none; outline: none; padding: 4px; }}
QComboBox QAbstractItemView::item {{ min-height: 32px; padding: 0 10px; border-radius: 6px; color: {p.text}; }}
QComboBox QAbstractItemView::item:hover {{ background: {hover}; }}
QComboBox QAbstractItemView::item:selected {{ background: {pressed}; color: {p.text}; }}
QSlider:horizontal {{ min-height: 24px; }}
QSlider::groove:horizontal {{ height: 4px; background: {p.sunken}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {p.text}; border-radius: 2px; }}
QSlider[centred="true"]::sub-page:horizontal {{ background: {p.sunken}; }}
QSlider::handle:horizontal {{ background: {p.text}; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; }}
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus {{ background: {mix(p.text, p.chrome, .22)}; }}
QSlider::groove:horizontal:disabled, QSlider::sub-page:horizontal:disabled {{ background: {p.sunken}; }}
QSlider::handle:horizontal:disabled {{ background: {off}; }}
QSpinBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit {{
    background: {field}; border: 1px solid {p.line}; border-radius: 8px; padding: 4px 10px;
    selection-background-color: {p.text2}; selection-color: {p.chrome};
}}
QSpinBox, QDoubleSpinBox, QLineEdit {{ min-height: 22px; }}
QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus, QPlainTextEdit:focus {{ border-color: {p.text2}; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}
QDoubleSpinBox#Value {{ background: transparent; border-color: transparent; font-weight: 600; padding: 2px 0; margin: 0; }}
QDoubleSpinBox#Value:hover, QDoubleSpinBox#Value:focus {{ border-color: {p.line}; }}
QListWidget {{ background: transparent; border: none; outline: none; padding: 0; }}
QListWidget::item {{ min-height: 28px; border-radius: 6px; }}
QListWidget::item:hover, QListWidget::item:selected {{ background: transparent; color: {p.text}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator, QListWidget::indicator {{
    width: 14px; height: 14px; border: 1.5px solid {p.text2}; border-radius: 4px; background: transparent;
}}
QCheckBox::indicator:checked, QListWidget::indicator:checked {{
    background: {p.text}; border-color: {p.text}; image: url({_check_image(p.chrome)});
}}
QCheckBox:disabled, QComboBox:disabled {{ color: {off}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {mix(p.line, p.text, .15)}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {p.text2}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {mix(p.line, p.text, .15)}; border-radius: 3px; min-width: 30px; }}
QScrollBar::handle:horizontal:hover {{ background: {p.text2}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; width: 0; background: none; }}
QAbstractScrollArea::corner {{ background: transparent; border: none; }}
QMenu {{ background: {p.raised}; border: 1px solid {p.line}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {pressed}; }}
QPlainTextEdit#Sheet {{ font-family: Consolas, "Cascadia Mono", monospace; }}
QToolTip {{ background: {p.raised}; color: {p.text}; border: 1px solid {p.line}; padding: 4px 8px; }}
"""
