"""Snow Day (雪天): arranging and playing with the keys a model of the game understands.

SnowDay below follows the game's rules as they were measured: X / Z move one step of the
selected song (stopping at its ends): the fret song of 通用模式, or a piece's own song in
曲谱模式; a string key plays the current step's fret on its string, a key that is still
down ignores another press, a new note on a string ends the one before it, '.' silences
everything, and the game reports more than 50 key presses in a row each under 10 ms apart.
No key reaches a real game.
"""
from collections import Counter, defaultdict
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from dataclasses import replace

from guitar_player import snowsong
from guitar_player.arrange import arrange
from guitar_player.engine import CLOSE, arrange_once, layout_score, recommend
from guitar_player.export import reference_events, snow_day_import_code
from guitar_player.model import SNOW_DAY, Config
from guitar_player.playback import KeyboardDriver, Player
from guitar_player.prefs import Preferences
from guitar_player.visual import VisualScore, fret_positions
from tests.test_core import FakeKeyboard, note, song


class SnowDay:
    def __init__(self, step=11, song=None):
        # The selected song: frets of the six strings at each step, -1 unused. By default
        # the fret song of 通用模式, where step k holds every string at fret k.
        self.song = song or [(k,)*6 for k in range(SNOW_DAY.frets)]
        self.step = step                    # 0-based
        self.held = set()
        self.played = []                    # (time, string, pitch)
        self.muted = []
        self.last_down = None
        self.streak = self.longest = 0

    def feed(self, events):
        for action, key, t in events:
            if action == 'release':
                self.held.discard(key)
                continue
            if key in self.held:
                continue
            self.held.add(key)
            if self.last_down is not None and t-self.last_down < .01:
                self.streak += 1
            else:
                self.streak = 0
            self.longest = max(self.longest, self.streak)
            self.last_down = t
            if key == SNOW_DAY.next_key:
                self.step = min(len(self.song)-1, self.step+1)
            elif key == SNOW_DAY.previous_key:
                self.step = max(0, self.step-1)
            elif key == SNOW_DAY.mute_key:
                self.muted.append(t)
            else:
                string = SNOW_DAY.string_keys.index(key)
                fret = self.song[self.step][string]
                self.played.append((t, string, None if fret < 0 else SNOW_DAY.tuning[string]+fret))
        return self


def wide_piece(count=48, spacing=.06):
    # Jumps across the whole range, two-note chords, a long low note under it.
    notes = [note(0, 40, 0., count*spacing)]
    notes += [note(1+i, 45+(i*11) % 41, .02+i*spacing, spacing) for i in range(count)]
    notes += [note(100+i, 52+(i*5) % 20, .02+i*spacing, spacing) for i in range(0, count, 3)]
    return song(notes)


def beyond_piece():
    """Reaches past both ends of the guitar, so layouts at several octaves compete."""
    return song([replace(n, pitch=n.pitch+(7 if n.pitch > 60 else -7)) for n in wide_piece().notes])


def sent_notes(arrangement):
    return sorted((s.time, f.string, f.voice.pitch) for s in arrangement.strikes for f in s.notes)


def lateness(played, expected, start):
    """How late each played (string, pitch) sounds after its scheduled time."""
    due = defaultdict(list)
    for at, string, pitch in expected:
        due[string, pitch].append(at)
    return [t-start-due[string, pitch].pop(0) for t, string, pitch in played]


