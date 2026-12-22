"""Snowday's song mode (曲谱模式): a guitarist's fingering for one piece, as a song of the game.

The game plays a song as steps. A step holds one fret for each string (a left-hand
shape); X moves to the next step and a string key plucks its string at that step's
fret; notes already sounding keep sounding when the step changes. plan() keeps the
arrangement's notes and times and chooses each note's string and fret and where the
steps change. In order of cost: not cutting notes that should still sound (as
engine.CUT; the same pitch again is not a cut) and not plucking a string whose key is
still down; few steps and few shapes (a step that fits a shape already used, or grows
one, adds none); low frets. The game lets a step hold any fret on each string.

A guitar tab played with its own strings and frets (`fixed`, engine.tab_fingering) stays
playable by a real hand (`hand`, strain: fretted notes within SPAN frets, open strings
free, at most four fingers with the lowest fret barred), which comes before few steps.
Such tabs return to the same few shapes, so Z may also go back to an earlier step
instead of repeating it (fold); everything else only goes forward.

A beam search over onsets with exact costs: a state is the current step's shape and the
last note on each string that still matters; a new step starts when a note does not fit
the shape, or instead of a harder one. It is deterministic, so the same arrangement always
gives the same song, and each result is kept on disk (cache.CACHE_ROOT). It plans on the
score's own time with the default key timing (WIDTH), so changing the speed or the key
timing keeps the song: nothing to import again.
song_arrangement() is the arrangement 曲谱模式 plays: each note knows its step
(Fingering.step). song_code() writes the plan as the game's version-3 song JSON
(export.snow_day_import_code), with the performance for other players (songcode).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
import marshal

from .cache import CACHE_ROOT, save_cache
from .jobs import checkpoint
from .model import SNOW_DAY

MAX_STEPS, MAX_FINGERINGS = 1024, 200     # the game's limits for one song
SPAN = 3            # fretted notes of one step this many frets apart need no stretch
REACH = SPAN+4      # a hand: one onset's fretted notes further apart are not tried (unless nothing else fits)
JUMP, EXTRA = 3, .25        # going back: steps in one move; an extra key press costs a quarter of a step
FOLDS = 60          # going back: states kept per change
# Costs, scaled so a step costs 1000: a second of a still-wanted note cut costs as much
# as 20 steps (engine.CUT against engine.MOVE's tenth of a step per fret). A stretch
# costs more than a step: a shape a hand cannot hold is the last resort (piano chords
# wider than a hand), per fret or finger beyond one hand. A new hand shape costs half a step.
STEP, STRETCH, SHAPE, FRET, CUT, CLOSE = 1000, 5000, 500, 2, 20000, 100000
# A song with somewhat too many shapes for the game (up to TRY times the limit) is planned
# again with a new one costing more, until it fits.
DEARER, TRY = (4, 16), 1.8
BEAM, CHOICES = 64, 48      # states kept per onset; ways to play one onset tried
WIDTH = .025        # a key is down this long (Config.hold by default, no gap)
NAMES = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')
CHORDS = (('', (0, 4, 7)), ('m', (0, 3, 7)), ('7', (0, 4, 7, 10)), ('m7', (0, 3, 7, 10)), ('maj7', (0, 4, 7, 11)),
          ('sus4', (0, 5, 7)), ('sus2', (0, 2, 7)), ('dim', (0, 3, 6)), ('aug', (0, 4, 8)))


@dataclass(frozen=True)
class SongPlan:
    strikes: list            # the arrangement's strikes with the new strings and frets
    steps: list              # step index of each strike
    fingerings: list         # distinct fingerings: fret per string, low E first, -1 unused
    sequence: list           # fingering index of each step of the game's song
    names: list              # name of each fingering: a chord, else its frets
    stats: dict

    @property
    def fits(self):
        return len(self.sequence) <= MAX_STEPS and len(self.fingerings) <= MAX_FINGERINGS


def onsets(strikes):
    """[(time, [(strike, finger)])]: strikes at one moment share a step, as does a rolled chord."""
    groups = []
    for strike in sorted(strikes, key=lambda s: s.time-s.roll):
        time = strike.time-strike.roll
        if groups and abs(groups[-1][0]-time) < 1e-9:
            groups[-1][1].extend((strike, f) for f in strike.notes)
        else:
            groups.append((time, [(strike, f) for f in strike.notes]))
    return groups


def song_arrangement(arrangement, fixed=None, hand=None, given=None):
    """The arrangement 曲谱模式 plays, with its plan (Arrangement.song_plan). fixed: {note id:
    (string, fret)} the plan keeps; hand: the frets of the open strings of a tab played as
    written by hand; given: the model.GameSong to play instead of planning one. A plan that
    does not fit one song of the game leaves the strikes as they were."""
    from .engine import cut_notes as engine_cut_notes
    song_plan = plan(arrangement, fixed, hand) if given is None else _given(arrangement, given)
    stats = dict(arrangement.stats, snow_song=dict(song_plan.stats, fits=song_plan.fits))
    if not song_plan.fits:
        return replace(arrangement, stats=stats, song_plan=song_plan)
    stats['cut_notes'] = engine_cut_notes(song_plan.strikes, arrangement.config)
    return replace(arrangement, strikes=song_plan.strikes, stats=stats, song_plan=song_plan)


def plan(arrangement, fixed=None, hand=None):
    config, fixed = arrangement.config, fixed or {}
    strikes = _together(arrangement.strikes, config, fixed)
    groups = [(round(time*config.speed, 3), items) for time, items in onsets(strikes)]
    path = _cache_path(groups, config, fixed, hand)
    chosen = _cached(path, groups)
    if chosen is None:
        chosen = _search(groups, config, fixed, hand, SHAPE)
        for times in DEARER:
            if not MAX_FINGERINGS < len(_assemble(arrangement, strikes, groups, chosen, hand).fingerings) <= TRY*MAX_FINGERINGS:
                break
            chosen = _search(groups, config, fixed, hand, times*SHAPE)
        save_cache(path, lambda stream: json.dump(chosen, stream))
    return _assemble(arrangement, strikes, groups, chosen, hand)


def _together(strikes, config, fixed):
    """The notes of a chord at its own moment. The general mode may press one a little
    later, on a string another note of the chord uses; here every note gets a string of
    its own, where there are enough."""
    out, chord = [], []

    def close():
        at = max((s.intended for s in chord), default=0.)
        if any(s.time-s.roll > at+1e-9 for s in chord) and _placeable([f for s in chord for f in s.notes], config, fixed):
            out.extend(replace(s, time=at+s.roll) for s in chord)
        else:
            out.extend(chord)
    for s in sorted(strikes, key=lambda s: s.intended):
        if chord and s.intended-chord[0].intended > config.chord_window/config.speed+1e-9:
            close()
            chord = []
        chord.append(s)
    close()
    return sorted(out, key=lambda s: (s.time, s.intended, s.notes[0].voice.note.id))


def _placeable(fingers, config, fixed):
    """Whether these notes fit on strings of their own."""
    free = [{fixed[f.voice.note.id][0]} if f.voice.note.id in fixed else
            {s for s in range(6) if 0 <= f.voice.pitch-config.tuning[s] < config.game_profile.frets} for f in fingers]
    taken = {frozenset()}
    for strings in sorted(free, key=len):
        taken = {used | {s} for used in taken for s in strings-used}
    return bool(taken)


def _given(arrangement, song):
    strikes = [replace(s, notes=tuple(replace(f, step=song.steps[f.voice.note.id]) for f in s.notes))
               for s in arrangement.strikes]
    return _plan(arrangement, strikes, [s.notes[0].step for s in strikes], list(song.fingerings),
                 list(song.sequence), list(song.names))


def _cache_path(groups, config, fixed, hand):
    digest = hashlib.sha256(marshal.dumps(__loader__.get_code(__name__)))   # this module's code; also in a frozen build
    digest.update(json.dumps([hand, config.tuning, config.game_profile.frets, config.game_profile.sound_length,
                              [[time, [(f.voice.pitch, f.voice.note.end, f.voice.weight, fixed.get(f.voice.note.id)) for _, f in items]]
                               for time, items in groups]]).encode())
    return CACHE_ROOT/'snow_songs'/(digest.hexdigest()+'.json')


def _cached(path, groups):
    try:
        chosen = json.loads(path.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return None
    if len(chosen) != len(groups) or any(len(c) != len(items) for (_, c), (_, items) in zip(chosen, groups)):
        return None
    return chosen


def _choices(items, config, fixed, hand):
    """Ways to play one onset, a (string, fret) per note on distinct strings, cheapest
    first by their own strain and frets: [(pairs, fret cost)]."""
    tuning, top = config.tuning, config.game_profile.frets
    options = [[fixed[f.voice.note.id]] if f.voice.note.id in fixed else
               [(s, f.voice.pitch-tuning[s]) for s in range(6) if 0 <= f.voice.pitch-tuning[s] < top] for _, f in items]
    found = []

    def walk(i, picked, lo, hi):
        if i == len(options):
            shape = [-1]*6
            for s, f in picked:
                shape[s] = f
            frets = FRET*sum(f for _, f in picked)
            found.append((frets+STRETCH*strain(shape, hand), frets, tuple(picked)))
            return
        for s, f in options[i]:
            if any(s == t for t, _ in picked):
                continue
            held = max(0, f-hand[s]) if hand else 0
            low, high = (min(lo, held), max(hi, held)) if held and hi else (held, held) if held else (lo, hi)
            if high-low <= REACH:
                walk(i+1, picked+[(s, f)], low, high)
    walk(0, [], 0, 0)
    if not found:     # a chord no strings are left for: as the arrangement plays it
        pairs = tuple((f.string, f.fret) for _, f in items)
        found.append((0, FRET*sum(f for _, f in pairs), pairs))
    found.sort()
    return [(pairs, frets) for _, frets, pairs in found[:CHOICES]]


def _search(groups, config, fixed, hand, new_shape):
    """[[new step?, [[string, fret] per note]] per onset]; times are the score's."""
    width = WIDTH
    length = config.game_profile.sound_length
    subsets, strains, ways = {}, {}, {}

    def effort(shape):
        value = strains.get(shape)
        if value is None:
            value = strains[shape] = STRETCH*strain(shape, hand)
        return value

    def closing(shape, library):
        """Cost and shapes used after a step with this shape ends."""
        key = frozenset((s, f) for s, f in enumerate(shape) if f >= 0)
        parts = subsets.get(key)
        if parts is None:
            items = sorted(key)
            parts = subsets[key] = frozenset(frozenset(c for k, c in enumerate(items) if n >> k & 1)
                                             for n in range(1, 1 << len(items)))
        node = library
        while node is not None:
            parent, known, known_parts = node
            if key in known_parts:
                return 0, library
            if known in parts:
                return 0, (library, key, parts)
            node = parent
        return new_shape, (library, key, parts)

    # A state: (cost, shape, last note per string, shapes used)
    beam = [(0, None, (None,)*6, None)]
    history = []
    for t, (time, items) in enumerate(groups):
        if t % 64 == 0:
            checkpoint()
        notes = [(min(f.voice.note.end, time+length), f.voice.weight, f.voice.pitch) for _, f in items]
        chord = tuple((f.voice.pitch, fixed.get(f.voice.note.id)) for _, f in items)
        choices = ways.get(chord)
        if choices is None:
            choices = ways[chord] = _choices(items, config, fixed, hand)
        best = {}
        for index, (cost, shape, last, library) in enumerate(beam):
            cut = [[_pair_cost(*last[s], time, pitch, width) if last[s] else 0 for s in range(6)]
                   for _, _, pitch in notes]
            ended = None
            for c, (pairs, frets) in enumerate(choices):
                add = frets+sum(cut[i][s] for i, (s, _) in enumerate(pairs))
                last2 = list(last)
                for (s, _), (wanted, weight, pitch) in zip(pairs, notes):
                    last2[s] = (time, wanted, weight, pitch)
                live = tuple(x if x and (x[1]-.05 > time or time-x[0] < width) else None for x in last2)
                options, grow = [], 1
                if shape is not None and all(shape[s] < 0 or shape[s] == f for s, f in pairs):
                    held = list(shape)
                    for s, f in pairs:
                        held[s] = f
                    held = tuple(held)
                    grow = effort(held)-effort(shape)
                    options.append((grow, held, library, False))
                if grow:             # the notes do not fit the step, or would make it harder
                    if ended is None:
                        ended = closing(shape, library) if shape is not None else (0, None)
                    fresh = [-1]*6
                    for s, f in pairs:
                        fresh[s] = f
                    fresh = tuple(fresh)
                    options.append((STEP+ended[0]+effort(fresh), fresh, ended[1], True))
                for extra, held, used, new in options:
                    total = cost+add+extra
                    key = (held, live)
                    if key not in best or total < best[key][0]:
                        best[key] = (total, held, live, used, index, c, new)
        ranked = sorted(best.values(), key=lambda x: (x[0], x[1], x[4], x[5], x[6]))[:BEAM]
        history.append([(x[4], choices[x[5]][0], x[6]) for x in ranked])
        beam = [x[:4] for x in ranked]
    chosen, index = [], 0
    for states in reversed(history):
        parent, pairs, new = states[index]
        chosen.append([new, [list(p) for p in pairs]])
        index = parent
    return chosen[::-1]


