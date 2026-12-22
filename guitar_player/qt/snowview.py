"""Snowday's views. The game holds the strings at the imported song's current step; Z / X
move a step, and a string sounds one note at a time. In 通用模式 the song's step k holds
every string at fret k, so a step is a fret position; in 曲谱模式 (visual.song_steps) each
step is a hand shape of the piece's own song.

指法谱 (StepStrip): the steps around the playhead in playing order, one tile each: a chord
chart in 曲谱模式 (the frets as numbers in songs that use the whole neck) with its number
in the game's song (and the keys to it, where the player goes back to earlier steps),
the fret in 通用模式; the current one marked, a click moves the playhead there.
指板 (FretboardView): the neck at the playhead: where the hand is (the whole shape in
曲谱模式), what changes at the next step, the notes still sounding, and a brief cross
where a note was cut short.
六线谱 (TabView): a tab-style timeline: the fret of each pluck, how long it really
sounds, the cut-short remainder dashed, the score's X's, and the steps on top.
"""
from __future__ import annotations

from bisect import bisect_right
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..i18n import tr
from ..model import SNOW_DAY
from . import keyboardview
from .keyboardview import FADE, KeyboardView
from .scoreview import DetailView, clock, draw_cross, font, note_name
from .theme import CUT, mix, readable_on

BOARD, TAB = 'board', 'tab'
FRETS = SNOW_DAY.frets
STRINGS = len(SNOW_DAY.string_keys)
CROSS = .45      # seconds the cut-short cross stays on the fretboard
WIDE = 5         # frets from the lowest to the highest that still make one hand's position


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
    grid = QColor(mix(p.border, p.text2, .25))
    for r in range(rows+1):
        painter.setPen(QPen(grid, 2.6 if r == 0 and base == 1 else 1))
        painter.drawLine(QPointF(x(0), y(r)), QPointF(x(5), y(r)))
    painter.setPen(QPen(QColor(mix(p.border, p.text2, .4)), 1))
    for s in range(6):
        painter.drawLine(QPointF(x(s), y(0)), QPointF(x(s), y(rows)))
    if base > 1:
        painter.setFont(font(7))
        painter.setPen(QColor(p.text2))
        painter.drawText(QRectF(rect.left(), y(0), 10, gy), Qt.AlignCenter, str(base))
    r = min(gx, gy)*.36
    for s, f in enumerate(shape):
        if f < 0:
            painter.setPen(QPen(QColor(p.text2), 1.2))
            c = QPointF(x(s), top-6)
            painter.drawLine(QPointF(c.x()-2.6, c.y()-2.6), QPointF(c.x()+2.6, c.y()+2.6))
            painter.drawLine(QPointF(c.x()-2.6, c.y()+2.6), QPointF(c.x()+2.6, c.y()-2.6))
        elif f == 0:
            painter.setPen(QPen(QColor(p.text2), 1.2))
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


def draw_frets(painter, rect, shape, ink, p):
    """A step as a column of tab: the fret on each string, the high string on top."""
    row = rect.height()/STRINGS
    size = min(10.5, max(7., row*.62))
    middle = rect.center().x()
    for s, f in enumerate(shape):
        y = rect.top()+(STRINGS-1-s+.5)*row
        text = '' if f < 0 else str(f)
        painter.setFont(font(size, QFont.DemiBold))
        gap = painter.fontMetrics().horizontalAdvance(text)/2+4 if text else 0
        painter.setPen(QPen(QColor(mix(p.border, p.text2, .25)), 1))
        painter.drawLine(QPointF(rect.left()+6, y), QPointF(middle-gap, y))
        painter.drawLine(QPointF(middle+gap, y), QPointF(rect.right()-6, y))
        if text:
            painter.setPen(QColor(ink))
            painter.drawText(QRectF(middle-20, y-row/2, 40, row), Qt.AlignCenter, text)


