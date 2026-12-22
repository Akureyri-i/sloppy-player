"""Installing the analysis model: from a file or a download, checked before it replaces
anything; removing it; the hint in the main window. A small stand-in file plays the
encoder (its size and SHA-256 are patched in); nothing is fetched from the internet.
"""
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from guitar_player import music_model
from guitar_player.arrange import arrange
from guitar_player.model import Config
from tests.test_core import note, song

CONTENT = bytes(range(256))*9000          # 2.3 MB: several chunks


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        self.program, self.user = root/'program', root/'user'
        self.program.mkdir()
        self.source = root/'encoder.onnx'
        self.source.write_bytes(CONTENT)
        for name, value in (('MODEL_DIR', self.program), ('USER_MODEL_DIR', self.user), ('ENCODER_BYTES', len(CONTENT)),
                            ('ENCODER_SHA256', hashlib.sha256(CONTENT).hexdigest()), ('_backend', object())):
            patcher = patch.object(music_model, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        self.folder.cleanup()

    def install(self, source, cancelled=lambda: False):
        steps = []
        music_model.install_encoder(source, lambda done, total: steps.append((done, total)), cancelled)
        return steps

    def test_a_matching_file_installs_and_can_be_removed(self):
        self.assertIsNone(music_model.model_source())
        self.assertIsNone(music_model.encoder_file())
        steps = self.install(self.source)
        self.assertEqual(steps[-1], (len(CONTENT), len(CONTENT)))
        self.assertGreater(len(steps), 1)
        self.assertEqual((self.user/'encoder.onnx').read_bytes(), CONTENT)
        self.assertEqual(music_model.model_source(), 'user')
        self.assertEqual(music_model.encoder_file(), self.user/'encoder.onnx')
        self.assertIsNone(music_model._backend)          # the next analysis loads it
        self.assertEqual([p.name for p in self.user.iterdir()], ['encoder.onnx'])
        music_model.remove_encoder()
        self.assertIsNone(music_model.model_source())

    def test_the_program_folder_comes_first(self):
        (self.program/'encoder.onnx').write_bytes(b'bundled')
        self.install(self.source)
        self.assertEqual(music_model.model_source(), 'program')
        self.assertEqual(music_model.encoder_file(), self.program/'encoder.onnx')

    def test_another_file_is_refused_and_keeps_the_installed_one(self):
        self.install(self.source)
        other = self.source.with_name('other.onnx')
        other.write_bytes(CONTENT[:-1]+b'x')
        with self.assertRaises(ValueError):
            self.install(other)
        self.assertEqual((self.user/'encoder.onnx').read_bytes(), CONTENT)
        self.assertEqual([p.name for p in self.user.iterdir()], ['encoder.onnx'])

    def test_cancelling_leaves_nothing(self):
        with self.assertRaises(music_model.InstallCancelled):
            self.install(self.source, cancelled=lambda: True)
        self.assertEqual(list(self.user.iterdir()), [])

    def test_download(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Length', str(len(CONTENT)))
                self.end_headers()
                self.wfile.write(CONTENT)

            def log_message(self, *_):
                pass
        server = HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.install(f'http://127.0.0.1:{server.server_port}/encoder.onnx')
        self.assertEqual(music_model.model_source(), 'user')

    def test_a_failed_download_is_an_os_error(self):
        class Refusing(BaseHTTPRequestHandler):                         # answers 501
            def log_message(self, *_):
                pass
        server = HTTPServer(('127.0.0.1', 0), Refusing)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with self.assertRaises(OSError):
            self.install(f'http://127.0.0.1:{server.server_port}/encoder.onnx')
        self.assertIsNone(music_model.model_source())


class HintTest(unittest.TestCase):
    """The main window offers the model only where it would have taken part."""

    def would_help(self, a, source=None):
        from guitar_player.qt.controller import Controller
        with patch.object(music_model, 'model_source', return_value=source):
            return Controller._model_would_help(a)

    def test_hint(self):
        def unavailable(*_, **__):
            raise music_model.ModelUnavailable('not installed')
        wide = song([note(i, 30+(i*7) % 66, i*.25) for i in range(24)])          # needs octave moves
        with tempfile.TemporaryDirectory() as folder, patch('guitar_player.joint.CACHE_ROOT', Path(folder)), \
                patch('guitar_player.joint.get_features', unavailable), patch('guitar_player.guitarize.get_features', unavailable):
            auto = arrange(wide, Config())
            guitar = arrange(wide, Config(mode='guitar'))
        self.assertTrue(self.would_help(auto))
        self.assertTrue(self.would_help(guitar))
        self.assertFalse(self.would_help(auto, source='user'))
        in_range = arrange(song([note(i, 60+i % 5, i*.25) for i in range(8)]), Config())
        self.assertFalse(self.would_help(in_range))           # played as written: no model needed
        self.assertFalse(self.would_help(arrange(wide, Config(arranger='legacy'))))


class InstallerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from guitar_player.qt.app import application
        cls.app = application()

    def test_signals(self):
        from guitar_player.qt.modelinstall import Installer
        events = []
        installer = Installer()
        installer.installed.connect(lambda: events.append('installed'))
        installer.failed.connect(events.append)
        with tempfile.TemporaryDirectory() as folder, patch.object(music_model, 'USER_MODEL_DIR', Path(folder)/'user'), \
                patch.object(music_model, 'ENCODER_BYTES', 3), \
                patch.object(music_model, 'ENCODER_SHA256', hashlib.sha256(b'abc').hexdigest()):
            source = Path(folder)/'encoder.onnx'
            for content in (b'abd', b'abc'):
                source.write_bytes(content)
                installer.start(source)
                deadline = time.monotonic()+5
                while installer.running() or len(events) < (1 if content == b'abd' else 2):
                    self.app.processEvents()
                    self.assertLess(time.monotonic(), deadline)
        self.assertEqual(events[1], 'installed')
        self.assertTrue(events[0] and events[0] != 'installed')      # why the first file was refused


if __name__ == '__main__':
    unittest.main()
