"""Build the Windows release: a portable folder with SloppyPlayer.exe, zipped.

Run from the repository root in an environment of its own, so that nothing else is collected:

  python -m venv .venv-build
  .venv-build/Scripts/python -m pip install -r requirements.txt pyinstaller==6.22.3
  .venv-build/Scripts/python -m pip install --force-reinstall --no-deps --no-binary numpy
      -C setup-args=-Dblas=none -C setup-args=-Dlapack=none -C setup-args=-Dallow-noblas=true numpy==2.5.4
  .venv-build/Scripts/python tools/build_exe.py [--documents <folder with README.md, LICENSE, ...>]

The third line builds NumPy without OpenBLAS (it takes Visual Studio's compiler): the player
has no use for it, and the program is 20 MB smaller. The usual NumPy works too.

Writes dist/SloppyPlayer-<version>-win64.zip, with 7-Zip where it is installed (a little
smaller). The Qt libraries stay separate DLLs in the folder, so they can be replaced (LGPL).
The license texts of every bundled package are copied to licenses/.
"""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from guitar_player import __version__  # noqa: E402

# Not used by the player; kept out even where they are installed. The models run on ONNX
# Runtime; PyTorch and what belongs to it is only for exporting and training. The rest is
# what other packages use for their own tools and tests, and the parts of Python for networking
# and other processes: the program never goes online.
EXCLUDED = ('torch', 'transformers', 'safetensors', 'tokenizers', 'huggingface_hub', 'sympy', 'networkx', 'onnx',
            'scipy', 'pandas', 'pyaudio', 'tkinter', 'matplotlib', 'IPython', 'pytest', 'lxml', 'soundcard', 'PySide6.QtNetwork',
            'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtPdf', 'PySide6.QtOpenGL',
            'numpy.random', 'numpy.f2py', 'numpy.testing', 'onnxruntime.tools', 'onnxruntime.transformers',
            'onnxruntime.quantization', 'onnxruntime.datasets', 'setuptools', 'pkg_resources', 'yaml', 'requests',
            'unittest', 'doctest', 'pydoc', 'pdb', 'xmlrpc', 'sqlite3',
            'ssl', '_ssl', '_hashlib', 'asyncio', '_asyncio', '_overlapped', 'multiprocessing', '_multiprocessing')
# Files PyInstaller collects along with the packages that the player never loads.
UNUSED = ('PySide6/opengl32sw.dll',              # OpenGL in software: the windows are drawn without OpenGL
          'PySide6/Qt6Network.dll', 'PySide6/plugins/generic', 'PySide6/plugins/networkinformation',
          'PySide6/plugins/tls', 'PySide6/plugins/styles',        # the program uses Qt's own Fusion style
          'onnxruntime/capi/onnxruntime.dll',    # for C programs; Python's module has ONNX Runtime inside
          'ucrtbase.dll')                        # part of Windows since Windows 10
# The READMEs are for the repository page (their images are not in the zip).
DOCUMENTS = ('LICENSE', 'THIRD_PARTY.md', 'USER_GUIDE.md', 'USER_GUIDE.zh-CN.md', 'CHANGELOG.md')