class StepStrip(QWidget):
    """指法谱: the steps around the playhead (see the module docstring)."""
    seek = Signal(float)
    PAD, GAP = 12., 10.

    def __init__(self, palette, parent=None):
        super().__init__(parent)
        self.p = palette
        self.position = 0.
        self.steps = None           # 曲谱模式: song_steps
        self.frets = False
        self.moves = [(0., 0)]      # 通用模式: fret_positions
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)     # fills its card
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
        self.position = position
        self.update()

    def _items(self):
        """[(start, shape or None, caption, fret)] of every step played."""
        if self.steps:
            items = []
            for start, shape, name, _ in self.steps:
                span = hand_span(shape)
                caption = name if is_chord(name) else '' if self.frets else (
                    tr('view.span', low=span[0], high=span[1]) if span else tr('view.open'))
                items.append((start, shape, caption, None))
            return items
        return [(start, None, clock(start), fret) for start, fret in self.moves]

    def paintEvent(self, _):
        p = self.p
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        items = self._items()
        song = bool(self.steps)
        h = self.height()
        tile_h = h-2*self.PAD
        tile_w = min(92., max(64., tile_h*.66)) if song else 72.
        count = max(1, int((self.width()-2*self.PAD+self.GAP)//(tile_w+self.GAP)))
        now = step_at(items, self.position) if items else 0
        returns = song and any(b[3] < a[3] for a, b in zip(self.steps, self.steps[1:]))
        first = max(0, min(now-2, len(items)-count))
        self._tiles = []
        for slot in range(count):
            i = first+slot
            if i >= len(items):
                break
            start, shape, caption, fret = items[i]
            box = QRectF(self.PAD+slot*(tile_w+self.GAP), self.PAD, tile_w, tile_h)
            self._tiles.append((box, start))
            painter.setOpacity(.42 if i < now else 1.)
            if i == now:
                painter.setPen(QPen(QColor(p.accent), 2))
                painter.setBrush(QColor(mix(p.surface, p.accent, .10)))
                painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), 10, 10)
            inner = box.adjusted(8, 6, -8, -6)
            painter.setFont(font(8))
            painter.setPen(QColor(p.text2))
            number = str(self.steps[i][3]+1) if song else ''
            if returns and i > now:
                number = f'{presses(self.steps, i)} {number}'       # how the player gets there
            painter.drawText(QRectF(inner.left(), inner.top(), inner.width(), 14), Qt.AlignLeft | Qt.AlignVCenter, number)
            tag = tr('view.now') if i == now else tr('view.next') if i == now+1 else ''
            if tag:
                painter.setFont(font(8, QFont.DemiBold))
                painter.setPen(QColor(p.accent if i == now else p.text))
                painter.drawText(QRectF(inner.left(), inner.top(), inner.width(), 14), Qt.AlignRight | Qt.AlignVCenter, tag)
            name_h = 0 if self.frets and tile_h < 110 else 18        # small windows need the room for the numbers
            if song:
                chart = QRectF(inner.left(), inner.top()+16, inner.width(), inner.height()-16-name_h)
                (draw_frets if self.frets else draw_chord)(painter, chart, shape, p.accent if i == now else
                                                           p.text if self.frets else p.text2, p)
                if not name_h:
                    continue
                painter.setFont(font(9, QFont.DemiBold) if is_chord(self.steps[i][2]) else font(8.5))
                painter.setPen(QColor(p.text if is_chord(self.steps[i][2]) else p.text2))
            else:
                painter.setFont(font(19, QFont.DemiBold))
                painter.setPen(QColor(p.accent if i == now else p.text))
                painter.drawText(QRectF(inner.left(), inner.top()+14, inner.width(), inner.height()-14-name_h),
                                 Qt.AlignCenter, tr('view.fret', fret=fret))
                painter.setFont(font(8))
                painter.setPen(QColor(p.text2))
            painter.drawText(QRectF(inner.left()-6, inner.bottom()-name_h, inner.width()+12, name_h), Qt.AlignCenter, caption)
        painter.setOpacity(1.)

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

    def paintEvent(self, _):
        p, t = self.p, self.position
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        key_w = 40.
        gutter = 8+key_w+10
        right = w-8
        col = (right-gutter)/FRETS
        badge, numbers, pills = (32., 22., 32.) if h >= 200 else (27., 19., 28.)      # a small window
        top = badge
        board_h = max(84., min(STRINGS*56., h-badge-numbers-pills-8))
        row = board_h/STRINGS
        x = lambda k: gutter+(k+.5)*col
        y = lambda s: top+(STRINGS-1-s+.5)*row
        nut = gutter+col
        sounding = [n for n in self.score.between(t, t+1e-6) if n.start <= t < n.end]
        cuts = [n for n in self.score.between(t-CROSS, t+1e-6) if n.cut is not None and n.end <= t < n.end+CROSS]
        if self.steps:
            k = step_at(self.steps, t)
            shape = self.steps[k][1]
            after = self.steps[k+1][1] if k+1 < len(self.steps) else None
            age = t-self.steps[k][0]
            lit_key = presses(self.steps, k)[:1].lower() if k > 0 and age <= FADE else None
            span = hand_span(shape)
            text = tr('view.step', step=self.steps[k][3]+1, count=max(s[3] for s in self.steps)+1)
            if is_chord(self.steps[k][2]):
                text += ' · '+self.steps[k][2]
            held = set(f for f in shape if f > 0)
        else:
            fret, age, before, after_fret = position_at(self.moves, t)
            lit_key = None
            if before is not None and age <= FADE:
                lit_key = SNOW_DAY.next_key if fret > before else SNOW_DAY.previous_key
            span = (fret, fret)
            after = (after_fret,)*STRINGS if after_fret is not None else None
            shape = None
            text = tr('view.fret', fret=fret)
            held = {fret}
        self._neck(painter, nut, right, top, board_h, row, col, gutter, x)

        # Where the hand is: a band over the frets it holds.
        if span and not (shape and wide(shape)):
            band = QRectF(x(span[0])-col*.48, top-6, (span[1]-span[0]+.96)*col, board_h+12)
            fill = QColor(p.accent)
            fill.setAlphaF(.10+.10*max(0., 1-age/FADE))
            painter.setPen(Qt.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(band, 7, 7)

        ringing = {n.lane for n in sounding}
        for s in range(STRINGS):
            colour = QColor(p.notes[s % len(p.notes)]) if s in ringing else QColor(mix(p.text2, p.sunken, .3))
            painter.setPen(QPen(colour, 1.1+(STRINGS-1-s)*.32+(1 if s in ringing else 0)))
            painter.drawLine(QPointF(gutter+col*.15, y(s)), QPointF(right, y(s)))
        radius = min(col, row)*.38
        label_font = font(max(7.5, radius*.7), QFont.DemiBold)

        # What changes at the next step.
        if after is not None:
            painter.setPen(QPen(QColor(p.accent), 1.5, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            for s, f in enumerate(after):
                if f > 0 and (shape is None or shape[s] != f):
                    painter.drawEllipse(QPointF(x(f), y(s)), radius+1, radius+1)

        # 曲谱模式: the whole shape; an open string's ring, an unused string's cross.
        painter.setFont(label_font)
        for s, f in enumerate(shape or ()):
            centre = QPointF(x(max(f, 0)), y(s))
            if f > 0:
                painter.setBrush(QColor(mix(p.surface, p.accent, .14)))
                painter.setPen(QPen(QColor(p.accent), 1.8))
                painter.drawEllipse(centre, radius, radius)
                painter.setPen(QColor(p.accent))
                painter.drawText(QRectF(centre.x()-radius, centre.y()-radius, 2*radius, 2*radius), Qt.AlignCenter, str(f))
            elif f == 0:
                painter.setBrush(QColor(p.surface))
                painter.setPen(QPen(QColor(p.accent), 1.8))
                painter.drawEllipse(centre, radius*.6, radius*.6)
            else:
                painter.setPen(QPen(QColor(p.text2), 1.6))
                r = radius*.42
                painter.drawLine(QPointF(centre.x()-r, centre.y()-r), QPointF(centre.x()+r, centre.y()+r))
                painter.drawLine(QPointF(centre.x()-r, centre.y()+r), QPointF(centre.x()+r, centre.y()-r))

        # The notes sounding now, on top.
        for n in sounding:
            colour = p.notes[n.lane % len(p.notes)]
            centre = QPointF(x(n.fret), y(n.lane))
            fresh = max(0., 1-(t-n.start)/FADE)
            if fresh:
                halo = QColor(colour)
                painter.setPen(Qt.NoPen)
                for spread, alpha in ((7, .12), (4, .22)):
                    halo.setAlphaF(alpha*fresh)
                    painter.setBrush(halo)
                    painter.drawEllipse(centre, radius+spread, radius+spread)
            painter.setBrush(QColor(colour))
            painter.setPen(QPen(QColor(mix(colour, '#000000', .2)), 1))
            painter.drawEllipse(centre, radius, radius)
            painter.setPen(QColor(readable_on(colour, p)))
            painter.drawText(QRectF(centre.x()-radius, centre.y()-radius, 2*radius, 2*radius), Qt.AlignCenter,
                             str(n.fret))
        for n in cuts:
            mark = QColor(CUT[p.dark])
            mark.setAlphaF(max(0., 1-(t-n.end)/CROSS))
            pen = QPen(mark, 2.6)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            c, r = QPointF(x(n.fret), y(n.lane)), radius*.7
            painter.drawLine(QPointF(c.x()-r, c.y()-r), QPointF(c.x()+r, c.y()+r))
            painter.drawLine(QPointF(c.x()-r, c.y()+r), QPointF(c.x()+r, c.y()-r))

        # The step (or fret) above the hand.
        painter.setFont(font(9.5, QFont.DemiBold))
        width = painter.fontMetrics().horizontalAdvance(text)+24
        middle = (x(span[0])+x(span[1]))/2 if span else x(0)
        tag = QRectF(min(max(gutter, middle-width/2), right-width), 2, width, badge-10)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.accent))
        painter.drawRoundedRect(tag, tag.height()/2, tag.height()/2)
        painter.setPen(QColor(p.on_accent))
        painter.drawText(tag, Qt.AlignCenter, text)

        lit = {n.lane: t-n.start for n in sounding if t-n.start <= FADE}
        key_h = min(row*.8, 34.)
        for s, key in enumerate(SNOW_DAY.string_keys):
            self._letter_key(painter, QRectF(8, y(s)-key_h/2, key_w, key_h), key, s, lit.get(s))

        base = top+board_h+6
        for f in range(FRETS):
            painter.setFont(font(8.5, QFont.DemiBold if f in held else QFont.Normal))
            painter.setPen(QColor(p.accent if f in held else p.text2))
            painter.drawText(QRectF(x(f)-col/2, base, col, 16), Qt.AlignCenter, str(f))

        # Z / X move a step; '.' mutes when a performance stops.
        line = QRectF(0, base+numbers, 0, pills-6)
        subs = ((tr('view.previous_step'), tr('view.next_step')) if self.steps else (tr('view.down'), tr('view.up')))
        left = nut
        for key, sub in zip((SNOW_DAY.previous_key, SNOW_DAY.next_key), subs):
            left += self._pill(painter, QPointF(left, line.top()), line.height(), key, sub, key == lit_key)+8
        width = self._pill_width(painter, SNOW_DAY.mute_key, tr('view.mute'))
        self._pill(painter, QPointF(right-width, line.top()), line.height(), SNOW_DAY.mute_key, tr('view.mute'), False)
        slaps = [c.start for c in self.score.crosses if c.played]
        if slaps:            # ',' plays the X's of a guitar tab
            left = right-width-8-self._pill_width(painter, SNOW_DAY.slap_key, tr('view.slap'))
            self._pill(painter, QPointF(left, line.top()), line.height(), SNOW_DAY.slap_key, tr('view.slap'),
                       bisect_right(slaps, t+1e-6) > bisect_right(slaps, t-FADE))

    def _pill_width(self, painter, key, sub):
        painter.setFont(font(9, QFont.DemiBold))
        width = painter.fontMetrics().horizontalAdvance(key.upper())
        painter.setFont(font(9))
        return width+painter.fontMetrics().horizontalAdvance(sub)+30

    def _pill(self, painter, at, height, key, sub, lit):
        """A key and what it does, on one line; returns its width."""
        p = self.p
        width = self._pill_width(painter, key, sub)
        box = QRectF(at.x(), at.y(), width, height)
        painter.setPen(QPen(QColor(p.accent if lit else p.border), 1))
        painter.setBrush(QColor(p.accent if lit else p.surface))
        painter.drawRoundedRect(box, 7, 7)
        painter.setFont(font(9, QFont.DemiBold))
        painter.setPen(QColor(p.on_accent if lit else p.text))
        key_w = painter.fontMetrics().horizontalAdvance(key.upper())
        painter.drawText(QRectF(box.left()+11, box.top(), key_w+2, height), Qt.AlignVCenter, key.upper())
        painter.setFont(font(9))
        painter.setPen(QColor(p.on_accent if lit else p.text2))
        painter.drawText(QRectF(box.left()+19+key_w, box.top(), width, height), Qt.AlignVCenter, sub)
        return width

    def _neck(self, painter, nut, right, top, board_h, row, col, gutter, x):
        p = self.p
        painter.setPen(QPen(QColor(p.border), 1))
        painter.setBrush(QColor(p.sunken))
        painter.drawRoundedRect(QRectF(nut, top, right-nut, board_h), 6, 6)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(mix(p.border, p.text2, .25)))
        dot = min(col, row)*.13
        middle = top+board_h/2
        for k in (3, 5, 7, 9, 15, 17, 19, 21):
            painter.drawEllipse(QPointF(x(k), middle), dot, dot)
        for dy in (-row, row):
            painter.drawEllipse(QPointF(x(12), middle+dy), dot, dot)
        painter.setPen(QPen(QColor(mix(p.border, p.text2, .2)), 1.3))
        for k in range(2, FRETS+1):
            wire = gutter+k*col
            painter.drawLine(QPointF(wire, top+1), QPointF(wire, top+board_h-1))
        pen = QPen(QColor(p.text2), 4)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(nut, top+1), QPointF(nut, top+board_h-1))

    def _letter_key(self, painter, rect, key, lane, age):
        p = self.p
        colour = p.notes[lane % len(p.notes)]
        strength = 0. if age is None else max(0., 1-age/FADE)
        tint = keyboardview.IDLE_TINT+(keyboardview.peak_tint(p)-keyboardview.IDLE_TINT)*strength
        self._face(painter, rect, mix(p.surface, colour, tint), mix(mix(p.border, colour, .5), colour, strength),
                   glow=colour, glow_strength=strength)
        self._labels(painter, rect, key, '', p.text, p.text2)


