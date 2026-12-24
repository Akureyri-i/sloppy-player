"""Snowday's views. The game holds the strings at the imported song's current step; Z / X
move a step, and a string sounds one note at a time. In 通用模式 the song's step k holds
every string at fret k, so a step is a fret position; in 曲谱模式 (visual.song_steps) each
step is a hand shape of the piece's own song.

指法谱 (StepStrip): the steps around the playhead in playing order: a chord chart each in
曲谱模式 (in songs that use the whole neck, the frets on one long six-line tab) with its
number in the game's song (and the keys to it, where the player goes back to earlier
steps), the fret in 通用模式; the current one on a raised block, a click moves the playhead.
指板 (FretboardView): the neck at the playhead: what the hand holds, what changes at the
next step, the notes still sounding, and a brief cross where a note was cut short.
六线谱 (TabView): a tab-style timeline: the fret of each pluck, how long it really
sounds, the cut-short remainder dashed, the score's X's, and the steps on top.
"""
from __future__ import annotations

from bisect import bisect_right
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..i18n import tr
from ..model import SNOW_DAY
from .keyboardview import FADE, KeyboardView
from .scoreview import DetailView, clock, draw_cross, draw_ring, note_name
from .theme import CUT, mix, readable_on
from .widgets import draw_key, font

BOARD, TAB = 'board', 'tab'
FRETS = SNOW_DAY.frets
STRINGS = len(SNOW_DAY.string_keys)
CROSS = .45      # seconds the cut-short cross stays on the fretboard
WIDE = 5         # frets from the lowest to the highest that still make one hand's position
GUTTER = 84      # the string keys, left of the neck and of the steps


def position_at(moves, t):
    """(fret, seconds since it moved there, previous fret or None, next fret or None)."""
    i = bisect_right([m for m, _ in moves], t+1e-6)-1
    before = moves[i-1][1] if i > 0 else None
    after = moves[i+1][1] if i+1 < len(moves) else None
    return moves[i][1], t-moves[i][0], before, after


def step_at(steps, t):
    return max(0, bisect_right([s[0] for s in steps], t+1e-6)-1)


def presses(steps, i):
    """The keys that lead to the i-th step played: X once or more, or Z to go back."""
    moved = steps[i][3]-steps[i-1][3] if i else 0
    return (SNOW_DAY.next_key if moved > 0 else SNOW_DAY.previous_key).upper()*abs(moved)


def is_chord(name):
    """snowsong.name gives a chord's name, or the frets (x-3-2-0-1-0) of other shapes."""
    return '-' not in name


def hand_span(shape):
    fretted = [f for f in shape if f > 0]
    return (min(fretted), max(fretted)) if fretted else None


def draw_chord(painter, rect, shape, dots, p):
    """A chord chart: strings upright, low E on the left, frets downward from the base
    fret (its number beside the first row when not the nut); x unused, o open."""
    span = hand_span(shape)
    base = 1 if not span or span[1] <= 4 else span[0]
    rows = max(4, (span[1] if span else 1)-base+1)
    left, top = rect.left()+12, rect.top()+12
    gx, gy = (rect.width()-18)/5, (rect.height()-15)/rows
    x = lambda s: left+s*gx
    y = lambda r: top+r*gy
    grid = QColor(mix(p.line, p.text2, .35))
    for r in range(rows+1):
        painter.setPen(QPen(grid, 2.6 if r == 0 and base == 1 else 1))
        painter.drawLine(QPointF(x(0), y(r)), QPointF(x(5), y(r)))
    painter.setPen(QPen(grid, 1))
    for s in range(6):
        painter.drawLine(QPointF(x(s), y(0)), QPointF(x(s), y(rows)))
    if base > 1:
        painter.setFont(font(7))
        painter.setPen(QColor(p.text2))
        painter.drawText(QRectF(rect.left(), y(0), 10, gy), Qt.AlignCenter, str(base))
    r = min(gx, gy)*.36
    for s, f in enumerate(shape):
        painter.setPen(QPen(QColor(p.text2), 1.2))
        if f < 0:
            c = QPointF(x(s), top-6)
            painter.drawLine(QPointF(c.x()-2.6, c.y()-2.6), QPointF(c.x()+2.6, c.y()+2.6))
            painter.drawLine(QPointF(c.x()-2.6, c.y()+2.6), QPointF(c.x()+2.6, c.y()-2.6))
        elif f == 0:
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPointF(x(s), top-6), 2.8, 2.8)
        else:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(dots))
            painter.drawEllipse(QPointF(x(s), y(f-base+.5)), r, r)


