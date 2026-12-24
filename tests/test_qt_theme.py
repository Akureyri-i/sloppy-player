import unittest

from guitar_player.model import GAMES
from guitar_player.qt.theme import CUT, DONE, GAME, OF_GAME, PALETTES, SHARED, contrast, palette, readable_on

# Every palette the program can show: each game's own, and the shared ones in both games.
SHOWN = [(colours, game, palette(colours, game)) for colours in (GAME, *SHARED) for game in GAMES]


class PaletteContrastTest(unittest.TestCase):
    def each(self, check):
        for colours, game, p in SHOWN:
            with self.subTest(colours=colours, game=game):
                check(p)

    def test_text_is_readable_on_every_surface(self):
        def check(p):
            for surface in p.surfaces:
                self.assertGreaterEqual(contrast(p.text, surface), 7, surface)
                self.assertGreaterEqual(contrast(p.text2, surface), 4.5, surface)
        self.each(check)

    def test_accent_button_label(self):
        def check(p):
            self.assertGreaterEqual(contrast(p.on_accent, p.accent), 4.5)
        self.each(check)

    def test_the_accent_shows_on_the_stage(self):
        # The playhead and the ring around what sounds; WCAG 1.4.11 asks for 3:1.
        def check(p):
            for surface in (p.stage, p.band, p.outside, p.chrome):
                self.assertGreaterEqual(contrast(p.accent, surface), 3, surface)
        self.each(check)

    def test_string_colours_stand_out_and_carry_labels(self):
        def check(p):
            self.assertEqual(len(set(p.notes)), 6)
            for colour in p.notes:
                self.assertGreaterEqual(contrast(colour, p.stage), 3, colour)
                self.assertGreaterEqual(contrast(readable_on(colour), colour), 4.5, colour)
        self.each(check)

    def test_a_note_that_is_over_steps_back(self):
        def check(p):
            for colour in p.notes:
                self.assertLess(contrast(p.gone(colour), p.stage), contrast(colour, p.stage), colour)
        self.each(check)

    def test_what_is_not_played_still_shows(self):
        def check(p):
            for surface in (p.stage, p.outside):
                self.assertGreaterEqual(contrast(p.text2, surface), 3, surface)
            self.assertGreaterEqual(contrast(CUT[p.dark], p.stage), 3)
        self.each(check)

    def test_the_song_bar_status_is_readable(self):
        def check(p):
            for colour in (CUT[p.dark], DONE[p.dark]):
                self.assertGreaterEqual(contrast(colour, p.chrome), 4.5, colour)
        self.each(check)


class ChoiceTest(unittest.TestCase):
    def test_colours_follow_the_game_by_default(self):
        for game, name in OF_GAME.items():
            self.assertEqual(palette(game=game), PALETTES[name])
            self.assertEqual(palette('no longer there', game), PALETTES[name])

    def test_a_shared_palette_still_tells_the_games_apart(self):
        for name in SHARED:
            desert, snow = (palette(name, game) for game in ('desert_bus', 'snow_day'))
            self.assertEqual(desert, PALETTES[name])
            self.assertNotEqual(desert.accent, snow.accent)
            self.assertEqual(desert.notes, snow.notes)


if __name__ == '__main__':
    unittest.main()
