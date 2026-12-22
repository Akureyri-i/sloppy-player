"""A Snow Day song code that also holds the performance, so another player of this program
can play the piece from the code alone: no score, no analysis model, no planning.

The game (GuitarData.Validate) keeps what it knows of a song and drops the rest, but it
keeps fingerings the sequence never uses, with their ids and names. The performance sits
in a few of those (`write`), so it is still there in a code exported from the game. It is
the notes in score time: when, which string, from which step, how long, rolled chords and
the X's played, with the score's tempos and bars. Frets follow from the steps.

The four characters after a song's name (`identity`) are a hash of all that: the same
arrangement of the same score has the same ones, whatever the speed. `read` checks them,
so a song changed in the game's editor is not played with notes that no longer fit.
"""
from __future__ import annotations

import base64
from collections import defaultdict
import hashlib
import json
import re
import zlib

from .i18n import tr
from .midi import MeterMap, TempoMap
from .model import SNOW_DAY, TUNING, GameSong, Note, Song, Source
from .visual import open_string

VERSION = 1
NAME = 'Sloppy Player '              # begins the names of the fingerings that hold data
ID_CHARS, NAME_CHARS = 90, 220       # data in one fingering's id and name (the game: 100 and 240 bytes)
LENGTH = 24                          # note lengths, in this many parts of a quarter note
UP, DOWN = 8, 16                     # bits beside a note's string: in a rolled chord


def _varints(values):
    out = bytearray()
    for n in values:
        while n > 127:
            out.append(n & 127 | 128)
            n >>= 7
        out.append(n)
    return bytes(out)


class _Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def numbers(self, count):
        out = []
        for _ in range(count):
            n = shift = 0
            while True:
                byte = self.data[self.at]
                self.at += 1
                n |= (byte & 127) << shift
                shift += 7
                if byte < 128:
                    break
            out.append(n)
        return out

    def one(self):
        return self.numbers(1)[0]


def _gaps(values):
    return [b-a for a, b in zip([0]+values, values)]


def _sums(gaps):
    out, total = [], 0
    for g in gaps:
        total += g
        out.append(total)
    return out


