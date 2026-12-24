"""Qt front end behaviour with a mock keyboard backend and fake audio.

No window is shown, no key reaches any game, and preferences go to a
temporary file instead of %APPDATA%.
"""
import importlib.util
import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest

from guitar_player.arrange import arrange
from guitar_player.i18n import tr
from guitar_player.model import Config
from guitar_player.playback import KeyboardDriver, Player
from guitar_player.prefs import Preferences
from guitar_player.qt import controller as controller_module
from guitar_player.qt.app import application
from guitar_player.qt.controller import Controller
from guitar_player.qt.panel import KEYBOARD, ORIGINAL
from guitar_player.qt.scoreview import KEYS, NOTES
from guitar_player.qt.snowview import BOARD, TAB
from guitar_player.qt.theme import palette
from guitar_player.qt.window import DESERT, EMPTY, SNOW, speed_at, step_of
from tests.test_core import note, song


class FakeAudio:
    def __init__(self):
        self.calls = []
        self.playing = False
        self.position = 0.
        self.error = ''

    def play(self, arrangement, start=0., duration=None, original=False):
        self.calls.append(('play', start, original))
        self.playing, self.position = True, start

    def stop(self):
        self.calls.append(('stop',))
        self.playing = False


def piece(seconds=8):
    notes = [note(i, 52+(i % 12), start=i*.25, duration=.2) for i in range(int(seconds*4))]
    return song(notes)


class ControllerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self._countdown = controller_module.COUNTDOWN
        controller_module.COUNTDOWN = 0.
        self.folder = tempfile.TemporaryDirectory()
        self.backend = MagicMock(spec=['press', 'release'])     # a one-key-per-call backend
        self.audio = FakeAudio()
        self.c = Controller(preferences=Preferences(Path(self.folder.name)/'prefs.json'),
                            player=Player(driver=KeyboardDriver(self.backend), focus_check=lambda: True),
                            audio=self.audio, global_hotkeys=False, focus_check=lambda: True,
                            arrange_fn=lambda s, c: arrange(s, replace(c, arranger='legacy')),
                            analyze_fn=self.fake_analysis, preload_model=False)
        self.analysis_calls = []
        self.song = piece()
        self.c.song, self.c.digest = self.song, 'digest'
        self.c._arranged(arrange(self.song, Config(arranger='legacy')))

    def fake_analysis(self, song, config):
        from guitar_player.engine import selected_notes
        self.analysis_calls.append(len(selected_notes(song, config)))
        time.sleep(.4)
        return None

    def tearDown(self):
        self.c.close()
        self.c.window.deleteLater()
        # Now, not at the next event loop: every later style sheet would restyle it too.
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        controller_module.COUNTDOWN = self._countdown
        self.folder.cleanup()

    def pump(self, seconds):
        end = time.perf_counter()+seconds
        while time.perf_counter() < end:
            self.app.processEvents()
            self.c._tick()
            time.sleep(.01)

    def assert_copied(self, text):
        # Another program (Windows clipboard history) may be fetching it this very moment.
        end = time.perf_counter()+3
        while self.app.clipboard().text() != text and time.perf_counter() < end:
            self.pump(.02)
        self.assertEqual(self.app.clipboard().text(), text)

    def test_loading_a_file_arranges_it(self):
        import mido
        midi = mido.MidiFile(ticks_per_beat=480)
        track = mido.MidiTrack()
        midi.tracks.append(track)
        for pitch in (60, 64, 67, 72):
            track.append(mido.Message('note_on', note=pitch, velocity=80, time=0))
            track.append(mido.Message('note_off', note=pitch, velocity=0, time=240))
        path = Path(self.folder.name)/'tiny.mid'
        midi.save(path)
        # A second request while the first is loading must win.
        self.c.load_file(str(Path(self.folder.name)/'missing.mid'))
        self.c.load_file(str(path))
        end = time.perf_counter()+30
        while time.perf_counter() < end and (self.c.busy or self.c.arrangement is None
                                             or self.c.arrangement.song.path != str(path)):
            self.pump(.05)
        self.assertEqual(self.c.arrangement.song.path, str(path))
        self.assertEqual(self.c.window.title.full, 'tiny')
        self.assertEqual(self.c.window.status.full, tr('status.ready'))
        self.assertEqual(self.c.window.subtitle.text(), '1 条音轨 · 0:01')
        self.assertTrue(self.c.window.play_button.isEnabled())

    def test_simplify_tip_follows_the_mode(self):
        self.c.config = replace(self.c.config, mode='guitar')
        self.c._apply_config_to_ui()
        self.assertIn('50%', self.c.window.simplify_slider.toolTip())
        self.c.config = replace(self.c.config, mode='auto')
        self.c._apply_config_to_ui()
        self.assertIn('每个起音都会保留', self.c.window.simplify_slider.toolTip())

    def wait_until_idle(self, limit=10):
        end = time.perf_counter()+limit
        while time.perf_counter() < end and self.c.busy:
            self.pump(.02)

    def high_piece(self):
        # Above the guitar's range on two tracks: needs the speed-independent analysis.
        return song([note(i, 90+(i % 5), start=i*.25, duration=.2, source=f'0:{i % 2}') for i in range(24)])

    def test_speed_change_does_not_restart_the_analysis(self):
        self.c.song = self.high_piece()
        self.c._analyzed = set()
        self.c.rebuild()
        self.pump(.1)
        self.c._edit(speed=1.5)
        self.c.rebuild()
        self.wait_until_idle()
        self.assertEqual(len(self.analysis_calls), 1)
        self.assertEqual(self.c.arrangement.config.speed, 1.5)
        # Later speed changes skip the analysis entirely.
        self.c._edit(speed=.8)
        self.c.rebuild()
        self.wait_until_idle()
        self.assertEqual(len(self.analysis_calls), 1)
        self.assertEqual(self.c.arrangement.config.speed, .8)

    def test_track_change_restarts_the_analysis(self):
        self.c.song = self.high_piece()
        self.c._analyzed = set()
        self.c.rebuild()
        self.pump(.1)
        self.c._edit(sources=('0:0',))
        self.c.rebuild()
        self.wait_until_idle()
        self.assertEqual(self.analysis_calls[-1], 12)
        self.assertEqual(self.c.arrangement.config.sources, ('0:0',))

    def test_in_range_song_needs_no_analysis(self):
        self.c.rebuild()
        self.wait_until_idle()
        self.assertEqual(self.analysis_calls, [])
        self.assertIn('按原谱演奏', self.c.window.summary.text())

    def test_stop_returns_to_the_beginning(self):
        self.c._seek(2.)
        self.c.play()
        self.pump(.6)
        self.assertEqual(self.c.player.state.status, 'playing')
        self.assertGreater(self.c.window.panel.position, 2.3)
        self.c.stop()
        self.pump(.05)
        self.assertEqual(self.c.window.panel.position, 0.)
        self.assertEqual(self.c.start, 0.)
        self.assertTrue(self.backend.press.called)
        self.assertEqual(self.c.window.status.full, '已停止')

    def test_end_of_piece_returns_to_the_beginning(self):
        short = song([note(i, 60+i, start=i*.1, duration=.1) for i in range(4)])
        self.c._arranged(arrange(short, Config(arranger='legacy')))
        self.c._seek(.2)
        self.c.play()
        self.pump(.9)
        self.assertEqual(self.c.window.status.full, '演奏已结束')
        self.assertEqual(self.c.window.panel.position, 0.)

    def test_pause_keeps_the_place(self):
        self.c.play()
        self.pump(.5)
        self.c.player.pause_resume()
        self.pump(.15)
        paused_at = self.c.window.panel.position
        self.pump(.3)
        self.assertEqual(self.c.player.state.status, 'paused')
        self.assertAlmostEqual(self.c.window.panel.position, paused_at, places=2)
        self.assertGreater(paused_at, .3)
        self.assertEqual(self.c.start, 0.)

    def test_dragging_during_a_performance_pauses_at_the_new_place(self):
        self.c.play()
        self.pump(.3)
        self.c.pause_resume()
        self.pump(.1)
        self.assertEqual(self.c.player.state.status, 'paused')
        self.c._seek(5.)
        self.pump(.1)
        self.assertEqual(self.c.window.panel.position, 5.)
        self.assertEqual(self.c.window.pause_button.text(), '继续')
        self.assertFalse(self.c.window.play_button.isEnabled())
        self.assertEqual(self.c.window.status.full, '已暂停。按 F2 继续。')
        self.assertEqual(self.c.start, 0.)
        # Roblox in front (F2 in the game): continue at once from the new place.
        self.c.pause_resume()
        self.pump(.3)
        self.assertEqual(self.c.player.state.status, 'playing')
        self.assertGreater(self.c.window.panel.position, 5.2)
        self.assertLess(self.c.window.panel.position, 5.6)

    def test_dragging_while_playing_holds_the_new_place(self):
        self.c.play()
        self.pump(.2)
        self.c._seek(6.)
        self.pump(.1)
        self.assertNotEqual(self.c.player.state.status, 'playing')
        self.assertEqual(self.c.window.panel.position, 6.)
        self.c.stop()
        self.assertEqual(self.c.window.panel.seekable, True)
        self.assertEqual(self.c.start, 0.)

    def test_continue_from_this_window_counts_down(self):
        controller_module.COUNTDOWN = .6
        self.c.focus_check = lambda: False   # this window is in front, not Roblox
        self.c.play()
        self.pump(.9)
        self.c.pause_resume()
        self.pump(.1)
        paused_at = self.c.window.panel.position
        self.c.pause_resume()
        self.pump(.05)
        self.assertEqual(self.c.player.state.status, 'countdown')
        self.assertIn('秒后继续', self.c.window.status.full)
        self.pump(.8)
        self.assertEqual(self.c.player.state.status, 'playing')
        self.assertGreater(self.c.window.panel.position, paused_at)
        self.assertLess(self.c.window.panel.position, paused_at+.6)

    def test_minimap_zoom_and_edges_change_the_detail_range(self):
        panel = self.c.window.panel
        panel.resize(900, 500)
        detail = panel.detail
        self.c.start = 4.
        self.pump(.05)
        before = detail.seconds_visible()
        panel.minimap.zoom.emit(2.)
        self.assertAlmostEqual(detail.seconds_visible(), before/2)
        panel.minimap.zoom.emit(1e-3)
        self.assertAlmostEqual(detail.seconds_visible(), self.c.arrangement.duration)
        panel.minimap.zoom.emit(1e3)
        self.assertAlmostEqual(detail.seconds_visible(), 1.)
        panel.minimap.edge.emit('right', 7.)
        self.assertAlmostEqual(detail.time_window()[1], 7.)
        # Each view keeps its own range.
        notes_span = detail.seconds_visible()
        panel.set_view(KEYS)
        panel.minimap.zoom.emit(1.5)
        panel.set_view(NOTES)
        self.assertAlmostEqual(detail.seconds_visible(), notes_span)

    def test_listening_keeps_its_own_position(self):
        self.c._seek(1.)
        self.c.open_listen()
        listen = self.c.listen
        listen.seek(5.)
        listen.play()
        self.assertEqual(self.audio.calls[-1], ('play', 5., False))
        self.pump(.05)
        self.assertEqual(self.c.start, 1.)
        self.assertEqual(self.c.window.panel.position, 1.)
        # Starting the game performance silences the listening window.
        self.c.play()
        self.assertFalse(self.audio.playing)
        self.c.stop()
        listen.set_position(6.)
        listen.close()
        self.app.processEvents()
        self.c.open_listen()
        self.assertEqual(self.c.listen.position, 6.)

    def test_speed_change_keeps_the_same_musical_start(self):
        self.c._seek(4.)
        self.c._arranged(arrange(self.song, Config(arranger='legacy', speed=2.)))
        self.assertAlmostEqual(self.c.start, 2.)

    def test_restore_defaults_only_when_arrangement_changed(self):
        self.assertTrue(self.c.window.restore_button.isHidden())
        self.c._edit(simplify=.5)
        self.assertFalse(self.c.window.restore_button.isHidden())
        self.c._edit(speed=1.5)
        self.c.restore_defaults()
        self.assertTrue(self.c.window.restore_button.isHidden())
        self.assertEqual(self.c.config.speed, 1.5)

    def test_window_shortcuts_follow_the_global_hotkey_setting(self):
        self.assertTrue(all(s.isEnabled() for s in self.c.shortcuts))
        self.c._hotkeys_toggled(True)
        self.assertFalse(any(s.isEnabled() for s in self.c.shortcuts))
        self.c.global_hotkeys = False

    def test_colours_and_view_are_saved_to_the_given_file(self):
        self.c.window.panel.set_view(KEYBOARD)
        self.c.set_colours('amber')
        saved = self.c.preferences.get_ui()
        self.assertEqual((saved['colours'], saved['view']), ('amber', KEYBOARD))
        self.assertTrue(str(self.c.preferences.path).startswith(self.folder.name))
        self.assertNotIn(os.environ.get('APPDATA', '<none>'), str(self.c.preferences.path))

    def test_settings_window_reflects_config(self):
        self.c._edit(hold=.03)
        self.c.open_settings()
        self.assertEqual(self.c.settings.hold.value(), 30)
        self.c.settings.tuning.setValue(2)
        self.assertEqual(self.c.config.tuning_offset, 2)
        self.assertIn('原谱', self.c.settings.details.toPlainText())
        self.c.settings.close()

    def test_end_guard_switch_in_settings(self):
        self.c.open_settings()
        box = self.c.settings.end_guard
        self.assertEqual(box.accessibleName(), '减少吞音')
        self.assertTrue(box.isChecked())
        self.assertIn('减少吞音', self.c.settings.details.toPlainText())
        box.setChecked(False)
        self.assertFalse(self.c.config.end_guard)
        self.c.settings.close()

    def test_language_choice_is_saved_and_applies_after_a_restart(self):
        folder = self.c.preferences.language_folder()
        folder.mkdir()
        (folder/'de.json').write_text('{"_meta": {"name": "Deutsch"}, "main.open": "MIDI öffnen"}', encoding='utf-8')
        self.c.open_settings()
        s = self.c.settings
        self.assertEqual([s.language.itemData(i) for i in range(s.language.count())], ['id', 'de', 'en', 'es', 'pt-BR', 'ru', 'zh-CN', 'zh-TW'])   # by own name
        self.assertEqual(s.language.currentData(), 'zh-CN')
        self.assertFalse(s.restart_button.isVisibleTo(s))
        s.language_chosen.emit('de')
        self.assertEqual(self.c.preferences.get_ui()['language'], 'de')
        self.assertTrue(s.restart_button.isVisibleTo(s))
        self.assertEqual(self.c.window.open_button.text().strip(), '打开乐谱')   # unchanged until restarted
        s.language_chosen.emit('zh-CN')
        self.assertFalse(s.restart_button.isVisibleTo(s))
        s.restart_button.click()
        self.assertTrue(self.c.restart_requested)
        self.assertFalse(self.c.window.isVisible())

    def test_pasted_sheet_opens_and_the_arrangement_copies_out_as_one(self):
        self.c.paste_sheet()
        self.c.sheet_dialog.text.setPlainText('Key delay: 100\n[pvyx]--[;c]')
        self.c.sheet_dialog.open_button.click()
        self.c.config = replace(self.c.config, mode='raw')
        deadline = time.perf_counter()+10
        while (self.c.busy or not self.c.song or not self.c.song.fingering) and time.perf_counter() < deadline:
            self.pump(.05)
        self.assertEqual(self.c.window.title.full, '粘贴的乐谱')
        self.assertEqual(len(self.c.song.notes), 3)
        self.c.show_sheet()
        dialog = self.c.sheet_dialog
        self.assertTrue(dialog.text.toPlainText().startswith('Key delay: 31\n'))
        dialog.copy()
        self.assert_copied(dialog.text.toPlainText())
        target = Path(self.folder.name)/'sheet.txt'
        with patch.object(controller_module.QFileDialog, 'getSaveFileName', return_value=(str(target), '')):
            dialog.save_requested.emit()
        self.assertEqual(target.read_text(encoding='utf-8'), dialog.text.toPlainText())
        dialog.close()

    def test_export_menu_writes_midi_and_musicxml(self):
        for kind, name in (('midi', 'a.mid'), ('musicxml', 'a.musicxml')):
            target = Path(self.folder.name)/name
            with patch.object(controller_module.QFileDialog, 'getSaveFileName', return_value=(str(target), '')):
                getattr(self.c.window, 'export_'+kind).trigger()
            self.assertTrue(target.stat().st_size > 0)
        self.assertIn('a.musicxml', self.c.window.status.full)

    def wait_until_arranged(self):
        deadline = time.perf_counter()+20
        while self.c.busy and time.perf_counter() < deadline:
            self.pump(.05)
        self.assertFalse(self.c.busy)

    def shown_views(self, panel):
        return [view for view, button in panel.view_switch.buttons.items() if not button.isHidden()]

    def test_switching_to_snowday_changes_colours_views_and_arrangement(self):
        from guitar_player.qt.theme import PALETTES
        w = self.c.window
        w.panel.set_view(KEYBOARD)
        self.c.open_settings()
        self.c.set_game('snow_day')
        self.assertEqual(self.c.config.game, 'snow_day')
        self.assertEqual(self.c.p, PALETTES['snow'])
        self.assertEqual(w.game_switch.current, 'snow_day')
        # Snowday's own page: the score panel moved onto it, the arrangement controls into
        # the 调整 popup.
        self.assertEqual(w.pages.currentIndex(), SNOW)
        for widget in (w.panel, w.song_bar, w.strip):
            self.assertTrue(w.pages.currentWidget().isAncestorOf(widget))
        self.assertTrue(w.popover.isAncestorOf(w.controls))
        self.assertFalse(w.export_sheet.isVisible())           # ml3czus sheets are Desert Bus only
        self.assertEqual(self.shown_views(w.panel), [BOARD, TAB, NOTES])
        self.assertEqual(w.panel.view(), BOARD)
        self.assertTrue(self.c.settings.end_guard_row.isHidden())
        self.assertIsNotNone(self.c.snow_dialog)               # the import opens by itself the first time
        self.c.snow_dialog.close()
        self.wait_until_arranged()
        self.assertEqual(self.c.arrangement.config.game, 'snow_day')
        self.assertEqual(self.c.preferences.get_ui()['game'], 'snow_day')

        self.c.set_game('desert_bus')
        self.assertEqual(self.c.p, PALETTES['desert'])
        self.assertEqual(self.shown_views(w.panel), [NOTES, KEYS, KEYBOARD])
        self.assertEqual(w.panel.view(), KEYBOARD)             # each game keeps its own view
        self.assertEqual(w.pages.currentIndex(), DESERT)
        for widget in (w.panel, w.controls):
            self.assertTrue(w.pages.currentWidget().isAncestorOf(widget))
        self.assertTrue(w.export_sheet.isVisible())
        self.assertFalse(self.c.settings.end_guard_row.isHidden())
        self.c.set_game('snow_day')
        self.assertIsNone(self.c.snow_dialog)                  # only the first time
        self.c.settings.close()

    def test_game_and_views_are_remembered(self):
        self.c.set_colours('frost')
        self.c.set_game('snow_day')
        self.c.snow_dialog.close()
        self.c.window.panel.set_view(TAB)
        again = Controller(preferences=self.c.preferences,
                           player=Player(driver=KeyboardDriver(MagicMock()), focus_check=lambda: True),
                           audio=FakeAudio(), global_hotkeys=False, focus_check=lambda: True, preload_model=False)
        self.addCleanup(lambda: (again.close(), again.window.deleteLater()))
        self.assertEqual((again.game, again.config.game), ('snow_day', 'snow_day'))
        self.assertEqual(again.p, palette('frost', 'snow_day'))
        self.assertEqual(again.window.panel.view(), TAB)
        self.assertIsNone(again.snow_dialog)

    def test_snowday_import_code_is_copied(self):
        from guitar_player.export import snow_day_import_code
        self.c.open_snow_setup()
        dialog = self.c.snow_dialog
        dialog.copy_button.click()
        self.assert_copied(snow_day_import_code())
        self.assertEqual(dialog.copy_button.text().strip(), '已复制')
        self.c.window.snow_setup.clicked.emit()
        self.assertIs(self.c.snow_dialog, dialog)
        dialog.close()
        self.assertIsNone(self.c.snow_dialog)

    def song_mode(self):
        self.c.set_game('snow_day')
        self.c.snow_dialog.close()
        self.c.set_snow_style('song')
        self.wait_until_arranged()

    def test_song_mode_shows_the_game_song_and_whether_to_import_it_again(self):
        w = self.c.window
        self.song_mode()
        self.assertTrue(self.c.config.snow_song)
        self.assertTrue(self.c.arrangement.song_plan.fits)
        code, name = self.c.song_code
        self.assertIsNotNone(self.c.snow_dialog)                # its import steps open the first time
        self.assertEqual(self.c.snow_dialog.code, code)
        self.c.snow_dialog.close()
        self.assertIn(name.rsplit(' · ', 1)[1], w.song_name.text())
        self.assertEqual(w.song_status.full, tr('song.ready'))
        self.assertTrue(w.strip.steps)                          # the strip shows the song's steps
        self.assertTrue(w.export_song.isVisible())
        w.copy_button.click()
        self.assert_copied(code)
        self.assertIn('已复制', w.song_status.full)
        self.assertEqual(self.c.preferences.get_song_codes(), {'digest': name})
        # The copied song is not this arrangement's: it has to be imported again.
        self.c.song_codes['digest'] = 'Earlier · 0000'
        self.c._show_song_bar()
        self.assertIn('请重新导入', w.song_status.full)
        self.assertEqual(w.copy_button.property('kind'), 'primary')
        self.c.set_snow_style('general')
        self.wait_until_arranged()
        self.assertIsNone(self.c.arrangement.song_plan)
        self.assertEqual(w.song_name.text(), 'Sloppy Player')
        self.assertFalse(w.strip.steps)
        self.assertEqual(self.c.preferences.get_ui()['snow_style'], 'general')

    def test_a_piece_too_large_for_one_song_says_why_and_plays_in_general_style(self):
        from guitar_player import snowsong
        with patch.object(snowsong, 'MAX_STEPS', 2):
            self.song_mode()
            self.assertIn('游戏中每首歌曲的上限是 2 步', self.c.window.notice.text())
            self.assertIn('改用通用方式', self.c.window.song_status.full)
        self.assertIsNone(self.c.song_code)
        self.assertTrue(self.c.window.copy_button.isHidden())
        self.assertFalse(self.c.window.export_song.isVisible())

    def test_the_game_song_is_exported_as_text(self):
        self.song_mode()
        self.c.snow_dialog.close()
        target = Path(self.folder.name)/'song.txt'
        with patch.object(controller_module.QFileDialog, 'getSaveFileName', return_value=(str(target), '')):
            self.c.export_song()
        text = target.read_text(encoding='utf-8')
        self.assertIn(self.c.song_code[0], text.splitlines())            # the code on a line of its own
        self.assertIn('每小节 4 拍', text)                                 # then the sheet for playing by hand

    def test_a_pasted_song_code_plays_as_it_was_made(self):
        self.song_mode()
        self.c.snow_dialog.close()
        code, name = self.c.song_code
        played = [(round(s.time, 3), f.string, f.fret) for s in self.c.arrangement.strikes for f in s.notes]
        self.c.set_game('desert_bus')
        self.c.load_text(code)
        end = time.perf_counter()+30
        while (self.c.busy or self.c.arrangement is None or not self.c.arrangement.song.game_song) and time.perf_counter() < end:
            self.pump(.05)
        self.assertEqual((self.c.game, self.c.snow_style, self.c.config.mode), ('snow_day', 'song', 'raw'))
        self.assertEqual(self.c.song_code, (code, name))                 # the same song, with the same characters
        self.assertEqual([(round(s.time, 3), f.string, f.fret) for s in self.c.arrangement.strikes for f in s.notes], played)
        self.assertIn('歌曲码', self.c._summary(self.c.arrangement))
        self.assertEqual(self.c.window.title.full, name.rsplit(' · ', 1)[0])

    def test_clicking_a_step_moves_the_start(self):
        self.song_mode()
        self.c.snow_dialog.close()
        start = self.c.window.strip.steps[3][0]
        self.c.window.strip.seek.emit(start)
        self.assertEqual(self.c.start, start)

    def test_the_arrangement_switch_changes_the_mode(self):
        self.c.window.mode_switch.buttons['guitar'].click()
        self.assertEqual(self.c.config.mode, 'guitar')
        self.assertEqual(self.c.window.mode_switch.value(), 'guitar')

    def test_summary_tells_how_many_notes_are_cut_short(self):
        a = arrange(self.song, Config(arranger='legacy', game='snow_day'))
        a.stats['cut_notes'] = 3
        text = Controller._summary(a)
        self.assertIn('3 个音会被同一根弦上的下一个音截短', text)
        self.assertNotIn('简化', text)
        a.stats['cut_notes'] = a.stats['played_notes']
        self.assertIn('向右拖动“简化”，可以减少', Controller._summary(a))

    def test_listening_window_follows_the_game(self):
        self.c.open_listen()
        self.c.set_game('snow_day')
        self.c.snow_dialog.close()
        listen = self.c.listen
        self.assertEqual(self.shown_views(listen.panel), [BOARD, TAB, NOTES])
        listen.panel.source_switch.set_value(ORIGINAL)
        listen._sync_views()
        self.assertEqual(listen.panel.view(), NOTES)            # the original score has no strings
        self.assertFalse(listen.panel.view_switch.buttons[BOARD].isEnabled())

    def test_settings_saved_with_chinese_names_still_load(self):
        self.c.preferences._write({'__ui__': {'view': '按键', 'timbre': 'default'}})
        self.assertEqual(self.c.preferences.get_ui(), {'view': KEYS, 'timbre': 'default'})

    def shown_window(self, size=(1120, 720)):
        w = self.c.window
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.show()
        w.resize(*size)
        self.app.processEvents()
        return w

    def test_the_progress_bar_keeps_its_place_whatever_the_status(self):
        for size in ((900, 600), (1120, 720)):
            w = self.shown_window(size)
            places = set()
            for key in ('status.ready', 'status.paused', 'status.paused_focus', 'status.nothing', 'status.no_hotkeys'):
                w.set_status(tr(key))
                self.app.processEvents()
                places.add(w.panel.minimap.geometry().getRect())
            self.assertEqual(len(places), 1)
            (x, _, width, _), = places
            w.set_status('')                 # the line's height may differ by a pixel, depending on the font
            self.app.processEvents()
            self.assertEqual((w.panel.minimap.x(), w.panel.minimap.width()), (x, width))
            self.assertGreater(w.panel.minimap.width(), 300)

    def test_the_sliders_stay_put_while_a_piece_is_arranged_again(self):
        w = self.shown_window()
        places = set()
        self.c._edit(simplify=.5)
        for _ in range(3):
            self.app.processEvents()
            places.add(w.simplify_slider.mapTo(w, QPoint()).y())
            self.pump(.2)
        self.wait_until_idle()
        self.app.processEvents()
        places.add(w.simplify_slider.mapTo(w, QPoint()).y())
        self.assertEqual(len(places), 1)

    def test_the_wheel_scrolls_past_the_sliders(self):
        w = self.c.window
        controls = w.controls
        before = self.c.config
        for widget in (controls.simplify_slider, controls.speed_slider, controls.speed_box):
            value = widget.value()
            event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, 120), Qt.NoButton, Qt.NoModifier,
                                Qt.NoScrollPhase, False)
            self.app.sendEvent(widget, event)
            self.assertFalse(event.isAccepted())               # left to the panel around it
            self.assertEqual(widget.value(), value)
        self.assertEqual(self.c.config, before)

    def test_a_long_song_name_keeps_one_line_and_its_code(self):
        self.c.set_game('snow_day')
        self.wait_until_arranged()                             # its result writes the bar too
        for size in ((900, 600), (1120, 720)):
            w = self.shown_window(size)
            w.set_song_bar('A very long name of a song with a singer, a choir and a whole orchestra · 9D63', tr('song.changed'), 'warn', tr('song.copy'), True)
            self.app.processEvents()
            self.assertIn('9D63', w.song_name.text())
            self.assertIn('…', w.song_name.text())
            edges = [w.song_name, w.copy_button, w.snow_setup, w.adjust_button, w.snow_export]
            for left, right in zip(edges, edges[1:]):
                self.assertLess(left.geometry().right(), right.x())
            self.assertLessEqual(w.snow_export.geometry().right(), w.song_bar.width())

    def another_song(self, name='b'):
        """Load a second piece from a file, as the user would."""
        import mido
        midi, track = mido.MidiFile(ticks_per_beat=480), mido.MidiTrack()
        midi.tracks.append(track)
        for pitch in (60, 64, 67, 72):
            track.append(mido.Message('note_on', note=pitch, velocity=80, time=0))
            track.append(mido.Message('note_off', note=pitch, velocity=0, time=240))
        path = Path(self.folder.name)/f'{name}.mid'
        midi.save(path)
        self.c.load_file(str(path))
        self.pump(.1)
        self.wait_until_arranged()
        return path

    def test_key_settings_hold_for_every_piece(self):
        self.c._edit(hold=.04, max_delay=.05, end_guard=False, simplify=.5)
        self.another_song()
        c = self.c.config
        self.assertEqual((c.hold, c.max_delay, c.end_guard), (.04, .05, False))
        self.assertEqual(c.simplify, 0)                        # how a piece is arranged stays with it
        self.assertEqual(self.c.arrangement.config.hold, .04)

    def test_the_pitch_correction_belongs_to_the_game(self):
        self.c._edit(tuning_offset=2)
        self.c.set_game('snow_day')
        self.c.snow_dialog.close()
        self.assertEqual(self.c.config.tuning_offset, 0)
        self.c._edit(tuning_offset=-1)
        self.c.set_game('desert_bus')
        self.assertEqual(self.c.config.tuning_offset, 2)
        self.c.set_game('snow_day')
        self.assertEqual(self.c.config.tuning_offset, -1)

    def test_nothing_of_the_other_game_shows_while_arranging(self):
        w = self.c.window
        self.assertTrue(w.controls.result['result.played'].text())
        self.c.set_game('snow_day')
        self.c.snow_dialog.close()
        self.assertIsNone(self.c.arrangement)
        self.assertEqual((w.controls.result['result.played'].text(), w.summary.text()), ('', ''))
        self.assertFalse(w.play_button.isEnabled())
        self.wait_until_arranged()
        self.assertEqual(self.c.arrangement.config.game, 'snow_day')
        self.assertTrue(w.play_button.isEnabled())

    def test_the_folder_is_remembered(self):
        path = self.another_song()
        self.assertEqual(self.c.preferences.get_ui()['folder'], str(path.parent))

    def test_the_window_size_is_remembered(self):
        self.shown_window((900, 640))            # fits every screen, or it would be made smaller
        self.c.close()
        again = Controller(preferences=self.c.preferences,
                           player=Player(driver=KeyboardDriver(MagicMock()), focus_check=lambda: True),
                           audio=FakeAudio(), global_hotkeys=False, focus_check=lambda: True, preload_model=False)
        self.addCleanup(lambda: (again.close(), again.window.deleteLater()))
        again.window.setAttribute(Qt.WA_DontShowOnScreen)
        again.show()
        self.assertEqual((again.window.width(), again.window.height()), (900, 640))

    def test_an_idle_window_does_not_repaint(self):
        w = self.shown_window()
        self.pump(.3)
        painted = []
        for widget in (w.panel.detail, w.panel.keyboard, w.panel.minimap):
            original = type(widget).paintEvent
            widget.paintEvent = lambda event, widget=widget, original=original: (painted.append(widget), original(widget, event))
        for view in (NOTES, KEYS, KEYBOARD):
            w.panel.set_view(view)
            self.pump(.2)
            painted.clear()
            self.pump(.5)
            self.assertEqual(painted, [], view)
        self.c._seek(3.)
        self.pump(.1)
        self.assertTrue(painted)                               # and a new position does

    def test_the_floating_window_shows_a_performance_and_controls_it(self):
        floating = self.c.floating
        floating.setAttribute(Qt.WA_DontShowOnScreen)
        self.assertFalse(floating.isVisible())
        controller_module.COUNTDOWN = .4
        self.c.play()
        self.pump(.1)
        self.assertTrue(floating.isVisible())
        self.assertFalse(floating.grab().isNull())             # the countdown
        self.pump(.6)
        self.assertEqual(self.c.player.state.status, 'playing')
        floating.pause.emit()
        self.pump(.1)
        self.assertEqual(self.c.player.state.status, 'paused')
        self.assertTrue(floating.isVisible())
        self.assertFalse(floating.grab().isNull())
        floating.stop.emit()
        self.pump(.1)
        self.assertFalse(self.c._performing())
        self.assertFalse(floating.isVisible())

    def test_the_floating_window_never_takes_the_focus(self):
        flags = self.c.floating.windowFlags()
        self.assertTrue(flags & Qt.WindowDoesNotAcceptFocus)
        self.assertTrue(flags & Qt.WindowStaysOnTopHint)
        self.assertTrue(self.c.floating.testAttribute(Qt.WA_ShowWithoutActivating))

    def test_the_floating_window_can_be_switched_off_and_keeps_its_place(self):
        self.c.floating.setAttribute(Qt.WA_DontShowOnScreen)
        self.c.open_settings()
        self.c.settings.floating.setChecked(False)
        self.c.settings.close()
        self.c.play()
        self.pump(.2)
        self.assertFalse(self.c.floating.isVisible())
        self.c.stop()
        self.c.floating.moved.emit(QPoint(30, 40))
        saved = self.c.preferences.get_ui()
        self.assertEqual((saved['floating'], saved['floating_at']), ('off', '30,40'))

    def test_the_countdown_covers_the_score(self):
        w = self.shown_window()
        controller_module.COUNTDOWN = 2.
        self.c.play()
        self.pump(.1)
        self.assertTrue(w.panel.countdown.isVisible())
        self.assertEqual(w.panel.countdown.seconds, 2)
        self.c.stop()
        self.pump(.05)
        self.assertFalse(w.panel.countdown.isVisible())

    def test_no_piece_shows_how_to_open_one(self):
        c = Controller(preferences=Preferences(Path(self.folder.name)/'new.json'),
                       player=Player(driver=KeyboardDriver(MagicMock()), focus_check=lambda: True),
                       audio=FakeAudio(), global_hotkeys=False, focus_check=lambda: True, preload_model=False)
        self.addCleanup(lambda: (c.close(), c.window.deleteLater()))
        self.assertEqual(c.window.pages.currentIndex(), EMPTY)
        self.assertFalse(c.window.play_button.isEnabled())
        c.set_game('snow_day')
        c.snow_dialog.close()
        self.assertEqual(c.window.pages.currentIndex(), EMPTY)

    def test_the_speed_slider_has_1x_in_the_middle(self):
        s = self.c.window.speed_slider
        self.assertEqual((speed_at(s.minimum()), speed_at(0), speed_at(s.maximum())), (.25, 1., 4.))
        self.assertEqual((speed_at(3), step_of(1.)), (1., 0))  # close to the middle counts as 1x
        s.setValue(100)
        self.assertEqual(self.c.config.speed, 2.)
        self.c.window.speed_box.setValue(.5)
        self.assertEqual((self.c.config.speed, s.value()), (.5, -100))

    def test_everything_is_reached_with_the_keyboard(self):
        w = self.c.window
        for widget in (w.game_switch, w.panel.minimap, w.play_button, w.pause_button, w.stop_button, w.listen_button,
                       w.open_button, w.snow_setup, *w.mode_switch.buttons.values()):
            self.assertTrue(widget.focusPolicy() & Qt.TabFocus, widget)
        self.c._seek(2.)
        self.pump(.02)
        QTest.keyClick(w.panel.minimap, Qt.Key_Right)
        self.assertEqual(self.c.start, 7.)
        QTest.keyClick(w.game_switch, Qt.Key_Right)
        self.assertEqual(self.c.game, 'snow_day')
        self.c.snow_dialog.close()

    def test_the_summary_says_what_becomes_of_muted_strums(self):
        x = [replace(self.song.notes[0], id=900+k, start=t, end=t+.05) for k, t in enumerate((.5, 1.))]
        song = replace(self.song, x_notes=x)
        for game, words in (('desert_bus', 'Desert Bus 没有闷音键，跳过了 2 处闷音'), ('snow_day', '2 处闷音')):
            a = arrange(song, Config(mode='raw', game=game))
            self.assertIn(words, self.c._summary(a))


class PanelLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def test_view_switch_keeps_its_size_and_place_in_every_view(self):
        from guitar_player.qt.panel import GAME_VIEWS, ScorePanel
        panel = ScorePanel(palette())
        panel.setAttribute(Qt.WA_DontShowOnScreen)
        panel.resize(1100, 500)
        panel.show()
        self.addCleanup(panel.deleteLater)
        from guitar_player.visual import VisualScore
        for game, views in GAME_VIEWS.items():
            a = arrange(piece(), Config(arranger='legacy', game=game))
            panel.set_game(game)
            panel.set_arrangement(a, VisualScore.from_song(a.song, 1., a.selected), VisualScore.from_arrangement(a))
            panel.set_position(2.)
            places = set()
            for view in views:
                panel.set_view(view)
                self.app.processEvents()
                places.add(panel.view_switch.geometry().getRect())
                self.assertFalse(panel.grab().isNull())         # every view paints
            self.assertEqual(len(places), 1, (game, places))

    def test_game_switch_reports_a_click_on_the_other_game(self):
        from guitar_player.qt.widgets import GameSwitch
        switch = GameSwitch(palette())
        self.addCleanup(switch.deleteLater)
        switch.resize(260, 58)
        chosen = []
        switch.changed.connect(chosen.append)
        QTest.mouseClick(switch, Qt.LeftButton, pos=QPoint(200, 29))
        QTest.mouseClick(switch, Qt.LeftButton, pos=QPoint(200, 29))     # already chosen
        QTest.mouseClick(switch, Qt.LeftButton, pos=QPoint(60, 29))
        self.assertEqual(chosen, ['snow_day', 'desert_bus'])
        self.assertFalse(switch.grab().isNull())


