"""Disposable caches must never turn a successful arrangement into a failure."""
import os
from pathlib import Path
import shutil
import tempfile

from . import __version__

# Per user, outside the program folder (which may not be writable), a folder for each version.
HOME = Path(os.environ.get('LOCALAPPDATA') or os.environ.get('XDG_CACHE_HOME') or Path.home()/'.cache')/'SloppyPlayer'
CACHE_ROOT = HOME/f'cache-{__version__}'


def remove_old_caches():
    """Delete what other versions kept; versions before 1.2 had these three folders."""
    for path in [*HOME.glob('cache-*'), *(HOME/name for name in ('music_features', 'joint_plans', 'snow_songs'))]:
        if path != CACHE_ROOT:
            shutil.rmtree(path, ignore_errors=True)


def save_cache(path, writer, binary=False):
    path = Path(path)
    name = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        options = {} if binary else {'encoding': 'utf8'}
        with tempfile.NamedTemporaryFile('wb' if binary else 'w', dir=path.parent,
                                         delete=False, suffix='.tmp', **options) as stream:
            name = stream.name
            writer(stream)
        os.replace(name, path)
        return True
    except OSError:
        return False
    finally:
        if name:
            try:
                Path(name).unlink(missing_ok=True)
            except OSError:
                pass
