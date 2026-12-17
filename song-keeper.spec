# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 冻结配置（Windows 一键打包，onefile 单体）。在工程目录下执行：
#   pyinstaller song-keeper.spec --noconfirm
import os
from PyInstaller.utils.hooks import collect_submodules

PROJ = os.path.abspath('.')

hidden = (collect_submodules('mutagen')
          + collect_submodules('musicdl')
          + collect_submodules('bs4')
          + collect_submodules('lxml'))
datas = [
    (os.path.join(PROJ, 'static'), 'static'),
    (os.path.join(PROJ, 'tools', 'pickfolder.ps1'), 'tools'),
]

a = Analysis(
    [os.path.join(PROJ, 'app.py')],
    pathex=[PROJ],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'numpy', 'pandas', 'scipy', 'sklearn', 'torch',
              'av', 'ctranslate2', 'whisper', 'librosa', 'onnx', 'soundfile',
              'moviepy', 'PIL', 'pillow'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz, a.scripts, a.binaries, a.datas,
    exclude_binaries=False,
    name='音乐标签优选',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
)
