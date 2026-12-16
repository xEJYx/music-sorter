# PyInstaller spec для portable-сборки Music Sorter.
# Сборка:  uv run pyinstaller build/music-sorter.spec
# Результат: dist/music-sorter.exe (onefile, windowed, иконка, lang/ вшит).
import sys
from pathlib import Path

PROJECT_ROOT = Path(SPECPATH).parent  # noqa: F821

block_cipher = None

a = Analysis(  # noqa: F821
    [str(Path(SPECPATH) / 'entry.py')],  # noqa: F821
    pathex=[str(PROJECT_ROOT)],
    binaries=[],
    datas=[(str(PROJECT_ROOT / 'lang'), 'lang')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='music-sorter',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(PROJECT_ROOT / 'assets' / 'icon.ico'),
)
