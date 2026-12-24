"""Score views: a full-song minimap that doubles as the seek bar, and a
zoomed detail view around the playhead (notes, or the keys to be pressed).

Colour is the string; a note already played fades, a note that sounds is ringed in the
accent. The minimap renders once into a cached pixmap per size/palette/score; during a
live resize it stretches the old pixmap and re-renders after the drag settles. The detail
view only paints notes inside its time window, and only when something changed.
"""
from __future__ import annotations

from bisect import bisect_right

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..i18n import tr
from ..model import FRET_KEYS, STRING_KEYS
from ..visual import VisualNote, VisualScore
from .theme import readable_on
from .widgets import draw_key, font

NOTES, KEYS = 'notes', 'keys'
MOVED, DROPPED = 0, 1   # lanes of change marks
STEP = 5.               # seconds an arrow key moves the playhead


def change_marks(arrangement):
    """Where the arrangement departs from the score: the original pitch of notes
    moved by octaves, and notes left out. Empty when played as written."""
    speed = arrangement.config.speed
    played = {f.voice.note.id: f.voice.pitch for s in arrangement.strikes for f in s.notes}
    marks = []
    for n in arrangement.selected:
        if n.id in played:
            if played[n.id] != n.pitch:
                marks.append(VisualNote(n.start/speed, n.end/speed, n.pitch, n.velocity, MOVED))
        elif n.id in arrangement.dropped:
            marks.append(VisualNote(n.start/speed, n.end/speed, n.pitch, n.velocity, DROPPED))
    return VisualScore(marks, arrangement.duration)


def clock(seconds):
    seconds = max(0, int(seconds))
    return f'{seconds//60}:{seconds%60:02d}'


def note_name(pitch):
    return ('C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B')[pitch % 12]+str(pitch//12-1)


def draw_cross(painter, x, y, r, colour, played=True):
    """An X of the tab: solid where the game plays it, faint where it does not."""
    ink = QColor(colour)
    ink.setAlphaF(1. if played else .4)
    pen = QPen(ink, 2.)
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    painter.drawLine(QPointF(x-r, y-r), QPointF(x+r, y+r))
    painter.drawLine(QPointF(x-r, y+r), QPointF(x+r, y-r))


def draw_ring(painter, rect, radius, p, inner, width=2.2, gap=1.8):
    """The accent ring of what sounds now, a gap of the background inside it."""
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(p.accent))
    out = gap+width
    painter.drawRoundedRect(rect.adjusted(-out, -out, out, out), radius+out, radius+out)
    painter.setBrush(QColor(inner))
    painter.drawRoundedRect(rect.adjusted(-gap, -gap, gap, gap), radius+gap, radius+gap)


