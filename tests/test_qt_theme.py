import unittest

from guitar_player.qt.theme import CUT, PALETTES, contrast, game_palette, mix, readable_on


class PaletteContrastTest(unittest.TestCase):
    def test_text_is_readable_on_every_surface(self):
        for p in PALETTES.values():
            for surface in p.surfaces:
                with self.subTest(palette=p.name, surface=surface):
                    self.assertGreaterEqual(contrast(p.text, surface), 7)
                    self.assertGreaterEqual(contrast(p.text2, surface), 4.5)

    def test_links_are_readable(self):
        # LinkLabel: accent-coloured text on the side panel and windows.
        for p in PALETTES.values():
            for surface in (p.bg, p.surface):
                with self.subTest(palette=p.name, surface=surface):
                    self.assertGreaterEqual(contrast(p.accent, surface), 4.5)

    def test_accent_button_label(self):
        for p in PALETTES.values():
            with self.subTest(palette=p.name):
                self.assertGreaterEqual(contrast(p.on_accent, p.accent), 4.5)

    def test_note_colours_stand_out_and_carry_labels(self):
        for p in PALETTES.values():
            for colour in p.notes:
                with self.subTest(palette=p.name, colour=colour):
                    # Non-text graphics: WCAG 1.4.11 asks for 3:1 against the chart.
                    self.assertGreaterEqual(contrast(colour, p.sunken), 3)
                    self.assertGreaterEqual(contrast(readable_on(colour, p), colour), 4.5)

    def test_snowday_colours(self):
        for p in PALETTES.values():
            snow = game_palette(p, 'snow_day')
            card = mix(snow.surface, snow.accent, .07)            # the Snowday card in the side panel
            with self.subTest(palette=p.name):
                self.assertNotEqual(snow.accent, p.accent)
                self.assertEqual(game_palette(snow, 'desert_bus'), p)
                for surface in (snow.bg, snow.surface, card):
                    self.assertGreaterEqual(contrast(snow.accent, surface), 4.5)
                self.assertGreaterEqual(contrast(snow.text, card), 7)
                self.assertGreaterEqual(contrast(snow.on_accent, snow.accent), 4.5)
                self.assertGreaterEqual(contrast(CUT[p.dark], p.sunken), 3)


if __name__ == '__main__':
    unittest.main()