class TabView(DetailView):
    GUTTER = 76      # string keys and open-string notes
    TRACK = 30       # the steps, above the strings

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
        top = plot.top()+self.TRACK+8
        step = (plot.bottom()-top)/STRINGS
        return top+(STRINGS-1-s+.5)*step, step

    def paintEvent(self, _):
        p = self.p
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        plot = self._plot()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.sunken))
        painter.drawRoundedRect(QRectF(plot.left()-4, plot.top()-4, plot.width()+8, plot.height()+8), 8, 8)
        score = self.keys_score
        if not score.notes:
            painter.setPen(QColor(p.text2))
            painter.setFont(font(10.5))
            painter.drawText(plot, Qt.AlignCenter, tr('view.empty'))
            return
        left, right = self.time_window()
        span = right-left
        X = lambda v: self._x(v, left, span, plot)
        self._draw_time_grid(painter, plot, left, span)
        painter.save()
        painter.setClipRect(plot.adjusted(-2, -2, 2, 2))
        self._draw_positions(painter, plot, left, right, X)
        painter.setPen(QPen(QColor(p.border), 1))
        for s in range(STRINGS):
            y, _ = self._y(plot, s)
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        notes = score.between(left-SNOW_DAY.sound_length, right)
        chip_h = min(self._y(plot, 0)[1]*.62, 24.)
        for n in notes:
            y, _ = self._y(plot, n.lane)
            done = n.start < self.position-1e-6
            colour = p.notes[n.lane % len(p.notes)]
            ink = QColor(mix(colour, p.sunken, .55) if done else colour)
            ink.setAlphaF(.6)
            painter.setPen(Qt.NoPen)
            painter.setBrush(ink)
            painter.drawRoundedRect(QRectF(X(n.start), y-3, max(2., X(n.end)-X(n.start)), 6), 3, 3)
            if n.cut is not None:
                # Above the string: the next note on it already sounds on the line.
                mark = QColor(CUT[p.dark])
                mark.setAlphaF(.7 if done else 1.)
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(mark, 1.4, Qt.DashLine))
                painter.drawRoundedRect(QRectF(X(n.end), y-chip_h/2-10, max(3., X(n.cut)-X(n.end)), 7), 3, 3)
        painter.setFont(font(9, QFont.DemiBold))
        metrics = painter.fontMetrics()
        for n in notes:
            y, _ = self._y(plot, n.lane)
            colour = p.notes[n.lane % len(p.notes)]
            fill = mix(colour, p.sunken, .55) if n.start < self.position-1e-6 else colour
            text = str(n.fret)
            needed = metrics.horizontalAdvance(text)+10
            starts = self._lane_starts.get(n.lane, ())
            i = bisect_right(starts, n.start+1e-6)
            room = X(starts[i])-X(n.start)-2 if i < len(starts) else math.inf
            chip = QRectF(X(n.start), y-chip_h/2, max(4., min(max(22., needed), room)), chip_h)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(chip, min(5., chip_h/2), min(5., chip_h/2))
            if chip.width() >= needed-2:
                painter.setPen(QColor(readable_on(fill, p)))
                painter.drawText(chip, Qt.AlignCenter, text)
        for c in score.crosses:
            if left <= c.start < right:
                draw_cross(painter, X(c.start)+5, self._y(plot, c.string)[0], 5,
                           mix(p.text, p.sunken, .55) if c.start < self.position-1e-6 else p.text, c.played)
        painter.restore()
        self._draw_gutter(painter, plot)
        x = X(self.position)
        painter.setPen(QPen(QColor(p.accent), 2))
        painter.drawLine(QPointF(x, plot.top()-4), QPointF(x, plot.bottom()+4))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.accent))
        painter.drawPolygon(QPolygonF([QPointF(x-5, plot.top()-6), QPointF(x+5, plot.top()-6), QPointF(x, plot.top())]))

    def _draw_positions(self, painter, plot, left, right, X):
        """One block per step: 曲谱模式 names its chord, the current one in the accent
        colour; 通用模式 shows the fret, higher frets darker."""
        p = self.p
        track = QRectF(plot.left(), plot.top(), plot.width(), self.TRACK)
        painter.setFont(font(8.5, QFont.DemiBold))
        if self.steps:
            blocks = [(start, name if is_chord(name) else '') for start, _, name, _ in self.steps]
            now = step_at(self.steps, self.position)
        else:
            blocks = [(start, str(fret)) for start, fret in self.moves]
            now = None
        for i, (start, text) in enumerate(blocks):
            end = blocks[i+1][0] if i+1 < len(blocks) else self.keys_score.duration
            if end < left or start > right:
                continue
            block = QRectF(X(start)+1, track.top()+3, max(2., X(end)-X(start)-2), track.height()-6)
            if now is None:
                fill = mix(p.surface, p.accent, .12+.5*self.moves[i][1]/(FRETS-1))
            else:
                fill = p.accent if i == now else mix(p.surface, p.accent, .14 if i % 2 else .26)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(block, 4, 4)
            shown = block.intersected(track)
            if text and shown.width() >= painter.fontMetrics().horizontalAdvance(text)+6:
                painter.setPen(QColor(p.on_accent if i == now else readable_on(fill, p)))
                painter.drawText(shown, Qt.AlignCenter, text)

    def _draw_gutter(self, painter, plot):
        p = self.p
        painter.setFont(font(9))
        painter.setPen(QColor(p.text2))
        painter.drawText(QRectF(4, plot.top(), self.GUTTER-12, self.TRACK), Qt.AlignRight | Qt.AlignVCenter,
                         tr('view.track_song' if self.steps else 'view.track'))
        for s, key in enumerate(SNOW_DAY.string_keys):
            y, _ = self._y(plot, s)
            box = QRectF(8, y-11, 26, 22)
            painter.setPen(QPen(QColor(p.border), 1))
            painter.setBrush(QColor(p.surface))
            painter.drawRoundedRect(box, 5, 5)
            painter.setFont(font(9, QFont.DemiBold))
            painter.setPen(QColor(p.text))
            painter.drawText(box, Qt.AlignCenter, key.upper())
            painter.setFont(font(8.5))
            painter.setPen(QColor(p.text2))
            painter.drawText(QRectF(38, y-10, self.GUTTER-42, 20), Qt.AlignVCenter, note_name(self.tuning[s]))