def performance(arrangement, plan):
    """The notes the song's plan plays as bytes (see the module docstring)."""
    song, speed = arrangement.song, arrangement.config.speed
    tpb = song.ticks_per_beat
    unit = max(1, tpb//LENGTH)
    notes = sorted(((f.voice.note.tick, f.step, f.string, f.voice.pitch, f.voice.note) for s in plan.strikes
                    for f in s.notes), key=lambda n: n[:4])
    ticks = [n[0] for n in notes]
    steps = _gaps([n[1] for n in notes])
    slaps = {round(t, 6) for t in arrangement.slaps}
    x = defaultdict(set)                 # tick -> the strings an X is written on
    for n in song.x_notes:
        if round(n.start/speed, 6) in slaps:
            x[n.tick].add(open_string(song, n))
    x = sorted(x.items())
    roll = {1: UP, -1: DOWN}
    values = [VERSION, tpb, len(song.tempos), *_gaps([t for t, _ in song.tempos]), *(us for _, us in song.tempos),
              len(song.meters), *_gaps([t for t, _, _ in song.meters]), *(v for _, n, d in song.meters for v in (n, d)),
              len(notes), *_gaps(ticks), *(n[2] | roll.get(song.rolled.get(n[4].id), 0) for n in notes),
              *(2*s if s >= 0 else -2*s-1 for s in steps),
              *(max(1, (n[4].end_tick-n[4].tick)//unit) for n in notes),
              len(x), *_gaps([t for t, _ in x]), *(sum(1 << s for s in strings) for _, strings in x)]
    return _varints(values)


def identity(data, frets):
    """Four characters for a performance and the frets of each step."""
    return hashlib.sha256(data+json.dumps([list(f) for f in frets]).encode()).hexdigest()[:4].upper()


def fingerings(arrangement, plan):
    """(the identity, the fingerings that hold the performance; none where they do not fit
    beside the piece's own)."""
    from .snowsong import MAX_FINGERINGS
    data = performance(arrangement, plan)
    code = identity(data, [plan.fingerings[i] for i in plan.sequence])
    text = base64.b64encode(zlib.compress(data, 9)).decode()
    size = ID_CHARS+NAME_CHARS
    parts = [text[k:k+size] for k in range(0, len(text), size)]
    if len(plan.fingerings)+len(parts) > min(MAX_FINGERINGS, 100+len(plan.fingerings)):
        parts = []
    return code, [dict(id=f'{code}{k:02d}{part[:ID_CHARS]}', name=NAME+part[ID_CHARS:], action='fret',
                       frets=[-1]*6, strings=[False]*6) for k, part in enumerate(parts)]


def _library(text):
    """The game's song library in the text: all of it, or a line of it (an exported file)."""
    for part in (text, *text.splitlines()):
        if part.lstrip().startswith('{'):
            try:
                library = json.loads(part)
            except ValueError:
                continue
            if isinstance(library, dict) and isinstance(library.get('songs'), list):
                return library
    return None


def read(text):
    """The first song with a performance in a song code, as a Song that 原样演奏 plays as
    it is, named as in the game; None if the text is no song code."""
    library = _library(text.strip().lstrip('\ufeff'))
    if library is None:
        return None
    for data in library['songs']:
        parts = sorted((p['id'][4:6], p['id'][:4], p['id'][6:]+p['name'][len(NAME):]) for p in data['presets']
                       if p['name'].startswith(NAME) and re.match(r'[0-9A-F]{4}\d\d', p['id']) and max(p['frets']) < 0)
        if parts:
            return _song(data, parts[0][1], ''.join(p[2] for p in parts))
    raise ValueError(tr('error.song_code.empty'))


def _song(data, code, text):
    presets = {p['id']: k for k, p in enumerate(data['presets'])}
    frets = [tuple(p['frets']) for p in data['presets']]
    sequence = [presets[i] for i in data['sequence']]
    try:
        packed = zlib.decompress(base64.b64decode(text))
    except (ValueError, zlib.error):
        packed = b''
    if identity(packed, [frets[i] for i in sequence]) != code:
        raise ValueError(tr('error.song_code.changed'))
    if packed[0] != VERSION:
        raise ValueError(tr('error.song_code.newer'))
    r = _Reader(packed)
    _, tpb = r.numbers(2)
    count = r.one()
    tempos = tuple(zip(_sums(r.numbers(count)), r.numbers(count)))
    count = r.one()
    at, parts = _sums(r.numbers(count)), r.numbers(2*count)
    meters = tuple((t, parts[2*k], parts[2*k+1]) for k, t in enumerate(at))
    count = r.one()
    ticks, strings = _sums(r.numbers(count)), r.numbers(count)
    steps = _sums([-(s+1)//2 if s % 2 else s//2 for s in r.numbers(count)])
    lengths = r.numbers(count)
    slapped = r.one()
    slaps = list(zip(_sums(r.numbers(slapped)), r.numbers(slapped)))
    clock, bars, unit = TempoMap(tempos, tpb), MeterMap(meters, tpb), max(1, tpb//LENGTH)

    def note(ident, pitch, tick, length):
        return Note(ident, pitch, 80, clock.seconds_at(tick), clock.seconds_at(tick+length), tick, tick+length,
                    tick/tpb, bars.strength(tick), '0:0', 0)
    notes, tab, rolled = [], {}, {}
    for k, (tick, marks, step, length) in enumerate(zip(ticks, strings, steps, lengths)):
        string, fret = marks & 7, frets[sequence[step]][marks & 7]
        notes.append(note(k, TUNING[string]+fret, tick, length*unit))
        tab[k] = (string, fret)
        if marks & (UP | DOWN):
            rolled[k] = 1 if marks & UP else -1
    x_notes = [note(count+k, TUNING[string], tick, unit) for k, (tick, string) in
               enumerate((tick, s) for tick, mask in slaps for s in range(6) if mask >> s & 1)]
    title = data['name'].rsplit(' · ', 1)[0]
    used = sorted(set(sequence))
    game_song = GameSong(tuple(frets[i] for i in used), tuple(data['presets'][i]['name'] for i in used),
                         tuple(used.index(i) for i in sequence), dict(enumerate(steps)))
    pitches = [n.pitch for n in notes] or [SNOW_DAY.tuning[0]]
    return Song(title, notes, [Source('0:0', 0, 0, title, len(notes), min(pitches), max(pitches))],
                max((n.end for n in notes+x_notes), default=0.), tpb, meters=meters, tempos=tempos, tab=tab,
                tab_open={'0:0': (0,)*6}, x_notes=x_notes, rolled=rolled, game_song=game_song)