class FakeSamplePreview(FakeAudio):
    def __init__(self, path):
        if 'bad' in str(path):
            from guitar_player.sampler import PackError
            raise PackError('音色包缺少样本')
        super().__init__()
        self.pack = type('Pack', (), {'regions': [1]*120})()


class TimbreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def make(self, folder):
        from guitar_player.sample_preview import TimbrePreview
        c = Controller(preferences=Preferences(Path(folder)/'prefs.json'),
                       player=Player(driver=KeyboardDriver(MagicMock()), focus_check=lambda: True),
                       audio=TimbrePreview(midi=FakeAudio(), sample_factory=FakeSamplePreview),
                       global_hotkeys=False, focus_check=lambda: True, preload_model=False)
        c._error = MagicMock()
        self.addCleanup(lambda: (c.close(), c.window.deleteLater()))
        return c

    def test_choice_is_remembered_and_shown(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        c = self.make(folder)
        c.pack_path = Path(folder)/'game.sfz'
        c.song, c.digest = piece(), 'digest'
        c._arranged(arrange(c.song, Config(arranger='legacy')))
        c.open_listen()
        c.open_settings()
        c.set_timbre('custom')
        self.assertEqual(c.audio.kind, 'custom')
        self.assertEqual(c.listen.timbre.value(), 'custom')
        self.assertEqual(c.settings.timbre.value(), 'custom')
        self.assertIn('120', c.settings.pack_status.text())
        c.settings.close()
        again = self.make(folder)
        self.assertEqual(again.audio.kind, 'custom')
        self.assertEqual(again.pack_path, Path(folder)/'game.sfz')

    def test_soundfont_bank_offers_its_instruments(self):
        from guitar_player import soundfont
        from guitar_player.sample_preview import TimbrePreview
        from tests import sf2_fixture
        if importlib.util.find_spec('tinysoundfont') is None:
            self.skipTest('tinysoundfont not installed')
        folder = self.enterContext(tempfile.TemporaryDirectory())
        bank = sf2_fixture.write(Path(folder)/'bank.sf2')
        c = Controller(preferences=Preferences(Path(folder)/'prefs.json'),
                       player=Player(driver=KeyboardDriver(MagicMock()), focus_check=lambda: True),
                       audio=TimbrePreview(midi=FakeAudio()), global_hotkeys=False,
                       focus_check=lambda: True, preload_model=False)
        c._error = MagicMock()
        self.addCleanup(lambda: (c.close(), c.window.deleteLater()))
        c.open_settings()
        self.assertTrue(c.settings.instrument_row.isHidden())
        with patch('guitar_player.qt.controller.QFileDialog.getOpenFileName', return_value=(str(bank), '')):
            c.choose_pack()
        self.assertEqual(c.audio.kind, 'custom')
        self.assertIsInstance(c.audio.soundfont, soundfont.SoundFont)
        box = c.settings.instrument
        self.assertFalse(c.settings.instrument_row.isHidden())
        self.assertEqual(box.count(), 2)
        self.assertEqual(box.currentData(), (0, 25))                 # the bank's guitar by default
        self.assertIn('2 种乐器', c.settings.pack_status.text())
        box.setCurrentIndex(0)
        box.activated.emit(0)
        self.assertEqual(c.audio.soundfont.preset, (0, 0))
        self.assertEqual(c.preferences.get_ui()['timbre_preset'], '0:0')
        c.settings.close()
        again = Controller(preferences=Preferences(Path(folder)/'prefs.json'),
                           player=Player(driver=KeyboardDriver(MagicMock()), focus_check=lambda: True),
                           audio=TimbrePreview(midi=FakeAudio()), global_hotkeys=False,
                           focus_check=lambda: True, preload_model=False)
        self.addCleanup(lambda: (again.close(), again.window.deleteLater()))
        self.assertEqual((again.audio.kind, again.audio.soundfont.preset), ('custom', (0, 0)))

    def test_volume_is_matched_and_trimmed_per_instrument(self):
        from guitar_player.sample_preview import TimbrePreview
        from tests import sf2_fixture
        if importlib.util.find_spec('tinysoundfont') is None:
            self.skipTest('tinysoundfont not installed')
        folder = self.enterContext(tempfile.TemporaryDirectory())
        bank = sf2_fixture.write(Path(folder)/'bank.sf2')
        c = Controller(preferences=Preferences(Path(folder)/'prefs.json'),
                       player=Player(driver=KeyboardDriver(MagicMock()), focus_check=lambda: True),
                       audio=TimbrePreview(midi=FakeAudio()), global_hotkeys=False,
                       focus_check=lambda: True, preload_model=False)
        c._error = MagicMock()
        self.addCleanup(lambda: (c.close(), c.window.deleteLater()))
        c.open_settings()
        s = c.settings
        self.assertTrue(s.volume_row.isHidden())                    # default MIDI timbre: no trim
        with patch('guitar_player.qt.controller.QFileDialog.getOpenFileName', return_value=(str(bank), '')):
            c.choose_pack()
        self.assertFalse(s.volume_row.isHidden())
        auto = c.auto_db
        # The slider shows the volume in use: the automatic match.
        self.assertTrue(s.auto_volume.isChecked())
        self.assertEqual(s.volume.value(), round(auto*2))
        self.assertEqual(s.volume_value.text(), f'{auto:+.1f} dB')
        self.assertAlmostEqual(c.audio.current.gain, 10**(auto/20))
        # Moving it sets the volume by hand: the automatic match is unticked.
        s.volume.setValue(round(auto*2)+2)
        self.assertFalse(s.auto_volume.isChecked())
        manual = round(auto*2)/2+1
        self.assertAlmostEqual(c.audio.current.gain, 10**(manual/20))
        self.assertEqual(c.preferences.get_volumes()[f'{bank}|0:25'], manual)
        # Each instrument keeps its own: another one is still automatic.
        c.set_preset((0, 0))
        self.assertTrue(s.auto_volume.isChecked())
        c.set_preset((0, 25))
        self.assertFalse(s.auto_volume.isChecked())
        self.assertEqual(s.volume.value(), round(manual*2))
        # Ticking it again goes back to the automatic value.
        s.auto_volume.setChecked(True)
        self.assertEqual(s.volume.value(), round(auto*2))
        self.assertAlmostEqual(c.audio.current.gain, 10**(auto/20))
        self.assertNotIn(f'{bank}|0:25', c.preferences.get_volumes())
        # Unticking keeps the volume where it is, now held by hand.
        s.auto_volume.setChecked(False)
        self.assertAlmostEqual(c.audio.current.gain, 10**(auto/20))
        self.assertAlmostEqual(c.preferences.get_volumes()[f'{bank}|0:25'], auto)
        s.close()

    def test_bad_pack_keeps_the_default_and_says_why(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        c = self.make(folder)
        c.pack_path = Path(folder)/'bad.sfz'
        c.set_timbre('custom')
        self.assertEqual(c.audio.kind, 'default')
        c._error.assert_called_once()
        self.assertIn('缺少样本', c._error.call_args.args[1])


if __name__ == '__main__':
    unittest.main()