class Minimap(QWidget):
    """Whole piece at a glance; click, drag or the arrow keys move the playhead. What is
    already played keeps its colours, the rest is grey.
    Ctrl+wheel or dragging the window box's edges changes the detail range."""
    seek = Signal(float)
    zoom = Signal(float)          # factor: >1 shows less time
    edge = Signal(str, float)     # 'left' / 'right', time the edge was dragged to
    EDGE = 6                      # px around a box edge that grab it

    def __init__(self, palette, parent=None):
        super().__init__(parent)
        self.p = palette
        self.score = VisualScore()
        self.position = 0.
        self.window = (0., 0.)
        self._cache = self._grey = None
        self._render_timer = QTimer(self, singleShot=True, interval=120, timeout=self._render)
        self.setFixedHeight(38)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAccessibleName(tr('main.progress'))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self._dragging_edge = None

    def set_palette(self, palette):
        self.p = palette
        self._render()

    def set_score(self, score):
        self.score = score
        self._render()

    def set_position(self, position, window):
        if (position, window) == (self.position, self.window):
            return
        self.position, self.window = position, window
        hint = tr('view.minimap_hint') if window[1] > window[0] else ''
        if self.toolTip() != hint:
            self.setToolTip(hint)
        self.update()

    def _render(self):
        if self.width() < 2 or self.height() < 2:
            return
        self._cache = self._draw_notes([QColor(c) for c in self.p.notes])
        self._grey = self._draw_notes([QColor(self.p.faint)])
        self.update()

    def _draw_notes(self, colours):
        ratio = self.devicePixelRatioF()
        pixmap = QPixmap(int(self.width()*ratio), int(self.height()*ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.transparent)
        score = self.score
        if score.notes and score.duration > 0:
            painter = QPainter(pixmap)
            low, high = score.low-1, score.high+1
            w, h = self.width(), self.height()-8
            row = h/(high-low+1)
            painter.setPen(Qt.NoPen)
            scale = w/score.duration
            for n in score.notes:
                painter.setBrush(colours[n.lane % len(colours)])
                painter.drawRect(QRectF(n.start*scale, 4+(high-n.pitch)*row, max(1., (n.end-n.start)*scale), max(1., row)))
            painter.end()
        return pixmap

    def resizeEvent(self, event):
        self._render_timer.start()
        super().resizeEvent(event)

    def paintEvent(self, _):
        p, painter = self.p, QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        frame = QRectF(0, 0, self.width(), self.height())
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.stage))
        painter.drawRoundedRect(frame, 6, 6)
        if self.score.notes and self.score.duration > 0:
            scale = self.width()/self.score.duration
            played = self.position*scale
            if self._cache is not None:
                painter.save()
                painter.setClipRect(QRectF(played, 0, self.width()-played, self.height()))
                painter.drawPixmap(self.rect(), self._grey)
                painter.setClipRect(QRectF(0, 0, played, self.height()))
                painter.drawPixmap(self.rect(), self._cache)
                painter.restore()
            left, right = self.window
            if right > left:
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(p.text2), 1.3))
                painter.drawRoundedRect(QRectF(left*scale+.7, .7, max(6., (right-left)*scale-1.4), self.height()-1.4), 5, 5)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(p.accent))
            painter.drawRect(QRectF(min(played, self.width()-1.)-1, 0, 2, self.height()))
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(p.text), 1.6))
            painter.drawRoundedRect(frame.adjusted(.8, .8, -.8, -.8), 6, 6)

    def _time(self, x):
        return min(self.score.duration, max(0., x/self.width()*self.score.duration))

    def _seek_to(self, x):
        if self.score.duration > 0:
            self.seek.emit(self._time(x))

    def _edge_at(self, x):
        left, right = self.window
        if right <= left or self.score.duration <= 0:
            return None
        scale = self.width()/self.score.duration
        # Prefer the right edge: the left one is often pinned at 0:00.
        for side, at in (('right', right*scale), ('left', left*scale)):
            if abs(x-at) <= self.EDGE:
                return side
        return None

    def mousePressEvent(self, event):
        self._dragging_edge = self._edge_at(event.position().x())
        if not self._dragging_edge:
            self._seek_to(event.position().x())

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if event.buttons() & Qt.LeftButton:
            if self._dragging_edge:
                self.edge.emit(self._dragging_edge, self._time(x))
            else:
                self._seek_to(x)
            return
        self.setCursor(Qt.SizeHorCursor if self._edge_at(x) else Qt.PointingHandCursor)

    def mouseReleaseEvent(self, event):
        self._dragging_edge = None

    def keyPressEvent(self, event):
        move = {Qt.Key_Left: -STEP, Qt.Key_Right: STEP}.get(event.key())
        if move and self.score.duration > 0:
            self.seek.emit(min(self.score.duration, max(0., self.position+move)))
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier and self.window[1] > self.window[0]:
            self.zoom.emit(1.2 if event.angleDelta().y() > 0 else 1/1.2)
            event.accept()
        else:
            event.ignore()