def wide(shape):
    """Not one hand's position on the neck: the program's own songs use the whole neck."""
    span = hand_span(shape)
    return bool(span) and span[1]-span[0] > WIDE


class StepStrip(QWidget):
    """指法谱: the steps around the playhead (see the module docstring)."""
    seek = Signal(float)
    TILE = 78.

    def __init__(self, palette, parent=None):
        super().__init__(parent)
        self.p = palette
        self.position = 0.
        self.steps = None           # 曲谱模式: song_steps
        self.frets = False
        self.moves = [(0., 0)]      # 通用模式: fret_positions
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)
        self._tiles = []

    def set_palette(self, palette):
        self.p = palette
        self.update()

    def set_data(self, steps, moves):
        self.steps, self.moves = steps, moves
        self.frets = bool(steps) and any(wide(s[1]) for s in steps)      # numbers instead of chord charts
        self.update()

    def set_position(self, position):
        if position != self.position:
            self.position = position
            self.update()

    def _items(self):
        """[(start, shape or None, caption, fret)] of every step played."""
        if self.steps:
            return [(start, shape, name.replace('#', '♯') if is_chord(name) else self._span(shape), None)
                    for start, shape, name, _ in self.steps]
        return [(start, None, clock(start), fret) for start, fret in self.moves]

    def _span(self, shape):
        span = hand_span(shape)
        if self.frets:
            return ''
        return tr('view.span', low=span[0], high=span[1]) if span else tr('view.open')

    def paintEvent(self, _):
        p, painter = self.p, QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        items, song, h = self._items(), bool(self.steps), self.height()
        now = step_at(items, self.position) if items else 0
        left = Qt.AlignLeft | Qt.AlignVCenter
        painter.setPen(QColor(p.text2))
        painter.setFont(font(9, QFont.DemiBold))
        painter.drawText(QRectF(20, 9, GUTTER, 18), left, tr('view.steps' if song else 'view.track'))
        if song:
            painter.setFont(font(9))
            painter.drawText(QRectF(20, 27, GUTTER, 18), left,
                             tr('view.step_count', count=max(s[3] for s in self.steps)+1))
        returns = song and any(b[3] < a[3] for a, b in zip(self.steps, self.steps[1:]))
        first = max(0, now-2)
        block = QRectF(GUTTER+(now-first)*self.TILE+4, 6, self.TILE-8, h-12)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.raised))
        painter.drawRoundedRect(block, 9, 9)
        top, bottom = 42., h-(36. if h >= 130 else 14.)      # the six lines; a short strip has no captions
        row = (bottom-top)/(STRINGS-1)
        if self.frets:
            painter.setPen(QPen(QColor(p.line), 1))
            for s in range(STRINGS):
                painter.drawLine(QPointF(GUTTER, top+s*row), QPointF(self.width(), top+s*row))
        self._tiles = []
        for i in range(first, len(items)):
            box = QRectF(GUTTER+(i-first)*self.TILE, 0, self.TILE, h)
            if box.left() > self.width():
                break
            start, shape, caption, fret = items[i]
            self._tiles.append((box, start))
            current, past = i == now, i < now
            ink = p.faint if past else p.text
            number = str(self.steps[i][3]+1) if song else ''
            if returns and i > now+1:
                number = f'{presses(self.steps, i)} {number}'       # how the player gets there
            tag = tr('view.now') if current else tr('view.next') if i == now+1 else ''
            painter.setFont(font(9, QFont.DemiBold if tag else QFont.Normal))
            painter.setPen(QColor(p.accent if current else p.faint if past else p.text2))
            painter.drawText(QRectF(box.left(), 10, box.width(), 18), Qt.AlignCenter, f'{number} {tag}'.strip())
            if self.frets:
                self._frets(painter, box, shape, top, row, current, ink)
            elif song:
                chart = QRectF(box.left()+10, 28, box.width()-20, h-28-(30 if h >= 130 else 14))
                draw_chord(painter, chart, shape, p.accent if current else ink if past else p.text2, p)
            else:
                painter.setFont(font(17, QFont.DemiBold))
                painter.setPen(QColor(p.accent if current else ink))
                painter.drawText(QRectF(box.left(), 26, box.width(), h-26-28), Qt.AlignCenter, str(fret))
            if caption and h >= 130:
                chord = song and is_chord(self.steps[i][2])
                painter.setFont(font(9, QFont.DemiBold if chord else QFont.Normal))
                painter.setPen(QColor(p.faint if past else p.text if chord else p.text2))
                painter.drawText(QRectF(box.left()-6, h-31, box.width()+12, 18), Qt.AlignCenter, caption)

    def _frets(self, painter, box, shape, top, row, current, ink):
        """One step on the six lines: the fret on each string, the high string on top."""
        p = self.p
        painter.setFont(font(min(10., max(7.5, row*.62)), QFont.DemiBold))
        middle = box.center().x()
        for s, f in enumerate(shape):
            if f < 0:
                continue
            y, text = top+(STRINGS-1-s)*row, str(f)
            half = painter.fontMetrics().horizontalAdvance(text)/2+4
            painter.fillRect(QRectF(middle-half, y-row*.45, 2*half, row*.9), QColor(p.raised if current else p.chrome))
            painter.setPen(QColor(p.accent if current else ink))
            painter.drawText(QRectF(middle-20, y-9, 40, 18), Qt.AlignCenter, text)

    def mousePressEvent(self, event):
        for box, start in self._tiles:
            if box.contains(event.position()):
                self.seek.emit(start)


