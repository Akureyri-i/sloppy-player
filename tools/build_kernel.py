"""Build guitar_player/kernel.dll from guitar_player/kernel.cpp with Visual Studio 2022 (or its Build Tools).

  python tools/build_kernel.py

The library ships with the source, so only someone changing kernel.cpp needs a compiler. It
carries the SHA-256 of the source it was built from (tests/test_kernel.py compares them).
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1]/'guitar_player'/'kernel.cpp'


def source_digest(path=SOURCE):
    """The same with either kind of line ending."""
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def main():
    where = Path(os.environ['ProgramFiles(x86)'])/'Microsoft Visual Studio'/'Installer'/'vswhere.exe'
    found = subprocess.run([str(where), '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
                            '-property', 'installationPath'], capture_output=True, text=True, check=True).stdout.strip()
    if not found:
        raise SystemExit('Visual Studio 2022 with the C++ tools is needed (the free Build Tools will do).')
    with tempfile.TemporaryDirectory() as folder:
        script = Path(folder)/'build.bat'
        # Static runtime: no other DLL to ship. /fp:precise without /arch: the same results on every x64 processor.
        script.write_text('@echo off\n'
                          f'call "{found}\\VC\\Auxiliary\\Build\\vcvars64.bat" >nul 2>nul\n'
                          f'cl /nologo /O2 /W3 /EHsc /std:c++17 /utf-8 /fp:precise /MT /LD /DKERNEL_SOURCE={source_digest()} "{SOURCE}" '
                          '/Fe:kernel.dll /link /OPT:REF /OPT:ICF /Brepro\n', encoding='mbcs')
        subprocess.run(['cmd', '/c', str(script)], cwd=folder, check=True)
        shutil.copy(Path(folder)/'kernel.dll', SOURCE.with_name('kernel.dll'))
    print(f"kernel.dll: {SOURCE.with_name('kernel.dll').stat().st_size/1000:.0f} KB")


if __name__ == '__main__':
    main()
