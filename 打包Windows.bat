@echo off
chcp 65001 >nul
cd /d %~dp0
echo === 安装依赖（首次运行） ===
pip install -r requirements.txt pyinstaller
echo === 冻结 EXE ===
pyinstaller song-keeper.spec --noconfirm
echo.
echo 完成：产物在 dist\song-keeper\ 目录，运行「歌曲优选.exe」
pause