class FretboardView(KeyboardView):
    def __init__(self, palette, parent=None):
        super().__init__(palette, parent)
        self.tuning = SNOW_DAY.tuning
        self.moves = [(0., 0)]
        self.steps = None

    def set_moves(self, moves, steps=None):
        self.moves, self.steps = moves, steps
        self.update()

    def _at(self, t):
        """What the hand holds at t: (shape per string, next shape or None, key pressed for the
        latest move, the frets held)."""
        if self.steps:
            k = step_at(self.steps, t)
            shape = self.steps[k][1]
            after = self.steps[k+1][1] if k+1 < len(self.steps) else None
            key = presses(self.steps, k)[:1].lower() if k > 0 and t-self.steps[k][0] <= FADE else None
            return shape, after, key, {f for f in shape if f > 0}
        fret, age, before, after = position_at(self.moves, t)
        key = None
        if before is not None and age <= FADE:
            key = SNOW_DAY.next_key if fret > before else SNOW_DAY.previous_key
        return None, (after,)*STRINGS if after is not None else None, key, {fret}

    def paintEvent(self, _):
        p, t, painter = self.p, self.position, QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        numbers, pills = 24., 40. if h >= 220 else 34.
        opened = 44.                                   # the open strings, left of the nut
        nut, right, top = GUTTER+opened, w-20., 2.
        board_h = min(STRINGS*66., h-top-numbers-pills)
        row = board_h/STRINGS
        # Frets get narrower up the neck, as on a guitar.
        widths = [1.32-.62*i/(FRETS-2) for i in range(FRETS-1)]
        unit = (right-nut)/sum(widths)
        wires = [nut]
        for width in widths:
            wires.append(wires[-1]+width*unit)
        x = lambda f: (wires[f-1]+wires[f])/2 if f else GUTTER+opened/2
        y = lambda s: top+(STRINGS-1-s+.5)*row
        shape, after, lit_key, held = self._at(t)
        sounding = {n.lane: n for n in self.score.between(t, t+1e-6) if n.start <= t < n.end}
        self._neck(painter, QRectF(nut, top, right-nut, board_h), wires, x, row)
        if shape is None:                              # 通用模式: every string at this fret
            fret = next(iter(held))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(mix(p.board, p.text, .14)))
            half = (wires[fret]-wires[fret-1])/2-2 if fret else opened/2-3
            painter.drawRoundedRect(QRectF(x(fret)-half, top, 2*half, board_h), 6, 6)

        key_h = min(row*.76, 32.)
        for s, key in enumerate(SNOW_DAY.string_keys):
            colour = p.notes[s]
            on = s in sounding
            painter.setPen(QPen(QColor(colour if on else mix(colour, p.board, .4)), 2.6 if on else 1.+(STRINGS-1-s)*.22))
            painter.drawLine(QPointF(GUTTER, y(s)), QPointF(right, y(s)))
            box = QRectF(20, y(s)-key_h/2, 40, key_h)
            if on:
                draw_key(painter, box, key.upper(), p, mix(colour, '#000000', .35), colour, readable_on(colour))
            else:
                draw_key(painter, box, key.upper(), p, colour)

        radius = min(15., row*.34, min(widths)*unit*.48)
        numerals = font(max(7.5, radius*.68), QFont.DemiBold)
        painter.setFont(numerals)
        for s, f in enumerate(after or ()):            # what changes at the next step
            if f >= 0 and (shape is None or shape[s] != f):
                self._finger(painter, x(f), y(s), radius, f, p.text2, dashed=True)
        for s, f in enumerate(shape or ()):
            if f >= 0:
                self._finger(painter, x(f), y(s), radius, f, p.text)
        for lane, n in sounding.items():
            colour = p.notes[lane]
            box = QRectF(x(n.fret)-radius, y(lane)-radius, 2*radius, 2*radius)
            draw_ring(painter, box, radius, p, p.board, width=2.4, gap=2.)
            painter.setBrush(QColor(colour))
            painter.drawEllipse(box)
            painter.setPen(QColor(readable_on(colour)))
            painter.drawText(box, Qt.AlignCenter, str(n.fret))
        for n in self.score.between(t-CROSS, t+1e-6):
            if n.cut is not None and n.end <= t < n.end+CROSS:
                # On the corner of a finger there, so that its fret stays readable.
                now = sounding[n.lane].fret if n.lane in sounding else None
                beside = radius if n.fret in (now, *(frets[n.lane] for frets in (shape, after) if frets)) else 0
                self._cut(painter, x(n.fret)+beside, y(n.lane)-beside, 5., 1-(t-n.end)/CROSS)

        for f in range(FRETS):
            painter.setFont(font(9, QFont.DemiBold if f in held else QFont.Normal))
            painter.setPen(QColor(p.text if f in held else p.text2))
            painter.drawText(QRectF(x(f)-20, top+board_h+3, 40, 18), Qt.AlignCenter, str(f))
        self._keys(painter, top+board_h+numbers+4, pills-10, lit_key, t)

    def _finger(self, painter, x, y, radius, fret, ink, dashed=False):
        pen = QPen(QColor(ink), 1.6 if dashed else 2.)
        if dashed:
            pen.setDashPattern([2.4, 1.8])
        painter.setPen(pen)
        painter.setBrush(QColor(self.p.board))
        painter.drawEllipse(QPointF(x, y), radius, radius)
        painter.drawText(QRectF(x-radius, y-radius, 2*radius, 2*radius), Qt.AlignCenter, str(fret))

    def _cut(self, painter, x, y, r, strength):
        mark = QColor(CUT[self.p.dark])
        mark.setAlphaF(strength)
        pen = QPen(mark, 2.6)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(x-r, y-r), QPointF(x+r, y+r))
        painter.drawLine(QPointF(x-r, y+r), QPointF(x+r, y-r))

    def _neck(self, painter, box, wires, x, row):
        p = self.p
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.board))
        painter.drawRoundedRect(box, 6, 6)
        painter.setBrush(QColor(p.line))
        middle = box.center().y()
        for f in (3, 5, 7, 9, 15, 17, 19, 21):
            painter.drawEllipse(QPointF(x(f), middle), 4, 4)
        for dy in (-row, row):
            painter.drawEllipse(QPointF(x(12), middle+dy), 4, 4)
        painter.setPen(QPen(QColor(p.line), 1))
        for wire in wires[1:-1]:
            painter.drawLine(QPointF(wire, box.top()), QPointF(wire, box.bottom()))
        painter.fillRect(QRectF(wires[0]-2, box.top(), 4, box.height()), QColor(p.text2))

    def _keys(self, painter, top, height, lit_key, t):
        """The other keys the player presses, and what each does."""
        slaps = [c.start for c in self.score.crosses if c.played]
        step = ('view.previous_step', 'view.next_step') if self.steps else ('view.down', 'view.up')
        items = [(SNOW_DAY.previous_key, step[0], lit_key == SNOW_DAY.previous_key),
                 (SNOW_DAY.next_key, step[1], lit_key == SNOW_DAY.next_key), (SNOW_DAY.mute_key, 'view.mute', False)]
        if slaps:            # ',' plays the X's of a guitar tab
            items.append((SNOW_DAY.slap_key, 'view.slap', bisect_right(slaps, t+1e-6) > bisect_right(slaps, t-FADE)))
        p, left = self.p, float(GUTTER)
        size = min(24., height)
        for key, text, lit in items:
            draw_key(painter, QRectF(left, top, 24, size), key.upper(), p, *((p.edge, p.accent, p.on_accent) if lit else ()), size=9)
            painter.setFont(font(9))
            painter.setPen(QColor(p.text2))
            width = painter.fontMetrics().horizontalAdvance(tr(text))
            painter.drawText(QRectF(left+31, top, width+4, size), Qt.AlignVCenter, tr(text))
            left += 31+width+18