class PlayTests(unittest.TestCase):
    def wait_for(self, predicate, seconds=10):
        deadline = time.perf_counter()+seconds
        while not predicate() and time.perf_counter() < deadline:
            time.sleep(.002)
        self.assertTrue(predicate())

    def perform(self, arrangement, game_start=11, song=None, **options):
        backend = FakeKeyboard()
        player = Player(KeyboardDriver(backend), focus_check=lambda: True)
        before = time.perf_counter()
        player.play(arrangement, countdown=0, **options)
        self.wait_for(lambda: player.state.status == 'finished')
        self.assertFalse(backend.held)
        return SnowDay(game_start, song).feed(backend.events), before

    def test_every_note_sounds_its_pitch_from_any_starting_step(self):
        a = arrange(wide_piece(), Config(game='snow_day', mode='raw'))
        self.assertEqual(a.stats['played_notes'], a.stats['selected_notes'])
        self.assertGreater(max(f.fret for s in a.strikes for f in s.notes), 19)    # beyond Desert Bus's frets
        for start in (0, 22, 9):
            game, before = self.perform(a, start)
            self.assertEqual(Counter((s, p) for _, s, p in game.played), Counter((s, p) for _, s, p in sent_notes(a)))
            late = lateness(game.played, sent_notes(a), before)
            self.assertLess(max(late), .06)       # homing and moves cost milliseconds, not more

    def test_after_a_pause_the_position_is_found_again(self):
        a = arrange(wide_piece(60, .05), Config(game='snow_day', mode='raw'))
        backend = FakeKeyboard()
        player = Player(KeyboardDriver(backend), focus_check=lambda: True)
        player.play(a, countdown=0)
        self.wait_for(lambda: len([e for e in backend.events if e[1] in SNOW_DAY.string_keys]) > 30)
        player.pause_resume()
        self.wait_for(lambda: player.state.status == 'paused')
        paused_at = len(backend.events)
        # The user steps around in the game meanwhile.
        backend.events.append(('press', 'x', time.perf_counter()))
        backend.events.append(('release', 'x', time.perf_counter()))
        player.pause_resume()
        self.wait_for(lambda: player.state.status == 'finished')
        game = SnowDay(4).feed(backend.events)
        self.assertGreater(len(game.played), len(SnowDay(4).feed(backend.events[:paused_at]).played))
        # Every note heard, before and after the pause, is one the arrangement asked for.
        self.assertFalse(Counter((s, p) for _, s, p in game.played) - Counter((s, p) for _, s, p in sent_notes(a)))

    def test_long_runs_of_fast_presses_are_broken_up(self):
        # A dense passage with far jumps (these pitches have one string each: frets 0-2 and 20-22),
        # short key presses: 20-odd fret moves per note, notes 4 ms apart.
        notes = [note(i, (40, 86, 41, 85, 42, 84)[i % 6], .02+i*.004, .05) for i in range(160)]
        a = arrange(song(notes), Config(game='snow_day', mode='raw', max_delay=.25, hold=.005))
        game, _ = self.perform(a)
        self.assertLessEqual(game.longest, 50)
        self.assertGreater(len(game.played), 40)

    def test_stopping_mutes_only_into_roblox(self):
        a = arrange(wide_piece(), Config(game='snow_day', mode='raw'))
        for focused, muted in ((True, 1), (False, 0)):
            backend = FakeKeyboard()
            player = Player(KeyboardDriver(backend), focus_check=lambda: focused)
            player.play(a, countdown=0, focus_guard=False)
            self.wait_for(lambda: len(backend.events) > 10)
            player.stop()
            self.assertEqual(len([e for e in backend.events if e[:2] == ('press', '.')]), muted)
            self.assertFalse(backend.held)

    def test_desert_bus_sends_no_snow_day_keys(self):
        a = arrange(wide_piece(12), Config(mode='raw'))
        backend = FakeKeyboard()
        player = Player(KeyboardDriver(backend), focus_check=lambda: True)
        player.play(a, countdown=0)
        self.wait_for(lambda: player.state.status == 'finished')
        player.stop()
        self.assertNotIn('.', {k for _, k, _ in backend.events})


def song_steps(arrangement):
    """The frets of each step of the piece's song, as the game reads its code."""
    data = json.loads(snowsong.song_code(arrangement, arrangement.song_plan, 'Test')[0])['songs'][0]
    presets = {p['id']: p['frets'] for p in data['presets']}
    return [tuple(presets[i]) for i in data['sequence']]


