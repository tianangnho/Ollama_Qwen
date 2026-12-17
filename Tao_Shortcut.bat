@echo off
rem Tao shortcut "Qwen Offline" ngoai Desktop va trong Start Menu
cd /d "%~dp0"
python "%~dp0app.py" --shortcut
pause
