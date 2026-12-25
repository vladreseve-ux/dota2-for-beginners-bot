@echo off
chcp 65001 >nul
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
    echo [ОШИБКА] Окружение .venv не найдено. Сначала запусти tools\setup_windows.bat.
    echo.
    pause
    exit /b 1
)

call ".venv\Scripts\activate.bat"
python -m scripts.configure_telegram %*

echo.
pause