class SongPlayTests(PlayTests):
    """曲谱模式: the player moves through the piece's own song with X / Z."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        cache = patch.object(snowsong, 'CACHE_ROOT', Path(folder.name))
        cache.start()
        self.addCleanup(cache.stop)

    def song_mode(self, piece, **config):
        a = arrange(piece, Config(game='snow_day', mode='raw', snow_song=True, **config))
        self.assertTrue(a.song_plan.fits)
        return a, song_steps(a)

    def test_every_note_sounds_from_any_step_the_game_is_at(self):
        a, steps = self.song_mode(wide_piece())
        self.assertGreater(len(steps), 5)
        self.assertTrue(all(f.step is not None for s in a.strikes for f in s.notes))
        for start in (0, len(steps)//2, len(steps)-1):
            game, before = self.perform(a, start, steps)
            self.assertEqual(Counter((s, p) for _, s, p in game.played), Counter((s, p) for _, s, p in sent_notes(a)))
            late = lateness(game.played, sent_notes(a), before)
            self.assertLess(max(late)-min(late), .06)       # finding the step delays the start, not single notes

    def test_a_long_song_finds_its_step_without_long_runs_of_fast_presses(self):
        a, steps = self.song_mode(strummed_piece(48), speed=4)
        self.assertGreater(len(steps), 45)
        start = next(s.time for s in a.strikes if s.notes[0].step == len(steps)-2)
        game, _ = self.perform(a, len(steps)-1, steps, start=start, end=start+.3)
        self.assertLessEqual(game.longest, 50)
        heard = [(s, p) for _, s, p in game.played]
        self.assertTrue(heard)
        self.assertEqual(heard, [(f.string, f.voice.pitch) for s in a.strikes if start <= s.time < start+.3
                                 for f in s.notes])

    def test_after_a_pause_the_step_is_found_again(self):
        a, steps = self.song_mode(wide_piece(60, .05))
        backend = FakeKeyboard()
        player = Player(KeyboardDriver(backend), focus_check=lambda: True)
        player.play(a, countdown=0)
        self.wait_for(lambda: len([e for e in backend.events if e[1] in SNOW_DAY.string_keys]) > 30)
        player.pause_resume()
        self.wait_for(lambda: player.state.status == 'paused')
        paused_at = len(backend.events)
        # The user steps around in the game meanwhile.
        for key in 'xxxz':
            backend.events.append(('press', key, time.perf_counter()))
            backend.events.append(('release', key, time.perf_counter()))
        player.pause_resume()
        self.wait_for(lambda: player.state.status == 'finished')
        game = SnowDay(3, steps).feed(backend.events)
        self.assertGreater(len(game.played), len(SnowDay(3, steps).feed(backend.events[:paused_at]).played))
        self.assertFalse(Counter((s, p) for _, s, p in game.played) - Counter((s, p) for _, s, p in sent_notes(a)))

    def test_speed_and_key_timing_keep_the_song(self):
        a, _ = self.song_mode(strummed_piece())
        for config in (dict(speed=1.5), dict(hold=.04, gap=.01)):
            b, _ = self.song_mode(strummed_piece(), **config)
            self.assertEqual(snowsong.song_code(a, a.song_plan, 'x'), snowsong.song_code(b, b.song_plan, 'x'))

    def test_only_snowday_song_mode_changes_the_arrangement(self):
        for game in ('desert_bus', 'snow_day'):
            plain = arrange(wide_piece(), Config(game=game, mode='raw'))
            self.assertIsNone(plain.song_plan)
            self.assertFalse([f for s in plain.strikes for f in s.notes if f.step is not None])
        other = arrange(wide_piece(), Config(game='desert_bus', mode='raw', snow_song=True))
        self.assertEqual(other.strikes, arrange(wide_piece(), Config(game='desert_bus', mode='raw')).strikes)

    def test_a_piece_too_large_for_one_song_keeps_the_general_mode(self):
        with patch.object(snowsong, 'MAX_STEPS', 2):
            a = arrange(wide_piece(), Config(game='snow_day', mode='raw', snow_song=True))
            self.assertFalse(a.song_plan.fits)
        self.assertFalse(a.stats['snow_song']['fits'])
        self.assertEqual(a.strikes, arrange(wide_piece(), Config(game='snow_day', mode='raw')).strikes)
        game, _ = self.perform(a, 7)
        self.assertEqual(Counter((s, p) for _, s, p in game.played), Counter((s, p) for _, s, p in sent_notes(a)))


class ArrangeTests(unittest.TestCase):
    def test_range_and_frets(self):
        config = Config(game='snow_day')
        self.assertEqual(config.tuning, (40, 45, 50, 55, 59, 64))
        self.assertEqual(config.bounds, (40, 86))
        self.assertEqual(Config().bounds, (41, 84))
        a = arrange(song([note(0, 40), note(1, 86, .5)]), replace(config, mode='raw'))
        self.assertEqual(sorted((f.string, f.fret) for s in a.strikes for f in s.notes), [(0, 0), (5, 22)])

    def test_strings_keep_ringing_notes(self):
        # A long bass note and a melody it could share a string with.
        notes = [note(0, 50, 0., 4.)] + [note(1+i, 52+i % 3, .1+i*.3, .3) for i in range(12)]
        a = arrange(song(notes), Config(game='snow_day', mode='raw'))
        bass = next(f.string for s in a.strikes for f in s.notes if f.voice.note.id == 0)
        self.assertFalse([f for s in a.strikes for f in s.notes if f.string == bass and f.voice.note.id])
        self.assertEqual(a.stats['cut_notes'], 0)

    def test_a_crowded_string_cuts_and_says_so(self):
        # Seven long notes at once: six strings, so one note cuts another.
        notes = [note(i, p, 0., 2.) for i, p in enumerate((40, 47, 52, 57, 62, 67, 72))]
        a = arrange(song(notes), Config(game='snow_day', mode='raw'))
        self.assertEqual(a.stats['played_notes'], 7)
        self.assertEqual(a.stats['cut_notes'], 1)

    def test_listening_ends_a_note_when_its_string_plays_again(self):
        notes = [note(0, 50, 0., 2.), note(1, 50+5, .5, 1.)]
        for game, ends in (('desert_bus', 2.), ('snow_day', .6)):
            a = arrange(song(notes), Config(game=game, mode='raw', tuning_offset=0))
            strings = {f.voice.note.id: f.string for s in a.strikes for f in s.notes}
            if game == 'snow_day':
                # Put both notes on one string to see the cut.
                a.strikes[1] = replace(a.strikes[1], notes=(replace(a.strikes[1].notes[0], string=strings[0]),))
            first_off = next(t for t, _, m in reference_events(a) if m.type == 'note_off' and m.note == 50)
            self.assertAlmostEqual(first_off, ends if game == 'snow_day' else min(2., 3.), places=3)


class ViewDataTests(unittest.TestCase):
    """What the Snowday views draw: how long each note really sounds, and the fret the
    strings are held at."""

    def test_cut_short_notes_match_the_count(self):
        notes = [note(i, p, 0., 2.) for i, p in enumerate((40, 47, 52, 57, 62, 67, 72))]
        a = arrange(song(notes), Config(game='snow_day', mode='raw'))
        score = VisualScore.from_arrangement(a)
        cut = [n for n in score.notes if n.cut is not None]
        self.assertEqual(len(cut), a.stats['cut_notes'])
        (n,) = cut
        later = min(m.start for m in score.notes if m.lane == n.lane and m.start > n.start-1e-9 and m is not n)
        self.assertAlmostEqual(n.end, max(later, n.start+.001))
        self.assertAlmostEqual(n.cut, 2.)
        self.assertTrue(all(m.end-m.start <= SNOW_DAY.sound_length+1e-9 for m in score.notes))

    def test_desert_bus_notes_are_never_marked_cut(self):
        notes = [note(i, p, 0., 2.) for i, p in enumerate((41, 47, 52, 57, 62, 67, 72))]
        a = arrange(song(notes), Config(mode='raw'))
        self.assertFalse([n for n in VisualScore.from_arrangement(a).notes if n.cut is not None])

    def test_fret_positions_start_at_zero_and_keep_where_a_chord_ends(self):
        a = arrange(wide_piece(), Config(game='snow_day'))
        moves = fret_positions(a)
        self.assertEqual(moves[0], (0., 0))
        times = [t for t, _ in moves]
        self.assertEqual(times, sorted(set(times)))
        self.assertTrue(all(f1 != f2 for (_, f1), (_, f2) in zip(moves, moves[1:])))
        self.assertEqual(moves[-1][1], a.strikes[-1].notes[-1].fret)
        self.assertEqual(fret_positions(None), [(0., 0)])


def strummed_piece(bars=8):
    """A chord progression played as guitar arpeggios with a melody on top: what a
    guitarist would hold as one shape per bar."""
    chords = ((40, 47, 52, 55, 59, 64), (45, 52, 57, 60, 64), (43, 47, 50, 55, 59, 67), (48, 52, 55, 60, 64))
    notes, k = [], 0
    for bar in range(bars):
        chord = chords[bar % len(chords)]
        for i, pitch in enumerate(chord+chord[-2::-1]):
            notes.append(note(k, pitch, bar*2.4+i*.2, .6))
            k += 1
    return song(notes)


HAND = (0,)*6        # the frets of a hand's open strings, without a capo


def play_song_code(code, plan):
    """The game's side of 曲谱模式: X moves one step, a string key plays the current
    step's fret on that string. Returns the pitch each note sounds at, in order."""
    data = json.loads(code)['songs'][0]
    presets = {p['id']: p for p in data['presets']}
    steps = [presets[i] for i in data['sequence']]
    step, played = 0, []
    for strike, target in zip(plan.strikes, plan.steps):
        step = target
        for finger in strike.notes:
            fret = steps[step]['frets'][finger.string]
            played.append(None if fret < 0 else data['tuning'][finger.string]+fret)
    return played


