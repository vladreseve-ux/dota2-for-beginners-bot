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

if "%~1"=="" (
    echo Запускаю полную проверку настроек, Telegram API, LLM и Vision...
    echo Совет: можно перетащить файл скриншота прямо на check_bot.bat для его разбора!
    echo.
    python -m scripts.check_setup
) else (
    echo Проверяю настройки и прогоняю скриншот: "%~1"
    echo.
    python -m scripts.check_setup --image "%~1"
)

echo.
pause
