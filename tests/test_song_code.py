"""Song codes with the performance inside, the four characters after a song's name, and the
sheet for playing by hand. No key reaches a real game."""
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from guitar_player import guitarize, handsheet, snowsong, songcode
from guitar_player.arrange import arrange
from guitar_player.midi import read_text
from guitar_player.model import Config
from tests.test_core import song
from tests.test_guitar_tabs import C_SHAPE, TAB_HEAD, chord, note as tab_note, score
from tests.test_snow_day import strummed_piece, wide_piece


class SongCodeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        cache = patch.object(snowsong, 'CACHE_ROOT', self.folder)
        cache.start()
        self.addCleanup(cache.stop)

    def arranged(self, piece, **config):
        a = arrange(piece, Config(**{**dict(game='snow_day', mode='raw', snow_song=True), **config}))
        return a, *snowsong.song_code(a, a.song_plan, 'A title')

    def tab(self, *measures):
        from guitar_player.midi import read_song
        path = self.folder/'tab.musicxml'
        path.write_text(score([TAB_HEAD+measures[0], *measures[1:]]), encoding='utf-8')
        return read_song(path)

    def keys(self, a):
        return sorted((round(s.time, 3), f.string, f.fret, f.step) for s in a.strikes for f in s.notes)

    def test_a_code_alone_plays_the_same(self):
        dead = [(s, 0) for s in range(1, 5)]
        pieces = (strummed_piece(), wide_piece(),
                  self.tab(chord(C_SHAPE, 1, roll=' ')+chord(dead, 1, x=True)+tab_note((1, 5), 2), chord(C_SHAPE, 4)))
        for piece in pieces:
            a, code, name = self.arranged(piece)
            again = songcode.read(code)
            self.assertEqual(again.path, 'A title')
            b, code2, name2 = self.arranged(again)
            self.assertEqual((code2, name2), (code, name))
            self.assertEqual((self.keys(b), b.slaps), (self.keys(a), a.slaps))
            self.assertEqual((again.tempos, again.meters), (piece.tempos, piece.meters))
        self.assertEqual(len(a.slaps), 1)
        self.assertEqual(sorted(set(again.rolled.values())), [1])

    def test_the_game_keeps_the_performance(self):
        """What GuitarData.Validate does to a song: known fields only, within its limits."""
        _, code, name = self.arranged(wide_piece())
        library = json.loads(code)
        (s,) = library['songs']
        self.assertLessEqual(len(s['presets']), snowsong.MAX_FINGERINGS)
        for p in s['presets']:
            self.assertEqual(set(p), {'id', 'name', 'action', 'frets', 'strings'})
            self.assertTrue(1 <= len(p['id'].encode()) <= 100 and 1 <= len(p['name'].encode()) <= 240)
            self.assertIn(p['action'], ('fret', 'slap'))
            self.assertTrue(all(type(f) is int and -1 <= f <= 22 for f in p['frets']) and len(p['frets']) == 6)
        self.assertEqual(len({p['id'] for p in s['presets']}), len(s['presets']))
        data = [p for p in s['presets'] if p['name'].startswith(songcode.NAME)]
        self.assertTrue(data and not {p['id'] for p in data} & set(s['sequence']))
        # Exported from the game: other key order, spaces, another song first.
        other = dict(s, id='other', name='Other', presets=[p for p in s['presets'] if p not in data])
        text = json.dumps(dict(songs=[other, {k: s[k] for k in reversed(s)}], version=3), indent=1)
        again = songcode.read(text)
        self.assertEqual(self.arranged(again)[2], name)

    def test_the_characters_stand_for_the_whole_arrangement(self):
        a, _, name = self.arranged(strummed_piece())
        for config in (dict(speed=1.7), dict(hold=.04, gap=.01)):
            self.assertEqual(self.arranged(strummed_piece(), **config)[2], name)
        # The same hand shapes, one note left out: the left hand alone would not tell.
        piece = strummed_piece()
        fewer = song([n for n in piece.notes if n.id != piece.notes[len(piece.notes)//2].id])
        b, _, other = self.arranged(fewer)
        self.assertNotEqual(other, name)

    def test_codes_that_cannot_be_played_say_why(self):
        _, code, _ = self.arranged(strummed_piece())
        library = json.loads(code)
        library['songs'][0]['sequence'].reverse()
        with self.assertRaisesRegex(ValueError, '在游戏中被修改过'):
            songcode.read(json.dumps(library))
        library['songs'][0]['presets'] = [p for p in library['songs'][0]['presets'] if not p['name'].startswith(songcode.NAME)]
        with self.assertRaisesRegex(ValueError, '没有演奏数据'):
            songcode.read(json.dumps(library))
        self.assertIsNone(songcode.read('Key delay: 100\n[ez]-[rx]'))
        self.assertEqual(len(read_text('Key delay: 100\n[ez]-[rx]', 'x').notes), 2)

    def test_the_hand_sheet(self):
        bar = tab_note((1, 3), 1)+chord([(2, 2), (4, 1)], .5)+tab_note((3, 0), .5)+chord(C_SHAPE, 1, roll=' ')
        other = chord([(0, 3), (5, 3)], 1)
        a, _, name = self.arranged(self.tab(bar+other, bar+chord([(1, 0)], 1, x=True)))
        text = handsheet.write(a, name)
        self.assertIn('每拍 0.50 秒，每小节 4 拍', text)
        self.assertEqual([line.split() for line in text.splitlines() if line.startswith('  ')],
                         ['1 J | K; L | ~JKL; | [X]H\''.split(), '2 J | [Z]K; L | ~JKL; | ,'.split()])
        # The code and the sheet in one file open as the song.
        self.assertEqual(read_text(f'words\n\n{snowsong.song_code(a, a.song_plan, "T")[0]}\n\n{text}', 'x').path, 'T')

    def test_a_beat_is_filled_the_best_way(self):
        rng = random.Random(3)
        for _ in range(60):
            options = [[(rng.uniform(-1, 4), dict.fromkeys(range(rng.randint(0, 3)))) for _ in range(3)] for _ in range(4)]
            worth = lambda picked, budget: (sum(int(round(o[k][0]*100)) for o, k in zip(options, picked))
                                            - 200*max(0, sum(len(o[k][1]) for o, k in zip(options, picked))-budget))
            best = max(worth((i, j, k, l), 5) for i in range(3) for j in range(3) for k in range(3) for l in range(3))
            self.assertEqual(guitarize.OVER, 2.)
            self.assertEqual(worth(guitarize._fill_beat(options, 5), 5), best)


if __name__ == '__main__':
    unittest.main()