class SongModeTests(unittest.TestCase):
    """曲谱模式: a fingering per piece, written as the piece's own song of the game."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        cache = patch.object(snowsong, 'CACHE_ROOT', Path(folder.name))
        cache.start()
        self.addCleanup(cache.stop)

    def plan(self, piece, **config):
        a = arrange(piece, Config(game='snow_day', arranger='legacy', **config))
        return a, snowsong.plan(a)

    def test_every_note_sounds_from_its_step(self):
        for piece, mode in ((strummed_piece(), 'raw'), (wide_piece(), 'auto')):
            a, plan = self.plan(piece, mode=mode)
            code, _ = snowsong.song_code(a, plan, 'Test')
            self.assertEqual(play_song_code(code, plan), [f.voice.pitch for s in a.strikes for f in s.notes])
            self.assertEqual(plan.steps, sorted(plan.steps))
            self.assertEqual([len(s.notes) for s in plan.strikes], [len(s.notes) for s in a.strikes])
            self.assertFalse([1 for x, y in zip(plan.sequence, plan.sequence[1:]) if x == y])

    def test_a_guitar_piece_needs_one_shape_per_chord(self):
        a, plan = self.plan(strummed_piece(), mode='raw')
        self.assertLessEqual(plan.stats['steps'], 8)
        self.assertLessEqual(plan.stats['fingerings'], 4)
        for fingering in plan.fingerings:
            self.assertEqual(snowsong.strain(fingering, (0,)*6), 0, fingering)
        self.assertLessEqual(plan.stats['cut_notes'], plan.stats['cut_notes_general'])
        self.assertFalse([n for n in plan.names if '-' in n], plan.names)      # every shape is a chord

    def test_the_code_fits_the_game(self):
        """Limits of the game's version-3 library (GuitarData.Validate)."""
        a, plan = self.plan(wide_piece())
        code, label = snowsong.song_code(a, plan, 'A title that is quite long'*4)
        data = json.loads(code)
        self.assertEqual(data['version'], 3)
        (s,) = data['songs']
        self.assertEqual(s['name'], label)
        self.assertTrue(1 <= len(s['id'].encode()) <= 100 and 1 <= len(s['name'].encode()) <= 240)
        self.assertTrue(30 <= s['bpm'] <= 300 and 1 <= s['beats'] <= 16 and s['capo'] == 0)
        self.assertTrue(1 <= len(s['presets']) <= snowsong.MAX_FINGERINGS and 1 <= len(s['sequence']) <= snowsong.MAX_STEPS)
        ids = [p['id'] for p in s['presets']]
        self.assertEqual(len(set(ids)), len(ids))
        self.assertTrue(set(s['sequence']) <= set(ids))
        for p in s['presets']:
            self.assertTrue(1 <= len(p['name'].encode()) <= 240)
            self.assertEqual(len(p['frets']), 6)
            self.assertTrue(all(-1 <= f <= 22 for f in p['frets']))
            self.assertEqual(p['strings'], [f >= 0 for f in p['frets']])

    def test_the_same_arrangement_gives_the_same_song(self):
        a, plan = self.plan(wide_piece())
        with tempfile.TemporaryDirectory() as folder, patch.object(snowsong, 'CACHE_ROOT', Path(folder)):
            again = snowsong.plan(a)
        self.assertEqual(snowsong.song_code(a, plan, 'x'), snowsong.song_code(a, again, 'x'))

    def test_a_planned_arrangement_is_read_back(self):
        a, plan = self.plan(strummed_piece())
        with patch.object(snowsong, 'plan_steps', side_effect=AssertionError('searched again')):
            again = snowsong.plan(a)
        self.assertEqual(snowsong.song_code(a, plan, 'x'), snowsong.song_code(a, again, 'x'))

    def test_other_notes_are_taken_where_they_save_steps(self):
        # Six strings struck open, then the same with the top string at fret 1, again and again.
        chord = (40, 45, 50, 55, 59)
        a = arrange(song([note(i*6+j, p, i*.5) for i in range(8) for j, p in enumerate((*chord, 64+i % 2))]), Config(game='snow_day', mode='raw'))

        def offers(loss):
            return lambda voices: [(loss, [replace(v, pitch=64) if v.pitch == 65 else v for v in voices])] if any(v.pitch == 65 for v in voices) else []
        pitches = snowsong.easier_notes(a, offers(.5))
        self.assertEqual(sorted(pitches), list(range(48)))
        self.assertNotIn(65, pitches.values())
        self.assertIsNone(snowsong.easier_notes(a, offers(30.)))             # two steps are not worth that much
        self.assertIsNone(snowsong.easier_notes(a, lambda voices: []))

    def test_the_song_decides_between_close_layouts(self):
        """Never much less of the score, never a harder song than the plain choice, missing notes counted."""
        config = Config(game='snow_day', arranger='joint')
        piece = beyond_piece()
        plain, with_song = arrange(piece, config), arrange(piece, replace(config, snow_song=True))
        self.assertGreater(len(plain.stats['recommendation']['scores']), 2)
        missing = max(0, plain.stats['played_notes']-with_song.stats['played_notes'])
        self.assertLessEqual(with_song.song_plan.effort(missing), snowsong.plan(plain).effort())
        self.assertGreaterEqual(layout_score(with_song.stats), layout_score(plain.stats)-2*CLOSE)
        self.assertEqual(with_song.stats['global_octave'], plain.stats['global_octave'])

    def test_fewer_steps_never_move_the_whole_piece_an_octave(self):
        piece, config = beyond_piece(), Config(game='snow_day', arranger='joint', snow_song=True)
        octave = recommend(piece, replace(config, snow_song=False)).stats['global_octave']
        seen = []

        def planned(a):             # songs at another octave look easier
            seen.append(a.stats['global_octave'])
            return SimpleNamespace(effort=lambda missing=0: -abs(a.stats['global_octave']-octave))
        with patch.object(snowsong, 'planned', planned), patch('guitar_player.engine.CLOSE', 1000.), patch('guitar_player.engine.easier', lambda best, *_: best):
            chosen = recommend(piece, config)
        compared = chosen.stats['recommendation']
        self.assertTrue(any(k.startswith('baseline:') and int(k.split(':')[1]) != octave for k in compared['scores'].keys()-compared['excluded'].keys()))
        self.assertEqual((set(seen), chosen.stats['global_octave']), ({octave}, octave))

    def test_guitar_style_offers_as_many_other_notes_with_the_same_melody(self):
        piece, found = wide_piece(), {}
        a = arrange_once(piece, Config(game='snow_day', snow_song=True, mode='guitar', melody_source=piece.sources[0].id), 0, swaps=found)
        played = {f.voice.note.id: f.voice for s in a.strikes for f in s.notes}
        self.assertTrue(any(found.values()))
        for ids, others in found.items():
            melody = {(i, played[i].pitch) for i in ids if i in played and played[i].role == 'melody'}
            for loss, voices in others:
                self.assertGreaterEqual(loss, 0)
                self.assertEqual(len(voices), len(ids))
                self.assertLessEqual(melody, {(v.note.id, v.pitch) for v in voices})

    def test_fingering_names(self):
        tuning = SNOW_DAY.tuning
        self.assertEqual(snowsong.name((0, 2, 2, 1, 0, 0), tuning), 'E')
        self.assertEqual(snowsong.name((-1, 0, 2, 2, 1, 0), tuning), 'Am')
        self.assertEqual(snowsong.name((3, 2, 0, 0, 0, 3), tuning), 'G')
        self.assertEqual(snowsong.name((-1, -1, 0, 2, 3, 2), tuning), 'D')
        self.assertEqual(snowsong.name((2, -1, 0, 2, 3, 2), tuning), 'D/F#')
        self.assertEqual(snowsong.name((-1, -1, -1, -1, 5, -1), tuning), 'x-x-x-x-5-x')

    def test_a_step_that_fits_a_larger_fingering_shares_it(self):
        fingerings, sequence = snowsong.merge([(3, 2, 0, 0, 0, 3), (3, -1, -1, -1, -1, 3), (-1, 0, 2, 2, 1, 0)], HAND)
        self.assertEqual(len(fingerings), 2)
        self.assertEqual(sequence[0], sequence[1])

    def test_shapes_on_different_strings_share_a_fingering_a_hand_can_hold(self):
        fingerings, sequence = snowsong.merge([(3, -1, -1, -1, -1, 3), (-1, 2, 0, -1, -1, -1)], HAND)
        self.assertEqual(fingerings, [(3, 2, 0, -1, -1, 3)])
        self.assertEqual(sequence, [0, 0])
        # together they would span five frets: kept apart
        apart = [(5, -1, -1, -1, -1, -1), (-1, -1, -1, -1, -1, 1)]
        self.assertEqual(len(snowsong.merge(apart, HAND)[0]), 2)
        self.assertEqual(snowsong.merge(apart)[0], [(5, -1, -1, -1, -1, 1)])      # no hand holds the game's steps
        # five fingers: kept apart
        fingerings, _ = snowsong.merge([(1, 3, 3, -1, -1, -1), (-1, -1, -1, 2, 3, -1)], HAND)
        self.assertEqual(len(fingerings), 2)
        self.assertEqual(snowsong.strain((1, 3, 3, 2, 3, -1), HAND), 1)
        # With a capo at 2, fret 2 is an open string; an unused string never counts.
        self.assertEqual(snowsong.strain((2, 9, 2, 2, 2, 2), (2,)*6), 0)
        self.assertEqual(snowsong.strain((-1, 9, -1, 6, -1, -1), (-2, 0, 0, 0, 0, 0)), 0)

    def test_going_back_to_a_step_instead_of_repeating_it(self):
        # Four chords round and round: four steps, back three at the end of each round.
        song, places = snowsong.fold([0, 1, 2, 3]*6)
        self.assertEqual((len(song), [song[p] for p in places]), (4, [0, 1, 2, 3]*6))
        # A turn between two of them needs no extra key.
        song, places = snowsong.fold([0, 1, 0, 1, 2, 1, 2])
        self.assertEqual((song, places), ([0, 1, 2], [0, 1, 0, 1, 2, 1, 2]))
        for sequence in ([5], [0, 1, 2, 3, 4, 5, 6, 0, 1, 2], [3, 1, 4, 1, 5, 9, 2, 6, 5, 3, 5]):
            song, places = snowsong.fold(sequence)
            self.assertEqual([song[p] for p in places], sequence)
            self.assertLessEqual(max([abs(b-a) for a, b in zip(places, places[1:])], default=0), snowsong.JUMP)
            self.assertLessEqual(len(song), len(sequence))

    def test_a_chord_is_played_together(self):
        # The general mode may press one note late, on a string another note uses.
        a = arrange(wide_piece(), Config(game='snow_day', mode='raw'))
        late = [replace(s, time=s.time+.025) if k % 5 == 0 else s for k, s in enumerate(a.strikes)]
        plan = snowsong.plan(replace(a, strikes=late))
        self.assertTrue(all(abs(s.time-s.intended) < .0021 for s in plan.strikes))


