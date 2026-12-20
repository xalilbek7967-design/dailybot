@echo off
cd /d "%~dp0"
if not exist ".env" (
    echo [XATO] .env fayli topilmadi! .env.example faylidan nusxa olib BOT_TOKEN ni yozing.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" main.py
pause
