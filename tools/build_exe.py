"""Build a single standalone Windows .exe with PyInstaller.

Run from the project root, using the project venv:

    venv\\Scripts\\python.exe tools\\build_exe.py

The result is dist\\FindTheCat.exe - one file, no Python needed, all assets
bundled. First launch is a little slow because a onefile exe unpacks itself to
a temp folder; subsequent launches are quicker.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    cmd = [
        sys.executable, '-m', 'PyInstaller',
        '--noconfirm', '--onefile', '--windowed',
        '--name', 'FindTheCat',
        '--icon', str(ROOT / 'build_icon.ico'),
        # these packages ship data/binaries that a bare import graph misses
        '--collect-all', 'ursina',
        '--collect-all', 'panda3d',
        '--collect-all', 'panda3d_gltf',
        '--collect-all', 'panda3d_simplepbr',
        # our own art/audio, bundled to _MEIPASS/assets at runtime
        '--add-data', f'{ROOT / "assets"};assets',
        '--distpath', str(ROOT / 'dist'),
        '--workpath', str(ROOT / 'build_pyi'),
        '--specpath', str(ROOT),
        str(ROOT / 'main.py'),
    ]
    print('running:', ' '.join(cmd))
    subprocess.check_call(cmd)
    exe = ROOT / 'dist' / 'FindTheCat.exe'
    print(f'\nBuilt {exe} ({exe.stat().st_size / 1024 / 1024:.0f} MB)')


if __name__ == '__main__':
    main()
