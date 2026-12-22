"""A sheet for playing a Snow Day song by hand (手弹谱), as text: what to press on each beat.

The song code (snowsong.song_code) holds the left hand, a fingering for every step, and
the game shows only which step comes next. The sheet adds the rest: when to change the
step and which strings to pluck. One bar per line, beats between `|`, a beat's parts
apart by spaces, each as short as the notes in it need; `-` where nothing is pressed.
`[X]` or `[ZZ]` before a note: press that first, to change the step. Keys written
together are pressed together, after `~` one after another (a rolled chord). `,` is an X.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict

from .i18n import tr
from .model import SNOW_DAY

PARTS = (1, 2, 3, 4, 6, 8)           # equal parts a beat may be divided into
NEAR = .04                           # a note this close to a part (in beats) is on it
SLOWER = .08                         # tell the beat's length again when it changed this much


def bars(meters, tpb, end):
    """[(first tick, ticks per beat, beats)] of every bar up to the tick `end`."""
    out = []
    for k, (start, numerator, denominator) in enumerate(meters):
        until = meters[k+1][0] if k+1 < len(meters) else end+1
        beat = tpb*4/denominator
        at = start
        while at < until-1e-6:
            whole = k+1 == len(meters) or until-at >= numerator*beat-1e-6
            out.append((at, beat, numerator if whole else max(1, round((until-at)/beat))))
            at += numerator*beat
    return out


def moments(arrangement, step):
    """{tick: what to press at it, as text}, from the step the song is at."""
    song, speed = arrangement.song, arrangement.config.speed
    keys = [k.upper() for k in SNOW_DAY.string_keys]
    slaps = {round(t, 6) for t in arrangement.slaps}
    out = defaultdict(str)
    for n in song.x_notes:
        if round(n.start/speed, 6) in slaps:
            out[n.tick] = SNOW_DAY.slap_key
    played = defaultdict(list)
    for s in arrangement.strikes:
        for f in s.notes:
            played[f.voice.note.tick, s.time-s.roll].append((s.roll, f.string, f.step, f.voice.note.id))
    for (tick, _), notes in sorted(played.items()):
        there = notes[0][2]
        if there != step:
            key = SNOW_DAY.next_key if there > step else SNOW_DAY.previous_key
            out[tick] += f'[{key.upper()*abs(there-step)}]'
        step = there
        out[tick] += ('~' if any(n[3] in song.rolled for n in notes) and len(notes) > 1 else '')+''.join(
            keys[string] for _, string, _, _ in sorted(notes))
    return dict(out)


def _beat(items):
    """The beat's presses, [(where in it, 0-1, text)], over as few equal parts as they need."""
    parts = next((n for n in PARTS if all(abs(at*n-round(at*n)) <= NEAR*n for at, _ in items)), PARTS[-1])
    cells = [[] for _ in range(parts)]
    for at, text in items:
        cells[min(parts-1, round(at*parts))].append(text)
    return ' '.join('+'.join(c) or '-' for c in cells)


def write(arrangement, title):
    song = arrangement.song
    first = arrangement.strikes[0].notes[0].step
    presses = moments(arrangement, first)
    ticks = sorted(presses)
    shown = None
    tempo_ticks = [t for t, _ in song.tempos]
    rows = bars(song.meters, song.ticks_per_beat, ticks[-1])
    starts = [at for at, _, _ in rows]
    by_bar = defaultdict(lambda: defaultdict(list))
    for tick in ticks:
        k = bisect_right(starts, tick+1e-6)-1
        at, beat, count = rows[k]
        place = (tick-at)/beat
        number = int(place+NEAR)
        if number >= count and k+1 < len(rows):          # a hair before the bar line
            k, number, place = k+1, 0, 0.
        by_bar[k][number].append((max(0., place-number), presses[tick]))
    body = []
    for k, (at, beat, count) in enumerate(rows):
        quarter = song.tempos[max(0, bisect_right(tempo_ticks, at+1e-6)-1)][1]/1e6/arrangement.config.speed
        seconds = quarter*beat/song.ticks_per_beat
        if shown is None or abs(seconds-shown) > SLOWER*shown:
            body.append(tr('hand.beat', seconds=f'{seconds:.2f}', count=count))
            shown = seconds
        body.append((k+1, [_beat(by_bar[k][n]) if by_bar[k][n] else '-' for n in range(count)]))
    width = defaultdict(int)
    for row in body:
        if not isinstance(row, str):
            for n, cell in enumerate(row[1]):
                width[n] = max(width[n], len(cell))
    lines = [title, '', tr('hand.how'), '', tr('hand.first', step=first+1), '']
    for row in body:
        if isinstance(row, str):
            lines += ['', row] if lines[-1] else [row]
        else:
            lines.append(f'{row[0]:>3}  '+' | '.join(f'{c:<{width[n]}}' for n, c in enumerate(row[1])).rstrip())
    return '\n'.join(lines)+'\n'