class DetailView(QWidget):
    """A few seconds around the playhead: piano-roll notes or per-string keys."""
    seek = Signal(float)
    window_changed = Signal(float, float)

    AXIS = 26        # time labels under the plot
    GUTTER = 58      # pitch / string labels on the left
    LEAD = .25       # playhead sits a quarter of the way in
    STRIP = 22       # above and below the notes: what is beyond the guitar's range

    def __init__(self, palette, parent=None):
        super().__init__(parent)
        self.p = palette
        self.mode = NOTES
        self.notes_score = VisualScore()
        self.keys_score = VisualScore()
        self.bounds = (41, 84)
        self.show_range = False
        self.marks = VisualScore()
        self.message = ''            # shown while there is nothing to draw
        self.position = 0.
        self.zooms = {NOTES: 1., KEYS: 1.}   # each view keeps its own range
        self._lane_starts = {}
        self._key_pps = 120.
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    # -- data -----------------------------------------------------------
    def set_palette(self, palette):
        self.p = palette
        self.update()

    def set_message(self, text):
        self.message = text
        self.update()

    def set_scores(self, notes_score, keys_score, bounds=(41, 84), show_range=False, marks=None):
        self.notes_score, self.keys_score = notes_score, keys_score
        self.bounds, self.show_range = bounds, show_range
        self.marks = marks or VisualScore()
        lanes = {}
        for n in keys_score.notes:
            lanes.setdefault(n.lane, []).append(n.start)
        self._lane_starts = lanes
        # Pick a scale where typical same-string repeats leave room for a key label.
        gaps = sorted(b-a for starts in lanes.values() for a, b in zip(starts, starts[1:]) if b-a > .005)
        quick = gaps[len(gaps)//4] if gaps else .25
        self._key_pps = min(420., max(70., 30/quick))
        self.update()
        self._emit_window()

    def set_mode(self, mode):
        self.mode = mode
        self.update()
        self._emit_window()

    def set_position(self, position):
        position = max(0., position)
        if position == self.position:
            return
        self.position = position
        self.update()
        self._emit_window()

    # -- geometry -------------------------------------------------------
    def _score(self):
        return self.keys_score if self.mode == KEYS else self.notes_score

    def _plot(self):
        return QRectF(self.GUTTER, 0, max(10., self.width()-self.GUTTER), max(10., self.height()-self.AXIS))

    MIN_SPAN = 1.

    def _base_span(self):
        """Seconds shown at zoom 1: about 10 s of notes, or keys spaced to fit labels."""
        plot = self._plot()
        return 10. if self.mode != KEYS else plot.width()/self._key_pps

    def _max_span(self):
        return max(2*self.MIN_SPAN, self._score().duration)

    def seconds_visible(self):
        span = self._base_span()/self.zooms[self.mode]
        return min(self._max_span(), max(self.MIN_SPAN, span))

    def set_span(self, span):
        span = min(self._max_span(), max(self.MIN_SPAN, span))
        self.zooms[self.mode] = self._base_span()/span
        self.update()
        self._emit_window()

    def zoom_by(self, factor):
        self.set_span(self.seconds_visible()/factor)

    def drag_edge(self, side, t):
        """Resize the range so the given window edge lands on time t."""
        position, lead = self.position, self.LEAD
        if side == 'right':
            span = (t-position)/(1-lead)
            if position-lead*span <= 0:
                span = t   # window pinned at 0:00
        else:
            if t >= position-.05:
                return
            span = (position-t)/lead
        if span > 0:
            self.set_span(span)

    def time_window(self):
        span = self.seconds_visible()
        left = max(0., self.position-span*self.LEAD)
        return left, left+span

    def _emit_window(self):
        self.window_changed.emit(*self.time_window())

    def _x(self, t, left, span, plot):
        return plot.left()+(t-left)/span*plot.width()

    # -- painting -------------------------------------------------------
    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        plot = self._plot()
        if not self._score().notes:
            self._draw_message(painter)
            return
        left, right = self.time_window()
        span = right-left
        self._draw_ground(painter, plot)
        self._draw_time_grid(painter, plot, left, span)
        painter.save()
        painter.setClipRect(plot)
        self._draw_score(painter, plot, left, span)
        painter.restore()
        self._draw_labels(painter, plot)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self.p.accent))
        painter.drawRect(QRectF(self._x(self.position, left, span, plot)-1, plot.top(), 2, plot.height()+3))

    def _draw_message(self, painter):
        painter.setPen(QColor(self.p.text2))
        painter.setFont(font(10.5))
        painter.drawText(QRectF(self.rect()), Qt.AlignCenter, self.message)

    def _draw_ground(self, painter, plot):
        (self._draw_lanes if self.mode == KEYS else self._draw_rows)(painter, plot)

    def _draw_score(self, painter, plot, left, span):
        (self._draw_keys if self.mode == KEYS else self._draw_notes)(painter, plot, left, span)

    def _draw_labels(self, painter, plot):
        (self._draw_string_labels if self.mode == KEYS else self._draw_pitch_labels)(painter, plot)

    def _draw_time_grid(self, painter, plot, left, span):
        p = self.p
        step = next((s for s in (.5, 1, 2, 5, 10, 15, 30, 60) if s/span*plot.width() >= 80), 120)
        strip = self._strip() if self.mode == NOTES else 0
        painter.setFont(font(8.5))
        t = int(left/step+.999)*step
        while t <= left+span:
            x = self._x(t, left, span, plot)
            painter.setPen(QPen(QColor(p.line), 1))
            painter.drawLine(QPointF(x, plot.top()+strip), QPointF(x, plot.bottom()-strip))
            painter.setPen(QColor(p.text2))
            label = clock(t) if step >= 1 else f'{clock(t)}.{int(t*10) % 10}'
            if x <= plot.right()-14:
                painter.drawText(QRectF(x-40, plot.bottom()+3, 80, self.AXIS-4), Qt.AlignCenter, label)
            t += step

    # Notes ----------------------------------------------------------------
    def _strip(self):
        """Height of the strips for what is beyond the guitar's range; 0 when nothing is."""
        low, high = self.bounds
        beyond = self.show_range and any(s.notes and (s.low < low or s.high > high)
                                         for s in (self.notes_score, self.marks))
        return self.STRIP if beyond else 0

    def _pitch_range(self):
        if self.show_range:
            return self.bounds
        score = self.notes_score
        low, high = score.low-2, score.high+2
        if high-low < 24:
            mid = (high+low)//2
            low, high = mid-12, mid+12
        return low, high

    def _rows(self, plot):
        """(lowest pitch, highest, height of the strips, place), place: pitch -> (top, height) of
        its row, or of its mark in the strip above or below the guitar's range."""
        low, high = self._pitch_range()
        strip = self._strip()
        bottom = plot.bottom()-strip
        row = (plot.height()-2*strip)/(high-low+1)
        above, below = (plot.top()+strip/2-4.5, 9.), (plot.bottom()-strip/2-4.5, 9.)

        def place(pitch):
            if strip and not low <= pitch <= high:
                return above if pitch > high else below
            return bottom-(min(high, max(low, pitch))-low+1)*row, row
        return low, high, strip, place

    def _draw_rows(self, painter, plot):
        p = self.p
        low, high, strip, place = self._rows(plot)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(p.band))
        for pitch in range(low, high+1):
            if pitch % 12 in (1, 3, 6, 8, 10):
                y, row = place(pitch)
                painter.drawRect(QRectF(plot.left(), y, plot.width(), row))
        painter.setBrush(QColor(p.outside))
        for y in (plot.top(), plot.bottom()-strip) if strip else ():
            painter.drawRect(QRectF(plot.left(), y, plot.width(), strip))

    def _draw_notes(self, painter, plot, left, span):
        p, now = self.p, self.position
        self._draw_marks(painter, plot, left, span)
        place = self._rows(plot)[3]
        painter.setPen(Qt.NoPen)
        ahead, gone = [QColor(c) for c in p.notes], [QColor(p.gone(c)) for c in p.notes]
        sounding = []
        for n in self.notes_score.between(left, left+span):
            y, row = place(n.pitch)
            height = max(2., min(row-1., 16.))
            x0, x1 = self._x(n.start, left, span, plot), self._x(n.end, left, span, plot)
            box = QRectF(x0, y+(row-height)/2, max(2., x1-x0-1.5), height)
            if n.start <= now < n.end:
                sounding.append((box, n.lane))
                continue
            painter.setBrush((gone if n.end <= now else ahead)[n.lane % len(ahead)])
            painter.drawRoundedRect(box, min(3., height/2), min(3., height/2))
        for box, lane in sounding:
            radius = min(3., box.height()/2)
            draw_ring(painter, box, radius, p, p.stage)
            painter.setBrush(QColor(p.notes[lane % len(p.notes)]))
            painter.drawRoundedRect(box, radius, radius)
        for c in self.notes_score.crosses:
            if left <= c.start < left+span:
                y, row = place(c.pitch)
                size = min(5., max(3., row*.45))
                draw_cross(painter, self._x(c.start, left, span, plot)+size, y+row/2, size,
                           p.faint if c.start < now else p.text, c.played)

    def _draw_marks(self, painter, plot, left, span):
        """Outlines behind the notes: solid = original pitch of a moved note, dashed = a note
        that is not played."""
        painter.setBrush(Qt.NoBrush)
        low, high, _, place = self._rows(plot)
        pens = {}
        for within in (True, False):
            ink = QColor(self.p.text2)
            ink.setAlphaF(.55 if within else .85)
            for line in (Qt.SolidLine, Qt.DashLine):
                pens[within, line] = QPen(ink, 1.2, line)
        for n in self.marks.between(left, left+span):
            y, row = place(n.pitch)
            x0, x1 = self._x(n.start, left, span, plot), self._x(n.end, left, span, plot)
            height = max(3., min(row-2., 14.))
            painter.setPen(pens[low <= n.pitch <= high, Qt.DashLine if n.lane == DROPPED else Qt.SolidLine])
            painter.drawRoundedRect(QRectF(x0+.6, y+(row-height)/2, max(2., x1-x0-2.4), height), 3, 3)

    def _draw_pitch_labels(self, painter, plot):
        low, high, strip, place = self._rows(plot)
        painter.setFont(font(8.5))
        painter.setPen(QColor(self.p.text2))
        right = Qt.AlignRight | Qt.AlignVCenter
        for pitch in range(low, high+1):
            y, row = place(pitch)
            y += row/2
            if pitch % 12 == 0 and (not strip or plot.top()+strip+8 <= y <= plot.bottom()-strip-8):
                painter.drawText(QRectF(0, y-9, self.GUTTER-10, 18), right, note_name(pitch))
        for y in (plot.top(), plot.bottom()-strip) if strip else ():
            painter.drawText(QRectF(0, y, self.GUTTER-10, strip), right, tr('view.out_of_range'))

    # Keys -----------------------------------------------------------------
    def _lane_y(self, plot, lane):
        step = plot.height()/len(STRING_KEYS)
        return plot.top()+(len(STRING_KEYS)-1-lane)*step, step

    def _draw_lanes(self, painter, plot):
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self.p.band))
        for lane in range(1, len(STRING_KEYS), 2):
            top, step = self._lane_y(plot, lane)
            painter.drawRect(QRectF(plot.left(), top, plot.width(), step))

    def _draw_keys(self, painter, plot, left, span):
        p, now = self.p, self.position
        label_font = font(10, QFont.DemiBold)
        metrics = QFontMetricsF(label_font)
        painter.setFont(label_font)
        for n in self.keys_score.between(left, left+span):
            if n.fret is None:
                continue
            top, step = self._lane_y(plot, n.lane)
            starts = self._lane_starts.get(n.lane, ())
            i = bisect_right(starts, n.start+1e-6)
            limit = self._x(starts[i], left, span, plot)-3 if i < len(starts) else plot.right()
            x0 = self._x(n.start, left, span, plot)
            x1 = max(x0+4, min(self._x(n.end, left, span, plot), limit))
            x1 = max(x1, min(x0+22, limit))
            height = min(step*.62, 40.)
            chip = QRectF(x0, top+(step-height)/2, max(3., x1-x0), height)
            colour = p.notes[n.lane % len(p.notes)]
            past = n.end <= now
            fill = p.gone(colour) if past else colour
            radius = min(6., height/2, chip.width()/2)
            if n.start <= now < n.end:
                draw_ring(painter, chip, radius, p, p.stage)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(chip, radius, radius)
            label = FRET_KEYS[n.fret].upper()
            if chip.width() >= metrics.horizontalAdvance(label)+6:
                painter.setPen(QColor(p.text2 if past else readable_on(fill)))
                painter.drawText(chip, Qt.AlignCenter, label)

    def _draw_string_labels(self, painter, plot):
        for lane, key in enumerate(STRING_KEYS):
            top, step = self._lane_y(plot, lane)
            size = min(30., step*.8)
            draw_key(painter, QRectF(16, top+(step-size)/2, 30, size), key.upper(), self.p, self.p.notes[lane])

    # -- input ----------------------------------------------------------
    def mousePressEvent(self, event):
        if not self._score().notes:
            return
        plot = self._plot()
        left, right = self.time_window()
        t = left+(event.position().x()-plot.left())/plot.width()*(right-left)
        self.seek.emit(min(self._score().duration, max(0., t)))

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.zoom_by(1.2 if event.angleDelta().y() > 0 else 1/1.2)
            event.accept()
        else:
            event.ignore()