class ImportCodeTests(unittest.TestCase):
    def test_the_fret_song_fits_the_game(self):
        """Limits of the game's version-3 library (GuitarData.Validate)."""
        code = snow_day_import_code()
        self.assertLess(len(code.encode()), 290_000)
        data = json.loads(code)
        self.assertEqual(data['version'], 3)
        (s,) = data['songs']
        self.assertTrue(1 <= len(s['id'].encode()) <= 100 and 1 <= len(s['name'].encode()) <= 240)
        self.assertEqual((s['capo'], s['tuning']), (0, [40, 45, 50, 55, 59, 64]))
        self.assertTrue(30 <= s['bpm'] <= 300 and 1 <= s['beats'] <= 16)
        self.assertTrue(1 <= len(s['presets']) <= 200 and 1 <= len(s['sequence']) <= 1024)
        ids = [p['id'] for p in s['presets']]
        self.assertEqual(len(set(ids)), len(ids))
        self.assertEqual(s['sequence'], ids)
        for k, p in enumerate(s['presets']):
            self.assertEqual((p['action'], p['frets'], p['strings']), ('fret', [k]*6, [True]*6))
        self.assertEqual(len(s['presets']), SNOW_DAY.frets)


class PreferenceTests(unittest.TestCase):
    def test_calibration_saved_before_games_keeps_its_pitch(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            prefs = Preferences(Path(folder)/'prefs.json')
            prefs._write({'old': {'mode': 'auto', 'tuning_offset': 1}, 'older': {'mode': 'auto', 'tuning_offset': 3},
                          'new': {'mode': 'auto', 'tuning_offset': 1, 'game': 'desert_bus'}})
            self.assertEqual(prefs.get('old').tuning, Config().tuning)
            self.assertEqual(prefs.get('older').tuning_offset, 2)
            self.assertEqual(prefs.get('new').tuning_offset, 1)
            prefs.save('again', Config(game='snow_day'))
            self.assertEqual(prefs.get('again').game, 'snow_day')


if __name__ == '__main__':
    unittest.main()
