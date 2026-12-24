from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import tempfile

from .model import GAMES, OLD_MODES, Config

UI_KEYS = ('colours', 'view', 'source', 'guard', 'hotkeys', 'timbre', 'timbre_path', 'timbre_preset', 'language',
           'game', 'snow_view', 'snow_setup', 'snow_style', 'song_setup', 'floating', 'floating_at', 'window', 'folder')
# How keys are sent, for every song: about the player's game and computer, not about a piece.
KEY_FIELDS = ('hold', 'gap', 'max_delay', 'repeat_interval', 'end_guard')
# Settings saved by earlier development builds stored views by their Chinese names.
OLD_UI = {'view': {'音符': 'notes', '按键': 'keys', '键盘': 'keyboard'}}


def file_hash(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(65536), b''):
            digest.update(block)
    return digest.hexdigest()


class Preferences:
    def __init__(self, path=None):
        base = Path(os.environ.get('APPDATA') or os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')
        self.path = Path(path) if path else base / 'SloppyPlayer' / 'v16.json'

    def language_folder(self):
        """User language files (i18n): added languages, or overrides of built-in ones."""
        return self.path.parent / 'languages'

    def load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def get(self, key):
        entry = self.load().get(key)
        if not isinstance(entry, dict):
            return None
        try:
            if entry.get('mode') in OLD_MODES:
                entry['mode'] = OLD_MODES[entry['mode']]
            if 'game' not in entry:
                # Saved before games were told apart: tuning_offset then counted from standard
                # tuning, where Desert Bus is +1; it is now counted from the game's own tuning.
                entry['tuning_offset'] = entry.get('tuning_offset', 1)-1
            if entry.get('sources') is not None:
                if not isinstance(entry['sources'],list):return None
                entry['sources'] = tuple(entry['sources'])
            return Config(**entry)
        except (ValueError, TypeError):
            return None

    def save(self, key, config):
        data = self.load()
        data[key] = asdict(config)
        self._write(data)

    def get_ui(self):
        entry = self.load().get('__ui__', {})
        if not isinstance(entry, dict):return {}
        return {key:OLD_UI.get(key,{}).get(value,value) for key,value in entry.items()
                if key in UI_KEYS and isinstance(value,str)}

    def save_ui(self, **settings):
        data = self.load()
        data['__ui__'] = {key:value for key,value in settings.items()
                          if key in UI_KEYS and isinstance(value,str)}
        self._write(data)

    def get_keys(self, game):
        """Config fields that apply to every song (KEY_FIELDS), and the game's pitch correction."""
        entry = self.load().get('__keys__', {})
        values = {name: entry.get(name, getattr(Config(), name)) for name in KEY_FIELDS}
        values['tuning_offset'] = entry.get('tuning_offset', {}).get(game, 0)
        return values

    def save_keys(self, config):
        data = self.load()
        tuning = data.get('__keys__', {}).get('tuning_offset', {})
        data['__keys__'] = {**{name: getattr(config, name) for name in KEY_FIELDS},
                            'tuning_offset': {**{game: tuning.get(game, 0) for game in GAMES}, config.game: config.tuning_offset}}
        self._write(data)

    def get_volumes(self):
        """{pack or 'pack|bank:preset': dB set by hand} for the custom listening timbre.
        A pack or instrument that is not listed uses the automatic loudness match."""
        entry = self.load().get('__volume__', {})
        if not isinstance(entry, dict):
            return {}
        return {k: float(v) for k, v in entry.items() if isinstance(k, str) and isinstance(v, (int, float))}

    def save_volume(self, key, db):
        """db: the hand-set volume, or None to go back to the automatic match."""
        data = self.load()
        volumes = data.get('__volume__') if isinstance(data.get('__volume__'), dict) else {}
        if db is None:
            volumes.pop(key, None)
        else:
            volumes[key] = float(db)
        data['__volume__'] = volumes
        self._write(data)

    def get_song_codes(self):
        """{song digest: the game song name last copied for it} (Snowday 曲谱模式): a later
        arrangement with another name has to be imported again."""
        entry = self.load().get('__snow_songs__', {})
        if not isinstance(entry, dict):
            return {}
        return {k: v for k, v in entry.items() if isinstance(k, str) and isinstance(v, str)}

    def save_song_code(self, digest, name):
        data = self.load()
        songs = data.get('__snow_songs__') if isinstance(data.get('__snow_songs__'), dict) else {}
        songs[digest] = name
        data['__snow_songs__'] = songs
        self._write(data)

    def _write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        name = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=self.path.parent,
                                             delete=False, suffix='.tmp') as stream:
                name = stream.name
                json.dump(data, stream, ensure_ascii=False, indent=2)
            os.replace(name, self.path)
        finally:
            if name and os.path.exists(name):
                os.unlink(name)
