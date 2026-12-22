"""Guitar tabs from MusicXML and MIDI: a guitar written twice (notation and tab) read once,
X's (muted strums) on Snow Day's slap key, rolled chords, and 原样演奏 with the tab's own
strings and frets. No key reaches a real game."""
from pathlib import Path
import re
import tempfile
import unittest

import mido
import numpy as np

from guitar_player.arrange import arrange
from guitar_player.engine import ROLL
from guitar_player.export import reference_events, slap_events
from guitar_player.midi import read_song
from guitar_player.model import TUNING, Config
from guitar_player.playback import KeyboardDriver, Player, elevated
from guitar_player.sample_preview import Knocks
from guitar_player.visual import VisualScore
from tests.test_core import FakeKeyboard

STEP = ('C', 'C', 'D', 'D', 'E', 'F', 'F', 'G', 'G', 'A', 'A', 'B')
TUNED = '<staff-details{0}><staff-lines>6</staff-lines>'+''.join(
    f'<staff-tuning line="{i+1}"><tuning-step>{s}</tuning-step><tuning-octave>{o}</tuning-octave></staff-tuning>'
    for i, (s, o) in enumerate((('E', 2), ('A', 2), ('D', 3), ('G', 3), ('B', 3), ('E', 4))))+'</staff-details>'


def note(where, beats, chord=False, staff=None, tab=True, x=False, roll='', voice=1):
    """where: (string low E 0, fret)."""
    string, fret = where
    pitch = TUNING[string]+fret
    alter = '<alter>1</alter>' if pitch % 12 in (1, 3, 6, 8, 10) else ''
    technical = f'<technical><fret>{fret}</fret><string>{6-string}</string></technical>' if tab else ''
    arpeggiate = f'<arpeggiate{roll}/>' if roll is not None and roll != '' else ''
    return (f'<note>{"<chord/>" if chord else ""}<pitch><step>{STEP[pitch % 12]}</step>{alter}<octave>{pitch//12-1}</octave></pitch>'
            f'<duration>{int(beats*4)}</duration><voice>{voice}</voice>{"<notehead>x</notehead>" if x else ""}'
            f'{f"<staff>{staff}</staff>" if staff else ""}<notations>{technical}{arpeggiate}</notations></note>')


def chord(places, beats, **marks):
    return ''.join(note(p, beats, chord=k > 0, **marks) for k, p in enumerate(places))


def score(*parts):
    """parts: the measures' XML (4/4, quarter = 120) of each part."""
    names = ''.join(f'<score-part id="P{i}"><part-name>Guitar {i}</part-name></score-part>' for i in range(len(parts)))
    body = ''.join(f'<part id="P{i}">'+''.join(f'<measure number="{k+1}">{m}</measure>' for k, m in enumerate(measures))+'</part>'
                   for i, measures in enumerate(parts))
    return f'<score-partwise version="3.1"><part-list>{names}</part-list>{body}</score-partwise>'


def head(clefs='', tuned=''):
    return (f'<attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time>{clefs}{tuned}'
            '</attributes><direction><sound tempo="120"/></direction>')


TAB_HEAD = head('<clef><sign>TAB</sign></clef>')
C_SHAPE = [(1, 3), (2, 2), (3, 0), (4, 1)]


