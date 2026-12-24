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
gives the same song, and each result is kept on disk (cache.CACHE_ROOT). A moment may also
offer other notes at a price (easier_notes), so the steps take part in choosing them.
Arranged and planned at the score's own speed with the default key timing (SCORE_TIME), then
played at any (at_speed): changing the speed or the key timing keeps the song, and there is
nothing to import again.
song_arrangement() is the arrangement 曲谱模式 plays: each note knows its step
(Fingering.step). song_code() writes the plan as the game's version-3 song JSON
(export.snow_day_import_code), with the performance for other players (songcode).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json

import numpy as np

from .cache import CACHE_ROOT, save_cache
from .jobs import checkpoint
from .model import SNOW_DAY, Config
from .native import SOURCE, ints, plan_steps, reals, starts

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
RULES = (STEP, STRETCH, FRET, CUT, CLOSE, SPAN, REACH)        # as kernel.cpp takes them
# A song with somewhat too many shapes for the game (up to TRY times the limit) is planned
# again with a new one costing more, until it fits.
DEARER, TRY = (4, 16), 1.8
BEAM, CHOICES = 256, 100    # states kept per onset; ways to play one onset tried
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
    cost: int                # what the search found, steps and cut notes together

    @property
    def fits(self):
        return len(self.sequence) <= MAX_STEPS and len(self.fingerings) <= MAX_FINGERINGS

    def effort(self, missing=0):
        """Compares songs of one piece: one the game can hold first, then the cheaper one.
        missing: notes others play and this one does not, each as bad as one cut off by 2 s."""
        return not self.fits, self.cost+missing*2*CUT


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
    song_plan = (_given(arrangement, given) if given is not None else plan(arrangement, fixed, hand) if fixed else planned(arrangement))
    stats = dict(arrangement.stats, snow_song=dict(song_plan.stats, fits=song_plan.fits))
    if not song_plan.fits:
        return replace(arrangement, stats=stats, song_plan=song_plan)
    stats['cut_notes'] = engine_cut_notes(song_plan.strikes, arrangement.config)
    return replace(arrangement, strikes=song_plan.strikes, stats=stats, song_plan=song_plan)


# The timing a piece's song is made with: the score's own speed and the default keys.
SCORE_TIME = dict(speed=1., hold=Config.hold, gap=Config.gap, max_delay=Config.max_delay, repeat_interval=Config.repeat_interval)


def at_speed(arrangement, config):
    """An arrangement made with SCORE_TIME, played with the speed and key timing of config."""
    speed = config.speed
    strikes = [replace(s, time=(s.time-s.roll)/speed+s.roll/max(1., speed), intended=s.intended/speed, roll=s.roll/max(1., speed),
                       hold=config.hold) for s in arrangement.strikes]
    stats = dict(arrangement.stats, output_duration=max(arrangement.song.duration/speed, max((s.time+s.hold for s in strikes), default=0)))
    return replace(arrangement, config=config, strikes=strikes, stats=stats, song_plan=replace(arrangement.song_plan, strikes=strikes))


def plan(arrangement, fixed=None, hand=None):
    config, fixed = arrangement.config, fixed or {}
    strikes = _together(arrangement.strikes, config, fixed)
    groups = onsets(strikes)
    moments = [(time, [(0, [_sound(f.voice, fixed.get(f.voice.note.id, (-1,))[0], f.string) for _, f in items])]) for time, items in groups]
    cost, chosen = _search(moments, config, hand, SHAPE)
    song = _assemble(arrangement, strikes, groups, chosen, hand, cost)
    for times in DEARER:
        if not MAX_FINGERINGS < len(song.fingerings) <= TRY*MAX_FINGERINGS:
            break
        song = _assemble(arrangement, strikes, groups, _search(moments, config, hand, times*SHAPE)[1], hand, cost)
    return song


def planned(arrangement):
    """The arrangement's own song, planned once."""
    if arrangement.song_plan is None:
        arrangement.song_plan = plan(arrangement)
    return arrangement.song_plan


def easier_notes(arrangement, offers):
    """The notes of the arrangement, {note id: pitch}, some of them swapped for others with which
    the song takes fewer steps or cuts fewer notes; None where none are. offers(voices): the
    other notes a moment could have, as many: [(what they lose, in steps, [VoiceNote])]."""
    groups, moments, voices = onsets(_together(arrangement.strikes, arrangement.config, {})), [], []
    for time, items in groups:
        here = [f.voice for _, f in items]
        found = offers(here)
        voices.append([here]+[others for _, others in found])
        moments.append((time, [(0, [_sound(f.voice, -1, f.string) for _, f in items])]
                        + [(round(loss*STEP), [_sound(v, -1, -1) for v in others]) for loss, others in found]))
    _, chosen = _search(moments, arrangement.config, None, SHAPE)
    if not any(version for version, _, _ in chosen):
        return None
    return {v.note.id: v.pitch for versions, (version, _, _) in zip(voices, chosen) for v in versions[version]}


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


