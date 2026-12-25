@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ОШИБКА] Окружение .venv не найдено. Сначала запусти tools\setup_windows.bat.
    echo.
    pause
    exit /b 1
)

if not exist ".env" (
    echo [ОШИБКА] Файл .env не найден!
    echo Запусти tools\setup_windows.bat, затем заполни TELEGRAM_BOT_TOKEN (или запусти tools\configure_telegram.bat).
    echo.
    pause
    exit /b 1
)

call ".venv\Scripts\activate.bat"
echo Запуск Dota 2 Tactical Bot... (Для остановки нажми Ctrl+C)
echo.
python -m bot.main

echo.
echo Бот остановлен.
pause