class TabTests(unittest.TestCase):
    def read(self, text):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder/'tab.musicxml'
        path.write_text(text, encoding='utf-8')
        return read_song(path)

    def places(self, a):
        return {(round(s.time, 3), f.string, f.fret) for s in a.strikes for f in s.notes}

    def test_a_tab_staff_under_a_g_clef_is_not_read_twice(self):
        # As MuseScore writes a linked tab staff: only its tuning tells what it is.
        music = [(1, 3), (4, 1), (3, 5), (5, 0)]
        both = head('<staves>2</staves><clef number="1"><sign>G</sign></clef><clef number="2"><sign>G</sign></clef>',
                    TUNED.format(' number="2"'))
        song = self.read(score([both+''.join(note(p, 1, staff=1, tab=False) for p in music)
                                + '<backup><duration>16</duration></backup>'+''.join(note(p, .5, staff=2) + '<forward><duration>2</duration></forward>'
                                                                                     for p in music)]))
        self.assertEqual([s.count for s in song.sources], [4])
        self.assertEqual([round(n.duration, 3) for n in song.notes], [.5]*4)       # the notation's lengths
        self.assertEqual([song.tab[n.id] for n in song.notes], music)              # the tab's strings

    def test_a_tab_staff_written_an_octave_low_keeps_its_strings(self):
        # As Guitar Pro exports it: only the string and fret tell the pitch.
        music = [(1, 3), (4, 1), (3, 5), (5, 0)]
        low = lambda text: re.sub(r'<octave>(\d)</octave>', lambda m: f'<octave>{int(m[1])-1}</octave>', text)
        staves = '<staves>2</staves><clef number="1"><sign>G</sign></clef><clef number="2"><sign>TAB</sign></clef>'
        for capo in (0, 2):
            tuned = TUNED.format(' number="2"').replace('</staff-details>', f'<capo>{capo}</capo></staff-details>')
            sounding = ''.join(note((s, f+capo), 1, staff=1, tab=False) for s, f in music)
            song = self.read(score([head(staves, tuned)+sounding+'<backup><duration>16</duration></backup>'
                                    + low(''.join(note(p, 1, staff=2) for p in music))]))
            self.assertEqual([n.pitch for n in song.notes], [TUNING[s]+f+capo for s, f in music])
            # A capo is counted into the frets: nothing to set in the game.
            self.assertEqual([song.tab[n.id] for n in song.notes], [(s, f+capo) for s, f in music])
            self.assertEqual(song.tab_open, {'0:0': (capo,)*6})

    def test_a_tab_in_a_part_of_its_own_is_not_read_twice(self):
        music = [(1, 3), (4, 1), (3, 5), (5, 0)]
        song = self.read(score([head()+''.join(note(p, 1, tab=False) for p in music)],
                               [TAB_HEAD+''.join(note(p, 1) for p in music)]))
        self.assertEqual([s.count for s in song.sources], [4])
        self.assertEqual(sorted(song.tab.values()), sorted(music))
        # Another guitar's tab stays a track of its own.
        song = self.read(score([head()+''.join(note(p, 1, tab=False) for p in music)],
                               [TAB_HEAD+''.join(note((0, k), 1) for k in range(4))]))
        self.assertEqual([s.count for s in song.sources], [4, 4])

    def test_another_tuning_becomes_frets_of_the_games_own(self):
        # The sixth string down to D: its frets 5 and 7 are the game's 3 and 5, its open D is too low.
        low = TUNED.format('').replace('<tuning-step>E</tuning-step><tuning-octave>2', '<tuning-step>D</tuning-step><tuning-octave>2')
        music = [(0, 5), (0, 7), (1, 2), (0, 0)]
        song = self.read(score([head('<clef><sign>TAB</sign></clef>', low)+''.join(note(p, 1) for p in music)]))
        self.assertEqual([n.pitch for n in song.notes], [43, 45, 47, 38])
        self.assertEqual([song.tab.get(n.id) for n in song.notes], [(0, 3), (0, 5), (1, 2), None])
        a = arrange(song, Config(mode='raw', game='snow_day', snow_song=True))
        self.assertEqual(a.stats['drop_reasons'], {'range': 1})
        self.assertEqual({(f.string, f.fret) for s in a.strikes for f in s.notes}, {(0, 3), (0, 5), (1, 2)})

    def test_a_loop_of_shapes_goes_back_to_its_steps(self):
        # Tabs come back to the same shapes; the program's own arrangements only go forward.
        bar = ''.join(chord([(1, f), (2, f+2)], 1) for f in (3, 5, 7, 8))
        song = self.read(score([TAB_HEAD+bar]+[bar]*7))
        a = arrange(song, Config(mode='raw', game='snow_day', snow_song=True))
        self.assertEqual((a.stats['snow_song']['steps'], a.stats['snow_song']['changes']), (4, 31))
        steps = [f.step for s in a.strikes for f in s.notes]
        self.assertEqual((min(steps), max(steps)), (0, 3))
        self.assertTrue(all(abs(y-x) <= 3 for x, y in zip(steps, steps[1:])))

    def test_a_tab_no_hand_could_play_leaves_the_strings_to_the_program(self):
        wide = [(0, 1), (2, 12), (4, 19)]
        song = self.read(score([TAB_HEAD+''.join(chord([(s, f+k % 2) for s, f in wide], 1) for k in range(4))]))
        self.assertFalse(arrange(song, Config(mode='raw', game='snow_day')).stats['tab_fingering'])

    def test_as_written_keeps_the_tab_on_snow_day_only(self):
        # The same E twice, on the open first string and high on the second: a program would not.
        music = [(5, 0), (4, 5), (3, 9), (2, 14)]
        song = self.read(score([TAB_HEAD+''.join(note(p, 1) for p in music)]))
        for snow_song in (False, True):
            a = arrange(song, Config(mode='raw', game='snow_day', snow_song=snow_song))
            self.assertEqual(self.places(a), {(k*.5, s, f) for k, (s, f) in enumerate(music)})
            self.assertTrue(a.stats['tab_fingering'])
        for config in (Config(mode='raw'), Config(mode='guitar', game='snow_day', arranger='legacy')):
            a = arrange(song, config)
            self.assertFalse(a.stats.get('tab_fingering'))
        self.assertEqual({f.voice.pitch for s in arrange(song, Config(mode='raw')).strikes for f in s.notes}, {64})

    def test_two_guitars_leave_the_strings_to_the_program(self):
        song = self.read(score([TAB_HEAD+note((4, 5), 4)], [TAB_HEAD+note((4, 1), 4)]))
        a = arrange(song, Config(mode='raw', game='snow_day'))
        self.assertFalse(a.stats['tab_fingering'])
        self.assertEqual(len(self.places(a)), 2)
        alone = arrange(song, Config(mode='raw', game='snow_day', sources=(song.sources[0].id,)))
        self.assertEqual(self.places(alone), {(0., 4, 5)})

    def test_rolled_chords_go_one_string_at_a_time(self):
        for roll, order in ((' ', 1), (' direction="down"', -1)):
            song = self.read(score([TAB_HEAD+chord(C_SHAPE, 2, roll=roll)+note((5, 0), 2)]))
            self.assertEqual(len(song.rolled), 4)
            for game in ('desert_bus', 'snow_day'):
                a = arrange(song, Config(mode='raw', game=game, snow_song=game == 'snow_day', end_guard=False))
                rolled = [(s.time, f.voice.pitch) for s in a.strikes for f in s.notes][:4]
                np.testing.assert_allclose([t for t, _ in rolled], [k*ROLL for k in range(4)], atol=1e-9)
                self.assertEqual([p for _, p in rolled], sorted((p for _, p in rolled), reverse=order < 0))
                self.assertEqual(a.stats['mean_delay_ms'], 0)
            # One hand shape, not one for each string.
            self.assertEqual(len({f.step for s in a.strikes for f in s.notes if s.time < .5}), 1)

    def test_a_roll_ends_before_the_next_note(self):
        song = self.read(score([TAB_HEAD+chord(C_SHAPE, .25, roll=' ')+note((4, 3), 3.75)]))
        a = arrange(song, Config(mode='raw', game='snow_day', speed=2.))        # 62.5 ms to the next note
        times = [s.time for s in a.strikes]
        self.assertLessEqual(times[-2], times[-1]-a.config.hold+1e-9)

    def x_piece(self):
        """C chord a beat long, an X, then a long note with an X inside it."""
        dead = [(s, 0) for s in range(1, 5)]
        return self.read(score([TAB_HEAD+chord(C_SHAPE, 1)+chord(dead, 1, x=True)+note((1, 3), 2)
                                + '<backup><duration>4</duration></backup>'+chord(dead, 1, x=True, voice=2)]))

    def test_x_noteheads_are_not_notes(self):
        song = self.x_piece()
        self.assertEqual((len(song.notes), len(song.x_notes)), (5, 8))
        a = arrange(song, Config(mode='raw'))
        self.assertEqual((a.slaps, a.stats['x_notes']), ([], dict(moments=2, played=0)))
        self.assertTrue(all(not c.played for c in VisualScore.from_arrangement(a).crosses))

    def test_x_noteheads_press_the_slap_key(self):
        a = arrange(self.x_piece(), Config(mode='raw', game='snow_day'))
        self.assertEqual(a.slaps, [.5])                        # the other X would cut the long note
        self.assertEqual(a.stats['x_notes'], dict(moments=2, played=1))
        crosses = VisualScore.from_arrangement(a).crosses
        self.assertEqual([(c.start, c.string, c.played) for c in crosses[:4]], [(.5, s, True) for s in range(1, 5)])
        self.assertFalse(any(c.played for c in crosses[4:]))
        self.assertEqual([(t, m.channel) for t, _, m in slap_events(a) if m.type == 'note_on'], [(.5, 9)])
        self.assertEqual(len(slap_events(a, original=True)), 4)         # the score's two, on and off
        self.assertFalse(any(m.channel == 9 for _, _, m in reference_events(a)))

    def test_the_slap_comes_before_the_notes_of_its_moment(self):
        dead = [(s, 0) for s in range(4)]
        song = self.read(score([TAB_HEAD+note((0, 3), 1)+chord(dead, 1, x=True)+note((5, 7), 2, voice=1)
                                + '<backup><duration>12</duration></backup>'+note((5, 5), 1, voice=2)]))
        a = arrange(song, Config(mode='raw', game='snow_day', snow_song=True))
        keys = FakeKeyboard()
        player = Player(KeyboardDriver(keys), focus_check=lambda: True)
        player.play(a, countdown=0)
        player.thread.join(5)
        pressed = [key for action, key, _ in keys.events if action == 'press']
        self.assertEqual(player.state.status, 'finished')
        self.assertEqual(pressed.count(','), 1)
        after = pressed[pressed.index(',')+1:]
        self.assertEqual([k for k in after if k not in 'zx'], ["'", "'"])         # fret 5 with the X, then fret 7
        self.assertEqual([k for k in pressed[:pressed.index(',')] if k not in 'zx'], ['h'])

    def midi(self, program):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        midi = mido.MidiFile(ticks_per_beat=480)
        track = mido.MidiTrack([mido.Message('program_change', program=program)])
        midi.tracks.append(track)
        for pitches, ticks in (((48, 52, 55), 480), ((45, 50, 55), 40), ((64,), 40)):
            for p in pitches:
                track.append(mido.Message('note_on', note=p, velocity=80))
            for k, p in enumerate(pitches):
                track.append(mido.Message('note_off', note=p, time=ticks if k == 0 else 0))
        midi.save(folder/'a.mid')
        return read_song(folder/'a.mid')

    def test_x_in_a_midi_tab(self):
        song = self.midi(program=25)
        self.assertEqual([n.pitch for n in song.x_notes], [45, 50, 55])     # a lone short note stays a note
        self.assertEqual(len(song.notes), 4)
        self.assertEqual(self.midi(program=0).x_notes, [])                  # a piano has none

    def test_listening_adds_knocks(self):
        class Silence:
            def block(self, begin, frames):
                return np.zeros((frames, 2), np.float32)
        knocks = Knocks(Silence(), [.1, .5], .04)
        rate = 44100
        audio = knocks.block(0, rate)
        parts = np.concatenate([knocks.block(k, 1000) for k in range(0, rate, 1000)])[:rate]
        np.testing.assert_allclose(audio, parts)
        self.assertEqual(float(np.abs(audio[:int(.1*rate)]).max()), 0)
        self.assertAlmostEqual(float(np.sqrt(np.mean(audio[int(.1*rate):int(.16*rate)]**2))), .04, delta=.002)


class ElevationTests(unittest.TestCase):
    def test_an_elevated_roblox_stops_with_the_reason(self):
        from tests.test_core import note as plain, song as make
        song = make([plain(0, 60, 0, .5)])
        keys = FakeKeyboard()
        player = Player(KeyboardDriver(keys), focus_check=lambda: True, keys_blocked=lambda: True)
        player.play(arrange(song, Config(mode='raw')), countdown=0)
        player.thread.join(5)
        self.assertEqual(player.state.status, 'error')
        self.assertIn('管理员', player.state.error)
        self.assertEqual(keys.events, [])

    def test_windows_answers_for_this_process(self):
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32')
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        self.assertEqual(elevated(kernel.GetCurrentProcess()), bool(ctypes.windll.shell32.IsUserAnAdmin()))


if __name__ == '__main__':
    unittest.main()