def write_icon(path, app=None):
    """A Windows .ico with the logo at 16-256 px, each stored as PNG."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtWidgets import QApplication
    from guitar_player.qt.widgets import app_icon
    app = app or QApplication.instance() or QApplication([])   # pixmaps need an application
    icon, images = app_icon(), []
    for size in (16, 24, 32, 48, 64, 128, 256):
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.WriteOnly)
        icon.pixmap(size, size).save(buffer, 'PNG')
        images.append((size, bytes(data)))
    header = struct.pack('<HHH', 0, 1, len(images))
    offset, entries = 6+16*len(images), b''
    for size, png in images:
        entries += struct.pack('<BBBBHHII', size % 256, size % 256, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
    path.write_bytes(header+entries+b''.join(png for _, png in images))


def bundled_distributions(internal, pyz_toc):
    """Installed distributions with any module in the build: a folder in _internal or a
    module in the PYZ archive (pure-Python packages)."""
    present = {p.name.split('.')[0].lower() for p in internal.iterdir()}
    present |= {m.split('.')[0].lower() for m in re.findall(r"\('([\w.]+)',", pyz_toc.read_text(encoding='utf-8'))}
    found = []
    for dist in importlib.metadata.distributions():
        tops = (dist.read_text('top_level.txt') or '').split()
        tops = tops or {Path(str(f)).parts[0].removesuffix('.py') for f in dist.files or ()
                        if str(f).endswith('.py') and '.dist-info' not in str(f)}
        if any(t.lower() in present for t in tops):
            found.append(dist)
    return sorted(found, key=lambda d: d.metadata['Name'].lower())


def license_of(dist):
    m = dist.metadata
    classifiers = [c.split('::')[-1].strip() for c in m.get_all('Classifier') or () if c.startswith('License')]
    return m.get('License-Expression') or ', '.join(classifiers) or (m.get('License') or '').partition('\n')[0][:80]


def copy_licenses(dists, target):
    """licenses/<name-version>/ with each package's license files, and an index."""
    target.mkdir()
    index = ['Packages in this build, their licenses, and the license files they ship.', '']
    for dist in dists:
        name = f"{dist.metadata['Name']}-{dist.version}"
        index.append(f'{name}: {license_of(dist)}')
        for f in dist.files or ():
            if any(k in f.name.upper() for k in ('LICENSE', 'LICENCE', 'COPYING', 'NOTICE', 'AUTHORS')):
                source = Path(dist.locate_file(f))
                if source.is_file():
                    (target/name).mkdir(exist_ok=True)
                    shutil.copy(source, target/name/source.name)
    index += ['', 'Python 3.12: PSF License (python312.dll and the standard library).',
              'Qt 6 (in PySide6): LGPL-3.0; the Qt DLLs in _internal/PySide6 can be replaced.',
              'PyInstaller bootloader (SloppyPlayer.exe): GPL-2.0 with the bootloader exception.']
    (target/'README.txt').write_text('\n'.join(index)+'\n', encoding='utf-8')


def trim(internal):
    """Take out of the build what the player never loads."""
    for name in UNUSED:
        path = internal/name
        shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
    languages = {'qtbase_'+f.stem.replace('-', '_') for f in (ROOT/'guitar_player'/'locales').glob('*.json')}
    for path in (*internal.glob('api-ms-win-*.dll'),
                 *(p for p in (internal/'PySide6'/'plugins'/'platforms').glob('*') if p.name != 'qwindows.dll'),
                 *(p for p in (internal/'PySide6'/'plugins'/'imageformats').glob('*') if p.name != 'qsvg.dll'),
                 *(p for p in (internal/'PySide6'/'translations').glob('*') if p.stem not in languages)):
        path.unlink()
    # One copy of the C++ runtime for everything, next to python312.dll.
    for path in [*internal.glob('*/MSVCP140*.dll'), *internal.glob('*/VCRUNTIME140*.dll')]:
        path.unlink() if (internal/path.name).exists() else path.rename(internal/path.name)


