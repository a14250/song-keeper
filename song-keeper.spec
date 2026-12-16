# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 冻结配置（Windows 一键打包）。在工程目录下执行：
#   pyinstaller song-keeper.spec --noconfirm
import os
from PyInstaller.utils.hooks import collect_submodules

PROJ = os.path.abspath('.')

hidden = (collect_submodules('mutagen')
          + collect_submodules('musicdl')
          + ['tkinter', 'tkinter.filedialog', 'tkinter.ttk'])
datas = [(os.path.join(PROJ, 'static'), 'static')]

a = Analysis(
    [os.path.join(PROJ, 'app.py')],
    pathex=[PROJ],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'numpy', 'pandas'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name='歌曲优选',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe, a.binaries, a.datas,
    strip=False, upx=True, upx_exclude=[],
    name='song-keeper',
)