def _pair_cost(time1, wanted1, weight1, pitch1, time2, pitch2, width):
    if time2-time1 < width-1e-9:
        return CLOSE                 # the key would still be down
    lost = wanted1-time2
    return round(CUT*weight1*min(lost, 2.)) if lost > .05 and pitch1 != pitch2 else 0


def _assemble(arrangement, played, groups, chosen, hand):
    fingers, step_of, shapes = {}, {}, []
    for (_, items), (new, pairs) in zip(groups, chosen):
        if new:
            shapes.append([-1]*6)
        for (strike, finger), (s, f) in zip(items, pairs):
            fingers[id(finger)] = (s, f)
            shapes[-1][s] = f
            step_of[id(strike)] = len(shapes)-1
    fingerings, of_shape = merge([tuple(s) for s in shapes], hand)
    sequence, renumber = [], []
    for i in of_shape:           # two steps in a row that share a fingering are one step
        if not sequence or sequence[-1] != i:
            sequence.append(i)
        renumber.append(len(sequence)-1)
    if hand is not None:         # the steps in the order played, then where each is in the song
        sequence, places = fold(sequence)
        renumber = [places[k] for k in renumber]
    steps = [renumber[step_of[id(s)]] for s in played]
    strikes = [replace(s, notes=tuple(replace(f, string=fingers[id(f)][0], fret=fingers[id(f)][1], step=step)
                                      for f in s.notes)) for s, step in zip(played, steps)]
    return _plan(arrangement, strikes, steps, fingerings, sequence,
                 [name(f, arrangement.config.tuning) for f in fingerings])