def missing_libraries(folder):
    """C++ runtime libraries some file of the build needs and the build does not have (every
    computer has Windows' own, but not these)."""
    import pefile
    present, missing = {p.name.lower() for p in folder.rglob('*') if p.is_file()}, set()
    for path in folder.rglob('*'):
        if path.suffix.lower() in ('.dll', '.pyd', '.exe'):
            image = pefile.PE(str(path), fast_load=True)
            image.parse_data_directories([pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_IMPORT']])
            names = {e.dll.decode().lower() for e in getattr(image, 'DIRECTORY_ENTRY_IMPORT', ())}
            missing |= {f'{n} (for {path.name})' for n in names if re.match('msvcp|vcruntime|concrt|vcomp', n) and n not in present}
    return sorted(missing)


def self_check(exe, work):
    """Run the built program on a score wider than the guitar: it must arrange it for both
    games, with the model."""
    import mido
    song = mido.MidiFile()
    track = mido.MidiTrack()
    song.tracks.append(track)
    for k in range(48):
        pitch = 30+(k*7) % 66                 # 30..95: needs octave moves, so the model runs
        track += [mido.Message('note_on', note=pitch, velocity=80, time=0 if k == 0 else 120),
                  mido.Message('note_off', note=pitch, velocity=0, time=240)]
    song.save(work/'check.mid')
    env = dict(os.environ, APPDATA=str(work/'appdata'), LOCALAPPDATA=str(work/'localappdata'))
    for game in ('desert_bus', 'snow_day'):
        subprocess.run([str(exe), '--analyze', str(work/'check.mid'), '--game', game, '--report', str(work/'check.json')], env=env, check=True)
        analysis = json.loads((work/'check.json').read_text(encoding='utf-8'))['stats']['analysis']
        if not analysis['model_used']:
            raise SystemExit(f"The built program did not use the model: {analysis['fallback_reason']}")
    print('self-check: arranges for both games, with the model')


def pack(folder, archive):
    """The folder as a ZIP, with archive's name as its only top folder."""
    archive.unlink(missing_ok=True)
    seven_zip = shutil.which('7z') or Path(os.environ.get('ProgramFiles', ''))/'7-Zip'/'7z.exe'
    if Path(seven_zip).is_file():
        named = shutil.copytree(folder, folder.parent/archive.stem)       # 7-Zip keeps the folder's own name
        subprocess.run([str(seven_zip), 'a', '-tzip', '-mx=9', '-mfb=258', '-mpass=15', str(archive), str(named)], stdout=subprocess.DEVNULL, check=True)
        return
    with ZipFile(archive, 'w', ZIP_DEFLATED, compresslevel=9) as z:
        for path in sorted(folder.rglob('*')):
            if path.is_file():
                z.write(path, f'{archive.stem}/{path.relative_to(folder).as_posix()}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT/'dist')
    parser.add_argument('--documents', type=Path, default=ROOT)
    args = parser.parse_args()
    import PyInstaller.__main__
    from guitar_player.music_model import MODEL_FILES
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:      # a virus scanner may still hold a file
        work = Path(work)
        write_icon(work/'icon.ico')
        options = ['--noconfirm', '--clean', '--onedir', '--windowed', '--name', 'SloppyPlayer',
                   '--icon', str(work/'icon.ico'), '--distpath', str(work/'dist'), '--workpath', str(work/'build'),
                   '--specpath', str(work), '--paths', str(ROOT),
                   '--add-binary', f"{ROOT/'guitar_player'/'kernel.dll'};guitar_player",
                   '--add-data', f"{ROOT/'guitar_player'/'locales'};guitar_player/locales",
                   '--add-data', f"{ROOT/'guitar_player'/'qt'/'logo.svg'};guitar_player/qt"]
        for module in EXCLUDED:
            options += ['--exclude-module', module]
        for file in MODEL_FILES:
            options += ['--add-data', f"{ROOT/'models'/'m2bert'/file};models/m2bert"]
        # Another Python's CUDA libraries on PATH would be collected too; the CPU build needs none.
        os.environ['PATH'] = os.pathsep.join(p for p in os.environ['PATH'].split(os.pathsep)
                                             if 'nvidia' not in p.lower() and 'cuda' not in p.lower())
        PyInstaller.__main__.run(options + [str(ROOT/'launch.py')])
        folder = work/'dist'/'SloppyPlayer'
        trim(folder/'_internal')
        missing = missing_libraries(folder)
        if missing:
            raise SystemExit('Not in the build: '+', '.join(missing))
        self_check(folder/'SloppyPlayer.exe', work)
        copy_licenses(bundled_distributions(folder/'_internal', work/'build'/'SloppyPlayer'/'PYZ-00.toc'), folder/'licenses')
        for document in DOCUMENTS:
            if (args.documents/document).is_file():
                shutil.copy(args.documents/document, folder/document)
        size, files = sum(p.stat().st_size for p in folder.rglob('*') if p.is_file()), sum(p.is_file() for p in folder.rglob('*'))
        args.out.mkdir(parents=True, exist_ok=True)
        archive = args.out.resolve()/f'SloppyPlayer-{__version__}-win64.zip'
        pack(folder, archive)
        print(f'{archive.name}: {archive.stat().st_size/1e6:.1f} MB zipped, {size/1e6:.1f} MB unpacked, {files} files')


if __name__ == '__main__':
    main()