class TabView(DetailView):
    GUTTER = 84      # string keys and open-string notes
    TRACK = 34       # the steps, above the strings

    def __init__(self, palette, parent=None):
        super().__init__(palette, parent)
        self.mode = TAB
        self.zooms = {TAB: 1.}
        self.moves = [(0., 0)]
        self.steps = None
        self.tuning = SNOW_DAY.tuning

    def set_tab(self, score, moves, tuning, steps=None):
        self.notes_score = self.keys_score = score
        self.moves, self.tuning, self.steps = moves, tuning, steps
        lanes = {}
        for n in score.notes:
            lanes.setdefault(n.lane, []).append(n.start)
        self._lane_starts = lanes
        self.update()
        self._emit_window()

    def _base_span(self):
        return self._plot().width()/120

    def _y(self, plot, s):
        top = plot.top()+self.TRACK
        step = (plot.bottom()-top)/STRINGS
        return top+(STRINGS-1-s+.5)*step, step

    def _draw_ground(self, painter, plot):
        p = self.p
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.band))
        for s in range(1, STRINGS, 2):
            y, step = self._y(plot, s)
            painter.drawRect(QRectF(plot.left(), y-step/2, plot.width(), step))

    def _draw_score(self, painter, plot, left, span):
        p, now, right = self.p, self.position, left+span
        X = lambda v: self._x(v, left, span, plot)
        self._draw_positions(painter, plot, left, right, X)
        for s in range(STRINGS):
            y, _ = self._y(plot, s)
            painter.setPen(QPen(QColor(p.line), 1))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        notes = self.keys_score.between(left-SNOW_DAY.sound_length, right)
        chip_h = min(self._y(plot, 0)[1]*.62, 26.)
        for n in notes:
            y, _ = self._y(plot, n.lane)
            colour = p.notes[n.lane]
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(p.gone(colour) if n.end <= now else mix(colour, p.stage, .35)))
            painter.drawRoundedRect(QRectF(X(n.start), y-3, max(2., X(n.end)-X(n.start)), 6), 3, 3)
            if n.cut is not None:
                # Above the string: the next note on it already sounds on the line.
                mark = QColor(CUT[p.dark])
                mark.setAlphaF(.6 if n.end <= now else 1.)
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(mark, 1.4, Qt.DashLine))
                painter.drawRoundedRect(QRectF(X(n.end), y-chip_h/2-10, max(3., X(n.cut)-X(n.end)), 7), 3, 3)
        painter.setFont(font(9, QFont.DemiBold))
        metrics = painter.fontMetrics()
        for n in notes:
            y, _ = self._y(plot, n.lane)
            colour = p.notes[n.lane]
            past = n.end <= now
            fill = p.gone(colour) if past else colour
            text = str(n.fret)
            needed = metrics.horizontalAdvance(text)+10
            starts = self._lane_starts.get(n.lane, ())
            i = bisect_right(starts, n.start+1e-6)
            room = X(starts[i])-X(n.start)-2 if i < len(starts) else math.inf
            chip = QRectF(X(n.start), y-chip_h/2, max(4., min(max(22., needed), room)), chip_h)
            radius = min(5., chip_h/2, chip.width()/2)
            if n.start <= now < n.end:
                draw_ring(painter, chip, radius, p, p.stage)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(chip, radius, radius)
            if chip.width() >= needed-2:
                painter.setPen(QColor(p.text2 if past else readable_on(fill)))
                painter.drawText(chip, Qt.AlignCenter, text)
        for c in self.keys_score.crosses:
            if left <= c.start < right:
                draw_cross(painter, X(c.start)+5, self._y(plot, c.string)[0], 5,
                           p.faint if c.start < now-1e-6 else p.text, c.played)

    def _draw_positions(self, painter, plot, left, right, X):
        """One block per step: 曲谱模式 names its chord, 通用模式 its fret; the current one is
        raised."""
        p = self.p
        track = QRectF(plot.left(), plot.top(), plot.width(), self.TRACK)
        if self.steps:
            blocks = [(start, name.replace('#', '♯') if is_chord(name) else str(step+1)) for start, _, name, step in self.steps]
        else:
            blocks = [(start, str(fret)) for start, fret in self.moves]
        now = step_at(blocks, self.position)
        for i, (start, text) in enumerate(blocks):
            end = blocks[i+1][0] if i+1 < len(blocks) else self.keys_score.duration
            if end < left or start > right:
                continue
            block = QRectF(X(start)+1, track.top()+5, max(2., X(end)-X(start)-2), track.height()-10)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(p.text if i == now else p.outside))
            painter.drawRoundedRect(block, 4, 4)
            shown = block.intersected(track)
            painter.setFont(font(8.5, QFont.DemiBold))
            if shown.width() >= painter.fontMetrics().horizontalAdvance(text)+6:
                painter.setPen(QColor(p.chrome if i == now else p.text2))
                painter.drawText(shown, Qt.AlignCenter, text)

    def _draw_labels(self, painter, plot):
        p = self.p
        painter.setFont(font(9))
        painter.setPen(QColor(p.text2))
        painter.drawText(QRectF(4, plot.top(), self.GUTTER-14, self.TRACK), Qt.AlignRight | Qt.AlignVCenter,
                         tr('view.track_song' if self.steps else 'view.track'))
        for s, key in enumerate(SNOW_DAY.string_keys):
            y, step = self._y(plot, s)
            size = min(26., step*.8)
            draw_key(painter, QRectF(16, y-size/2, 28, size), key.upper(), p, p.notes[s], size=9.5)
            painter.setFont(font(8.5))
            painter.setPen(QColor(p.text2))
            painter.drawText(QRectF(50, y-10, self.GUTTER-52, 20), Qt.AlignVCenter, note_name(self.tuning[s]))