def _sound(voice, fixed, given):
    """A note as the search sees it. fixed: the string it must keep, or -1; given: the string the
    arrangement gave it (-1: none), for a chord that no strings of their own are left for."""
    return voice.pitch, voice.note.end, voice.weight, fixed, given


def _search(moments, config, hand, new_shape):
    """moments: [(time, versions)], a version (its loss, [_sound]). The least cost, and for each
    moment (version, whether it begins a new step, the string of each note). Calculated on the
    score's own time (kernel.cpp), and kept on disk."""
    if not moments:
        return 0, []
    game, tuning = config.game_profile, config.tuning
    moments = [(round(time*config.speed, 3), versions) for time, versions in moments]
    digest = hashlib.sha256(json.dumps([SOURCE, hand, tuning, game.frets, game.sound_length, RULES, new_shape, WIDTH, BEAM, CHOICES, moments]).encode())
    path = CACHE_ROOT/'songs'/(digest.hexdigest()+'.json')
    try:
        return json.loads(path.read_text(encoding='utf8'))
    except (OSError, ValueError):
        checkpoint()
    versions = [(time, v) for time, vs in moments for v in vs]
    notes = [note for _, (_, ns) in versions for note in ns]
    pitch, end, weight, fixed, given = zip(*notes)
    first = starts([ns for _, (_, ns) in versions])
    picked, new, strings = np.zeros(len(moments), np.int32), np.zeros(len(moments), np.int32), np.zeros(len(notes), np.int32)
    held = ints(hand) if hand else None
    cost = plan_steps(len(moments), reals([time for time, _ in moments]), starts([vs for _, vs in moments]), first, ints([loss for _, (loss, _) in versions]),
                      ints(pitch), reals([min(e, time+game.sound_length) for time, (_, ns) in versions for _, e, *_ in ns]), reals(weight), ints(fixed), ints(given),
                      ints(tuning), game.frets, held.ctypes.data if hand else None, ints(RULES), new_shape, WIDTH, BEAM, CHOICES, picked, new, strings)
    checkpoint()
    chosen, at = [], 0
    for (_, vs), version, begins in zip(moments, picked.tolist(), new.tolist()):
        chosen.append([version, bool(begins), strings[first[at+version]:first[at+version+1]].tolist()])
        at += len(vs)
    save_cache(path, lambda stream: json.dump([cost, chosen], stream))
    return cost, chosen


def _assemble(arrangement, played, groups, chosen, hand, cost):
    fingers, step_of, shapes, tuning = {}, {}, [], arrangement.config.tuning
    for (_, items), (_, new, strings) in zip(groups, chosen):
        if new:
            shapes.append([-1]*6)
        for (strike, finger), s in zip(items, strings):
            f = finger.voice.pitch-tuning[s]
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
    return _plan(arrangement, strikes, steps, fingerings, sequence, [name(f, tuning) for f in fingerings], cost)


def _plan(arrangement, strikes, steps, fingerings, sequence, names, cost=0):
    config, notes = arrangement.config, sum(len(s.notes) for s in strikes)
    moves = [abs(b-a) for a, b in zip(steps, steps[1:])]
    stats = dict(steps=len(sequence), fingerings=len(fingerings), notes=notes, changes=sum(m > 0 for m in moves),
                 keys=sum(moves)+notes, cut_notes=cut_notes(strikes, config),
                 cut_notes_general=cut_notes(arrangement.strikes, config))
    return SongPlan(strikes, steps, fingerings, sequence, names, stats, cost)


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
    def packed(shape):          # a byte for each string's fret + 1; and 255 for each string used
        return sum(f+1 << 8*s for s, f in enumerate(shape)), sum(255 << 8*s for s, f in enumerate(shape) if f >= 0)
    fingerings, held, index = [], [], {}
    for shape in sorted(set(shapes), key=lambda s: (-sum(f >= 0 for f in s), s)):
        frets, used = packed(shape)
        for i, (other, others) in enumerate(held):
            if not (frets ^ other) & used & others:
                joined = tuple(max(x, y) for x, y in zip(shape, fingerings[i]))
                if strain(joined, hand) <= min(strain(shape, hand), strain(fingerings[i], hand)):
                    fingerings[i], held[i] = joined, packed(joined)
                    index[shape] = i
                    break
        else:
            index[shape] = len(fingerings)
            fingerings.append(shape)
            held.append((frets, used))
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
