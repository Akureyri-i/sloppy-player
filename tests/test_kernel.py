"""The C++ inner loops (guitar_player/kernel.cpp) against plain, slow answers."""
from dataclasses import replace
from itertools import permutations, product
import random
import sys
import unittest
from pathlib import Path

import numpy as np

from guitar_player import native, snowsong
from guitar_player.engine import schedule
from guitar_player.model import SNOW_DAY, Config, Fingering, VoiceNote
from tests.test_core import note

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
from build_kernel import source_digest  # noqa: E402

STANDARD = SNOW_DAY.tuning


def voices(pitches, start=0., length=1., first=0, weight=1.):
    return [VoiceNote(replace(note(first+k, p, start), end=start+length), p, 'content', weight) for k, p in enumerate(pitches)]


def place(count, links):
    """place_octaves for notes that may not move (one octave each): only the links are chosen."""
    a, b, score = zip(*links)
    chosen, gained = np.zeros(len(links), np.int32), native.ctypes.c_double()
    zeros = np.zeros(count, np.int32)
    found = native.place_octaves(count, native.ints([60]*count), zeros, zeros, np.zeros(count), count, native.ints(range(count+1)), native.ints(range(count)),
                                 len(links), native.ints(a), native.ints(b), native.reals(score), 0, native.ints([]), native.ints([]),
                                 0, 144, 48, 1, zeros.copy(), chosen, gained)
    return {(a[k], b[k]) for k in chosen[:found]}


class KernelTests(unittest.TestCase):
    def test_library_was_built_from_this_source(self):
        self.assertEqual(native.SOURCE, source_digest(), 'run tools/build_kernel.py after changing kernel.cpp')

    def test_links_have_the_highest_total_gain(self):
        # Every way to link four notes to four later ones, by hand: a link gains 14 less what its score costs.
        rng = random.Random(8721)
        for _ in range(60):
            links = [(a, 4+b, rng.uniform(.08, 1.)) for a in range(4) for b in range(4) if rng.random() < .7] or [(0, 4, .5)]
            gain = {(a, b): 14+3*np.log(max(.02, s)) for a, b, s in links}
            best = max(sum(gain.get((a, 4+b), 0.) for a, b in enumerate(order)) for order in permutations(range(4)))
            chosen = place(8, links)
            self.assertEqual(len({a for a, _ in chosen}), len(chosen))
            self.assertEqual(len({b for _, b in chosen}), len(chosen))
            self.assertAlmostEqual(sum(gain[x] for x in chosen), best, places=4)

    def test_a_chord_takes_a_string_for_every_note_where_it_can(self):
        config = Config(game='snow_day')
        rng = random.Random(4)
        for _ in range(80):
            pitches = rng.sample(range(40, 87), rng.randint(1, 6))
            fits = {frozenset(c) for c in product(*[[s for s in range(6) if 0 <= p-STANDARD[s] < SNOW_DAY.frets] for p in pitches]) if len(set(c)) == len(c)}
            dropped = {}
            strikes = schedule([voices(pitches)], replace(config, max_delay=0.), dropped)
            played = [f for s in strikes for f in s.notes]
            self.assertEqual(len({f.string for f in played}), len(played))
            self.assertTrue(all(STANDARD[f.string]+f.fret == f.voice.pitch for f in played))
            if fits:
                self.assertEqual(dropped, {})
            self.assertEqual(len(played)+len(dropped), len(pitches))

    def test_a_busy_string_delays_a_note_or_drops_it(self):
        config = Config(game='snow_day', hold=.05)
        low = [voices([40], 0.), voices([41], .01, first=1)]              # both only on the low string
        strikes = schedule(low, config, {})
        self.assertEqual([round(s.time, 6) for s in strikes], [0., .05])
        dropped = {}
        self.assertEqual(len(schedule(low, replace(config, max_delay=.02), dropped)), 1)
        self.assertEqual(dropped, {1: 'input_capacity'})

    def test_steps_match_a_search_of_every_possibility(self):
        rng = random.Random(11)
        config = Config(game='snow_day', snow_song=True)
        tuning, frets = config.tuning, config.game_profile.frets
        for _ in range(12):
            groups, first = [], 0
            for t in range(4):
                chord = voices(rng.sample(range(45, 75), rng.choice((1, 1, 2))), t*.3, rng.choice((.2, .5, 1.5)), first, rng.choice((1., 3.)))
                groups.append((t*.3, [(None, Fingering(v, 0, 0)) for v in chord]))
                first += len(chord)
            ways = [[c for c in product(*[[(s, f.voice.pitch-tuning[s]) for s in range(6) if 0 <= f.voice.pitch-tuning[s] < frets] for _, f in items])
                     if len({s for s, _ in c}) == len(c)] for _, items in groups]
            best = min(self.cost(groups, choice, new) for choice in product(*ways) for new in product((True,), *[(False, True)]*3)
                       if self.cost(groups, choice, new) is not None)
            moments = [(time, [(0, [snowsong._sound(f.voice, -1, f.string) for _, f in items])]) for time, items in groups]
            cost, found = snowsong._search(moments, config, None, snowsong.SHAPE)
            strings = [[(s, f.voice.pitch-tuning[s]) for s, (_, f) in zip(chosen, items)] for (_, _, chosen), (_, items) in zip(found, groups)]
            self.assertEqual(self.cost(groups, strings, [new for _, new, _ in found]), best)
            self.assertEqual(cost, best)

    @staticmethod
    def cost(groups, choice, new):
        """What snowsong says these strings, frets and steps cost; None where a note does not fit its step."""
        total, shape, last, shapes = 0, {}, {}, []

        def close():
            nonlocal total
            if shape and not any(all(s in old and old[s] == f for s, f in shape.items()) for old in shapes):
                total += 0 if any(all(s in shape and shape[s] == f for s, f in old.items()) for old in shapes) else snowsong.SHAPE
                shapes.append(dict(shape))
        for (time, items), pairs, begins in zip(groups, choice, new):
            if begins:
                close()
                shape = {}
                total += snowsong.STEP
            for (s, f), (_, finger) in zip(pairs, items):
                if shape.get(s, f) != f:
                    return None
                if s in last:
                    end, weight, pitch = last[s]
                    if end-time > .05 and pitch != finger.voice.pitch:
                        total += round(snowsong.CUT*weight*min(end-time, 2.))
                total += snowsong.FRET*f
            for (s, f), (_, finger) in zip(pairs, items):
                shape[s] = f
                last[s] = (finger.voice.note.end, finger.voice.weight, finger.voice.pitch)
        return total


if __name__ == '__main__':
    unittest.main()
