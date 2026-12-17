@echo off
chcp 65001 >nul
cd /d %~dp0
echo === 安装依赖（首次运行） ===
pip install -r requirements.txt pyinstaller
echo === 冻结 EXE ===
pyinstaller song-keeper.spec --noconfirm
echo.
echo 完成：产物为 dist\音乐标签优选.exe（onefile 单体，内置 Python 环境，双击即可运行）
pause