def _plan(arrangement, strikes, steps, fingerings, sequence, names):
    config, notes = arrangement.config, sum(len(s.notes) for s in strikes)
    moves = [abs(b-a) for a, b in zip(steps, steps[1:])]
    stats = dict(steps=len(sequence), fingerings=len(fingerings), notes=notes, changes=sum(m > 0 for m in moves),
                 keys=sum(moves)+notes, cut_notes=cut_notes(strikes, config),
                 cut_notes_general=cut_notes(arrangement.strikes, config))
    return SongPlan(strikes, steps, fingerings, sequence, names, stats)


def fold(sequence):
    """The steps of a song for these fingerings in playing order, going back to a step that
    already holds one where that is at most JUMP away: (fingering of each step, the step of
    each item). A beam search for few steps and few extra key presses."""
    tapes, known = [(sequence[0],)], {}
    states = {(0, 0): (0, None)}             # (tape, step): (extra presses, moves so far)
    for item in sequence[1:]:
        found = {}

        def put(tape, step, extra, moves):
            if (tape, step) not in found or extra < found[tape, step][0]:
                found[tape, step] = (extra, moves)

        def grown(tape, side):
            key = (tape, side, item)
            if key not in known:
                known[key] = len(tapes)
                tapes.append(tapes[tape]+(item,) if side else (item,)+tapes[tape])
            return known[key]
        for (tape, step), (extra, moves) in states.items():
            steps = tapes[tape]
            last = len(steps)-1
            for there in range(max(0, step-JUMP), min(last, step+JUMP)+1):
                if steps[there] == item:
                    put(tape, there, extra+abs(there-step)-1, (there-step, moves))
            if last+1-step <= JUMP:
                put(grown(tape, 1), last+1, extra+last-step, (last+1-step, moves))
            if step+1 <= JUMP:
                put(grown(tape, 0), 0, extra+step, (-(step+1), moves))
        ranked = sorted(found.items(), key=lambda x: (len(tapes[x[0][0]])+EXTRA*x[1][0], x[0]))
        # The states at the end of their steps can always go on.
        ends = [x for x in ranked if x[0][1] == len(tapes[x[0][0]])-1]
        states = dict(ranked[:FOLDS]+ends[:FOLDS//3])
    (tape, step), (_, moves) = min(states.items(), key=lambda x: (len(tapes[x[0][0]])+EXTRA*x[1][0], x[0]))
    places = [step]
    while moves:
        places.append(places[-1]-moves[0])
        moves = moves[1]
    return list(tapes[tape]), places[::-1]


def cut_notes(strikes, config):
    """Notes stopped more than 50 ms early by a different pitch on their string. (A note
    struck again on its string continues as itself; engine.cut_notes counts those too.)"""
    until, count = {}, 0
    for strike in strikes:
        for f in strike.notes:
            end, pitch = until.get(f.string, (0., None))
            count += strike.time < end-.05 and pitch != f.voice.pitch
            until[f.string] = (min(f.voice.note.end/config.speed, strike.time+config.game_profile.sound_length),
                               f.voice.pitch)
    return count


def merge(shapes, hand=None):
    """Distinct fingerings for the steps' shapes, and each shape's fingering. A step plucks
    only its own strings, so shapes that agree on every string both use can share one
    fingering, when it is no harder to hold than either. Larger shapes first, so a
    chord's fragments join the chord."""
    fingerings, index = [], {}
    for shape in sorted(set(shapes), key=lambda s: (-sum(f >= 0 for f in s), s)):
        for i, f in enumerate(fingerings):
            if all(x < 0 or y < 0 or x == y for x, y in zip(shape, f)):
                joined = tuple(max(x, y) for x, y in zip(shape, f))
                if strain(joined, hand) <= min(strain(shape, hand), strain(f, hand)):
                    fingerings[i] = joined
                    index[shape] = i
                    break
        else:
            index[shape] = len(fingerings)
            fingerings.append(shape)
    return fingerings, [index[s] for s in shapes]


def strain(fingering, hand):
    """What of a shape one hand cannot hold: frets beyond SPAN, and fingers beyond four (the
    lowest fret barred). hand: the frets the open strings sound at (a capo); None: no hand
    has to hold it."""
    if hand is None:
        return 0
    fretted = [f-nut for f, nut in zip(fingering, hand) if f > max(nut, -1)]
    if not fretted:
        return 0
    low = min(fretted)
    return max(0, max(fretted)-low-SPAN)+max(0, sum(f > low for f in fretted)-3)


def name(fingering, tuning):
    """A chord name when the notes make one (C, Am, G7, D/F#), else the frets low E first."""
    pitches = sorted(tuning[s]+f for s, f in enumerate(fingering) if f >= 0)
    classes = {p % 12 for p in pitches}
    if len(classes) >= 3:
        bass = pitches[0] % 12
        found = []
        for root in sorted(classes, key=lambda r: r != bass):
            for suffix, intervals in CHORDS:
                tones = {(root+i) % 12 for i in intervals}
                if classes == tones or classes == tones-{(root+7) % 12}:
                    found.append(NAMES[root]+suffix+('' if root == bass else '/'+NAMES[bass]))
        if found:
            return found[0]
    return '-'.join('x' if f < 0 else str(f) for f in fingering)


def song_code(arrangement, song_plan, title):
    """The game's song library JSON with this one song; (code, song name). It also holds the
    performance, and the name ends with four characters that stand for the whole
    arrangement (songcode): another arrangement shows as a different song in the game."""
    from .songcode import fingerings
    song = arrangement.song
    code, data = fingerings(arrangement, song_plan)
    ids = [_id(i) for i in range(len(song_plan.fingerings))]
    label = f'{title[:60]} · {code}'
    tempo = song.tempos[0][1] if song.tempos else 500000
    beats = song.meters[0][1] if song.meters else 4
    presets = [dict(id=ids[i], name=song_plan.names[i], action='fret', frets=list(f), strings=[x >= 0 for x in f])
               for i, f in enumerate(song_plan.fingerings)]
    game_song = dict(id=f'sloppy-{code.lower()}', name=label, capo=0, bpm=min(300, max(30, round(60e6/tempo))),
                     beats=min(16, max(1, beats)), tuning=list(SNOW_DAY.tuning), presets=presets+data,
                     sequence=[ids[i] for i in song_plan.sequence])
    return json.dumps(dict(version=3, songs=[game_song]), ensure_ascii=False, separators=(',', ':')), label


def _id(number):
    digits = '0123456789abcdefghijklmnopqrstuvwxyz'
    text = ''
    while True:
        number, rest = divmod(number, 36)
        text = digits[rest]+text
        if not number:
            return text
