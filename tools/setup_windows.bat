@echo off
chcp 65001 >nul
cd /d "%~dp0.."

echo ==================================================
echo   Установка Dota 2 Tactical Bot (Windows)
echo ==================================================
echo.

set "PYTHON_CMD="
where py >nul 2>&1
if %errorlevel%==0 (
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
    if %errorlevel%==0 set "PYTHON_CMD=py -3"
)

if "%PYTHON_CMD%"=="" (
    where python >nul 2>&1
    if %errorlevel%==0 (
        python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
        if %errorlevel%==0 set "PYTHON_CMD=python"
    )
)

if "%PYTHON_CMD%"=="" (
    if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
        set "PYTHON_CMD=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    ) else if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
        set "PYTHON_CMD=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    )
)

if "%PYTHON_CMD%"=="" (
    echo [ОШИБКА] Не найден Python 3.11 или выше!
    echo Скачай Python с https://www.python.org/downloads/ и при установке отметь "Add python.exe to PATH".
    echo.
    pause
    exit /b 1
)

echo [1/5] Используется Python: %PYTHON_CMD%
%PYTHON_CMD% --version

if not exist ".venv\Scripts\python.exe" (
    echo [2/5] Создаю виртуальное окружение .venv ...
    %PYTHON_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ОШИБКА] Не удалось создать .venv.
        pause
        exit /b 1
    )
) else (
    echo [2/5] Окружение .venv уже существует.
)

echo [3/5] Устанавливаю зависимости из requirements.txt ...
call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ОШИБКА] Не удалось установить зависимости. Проверь подключение к интернету.
    pause
    exit /b 1
)

if not exist ".env" (
    echo [4/5] Создаю .env из .env.example ...
    copy /Y ".env.example" ".env" >nul
    echo       Файл .env создан! Не забудь заполнить в нём ключи API.
) else (
    echo [4/5] Файл .env уже существует (не перезаписываю).
)

echo [5/5] Проверяю базу героев и предметов ...
python -m scripts.validate_data
if errorlevel 1 (
    echo [ВНИМАНИЕ] Валидатор базы обнаружил ошибки — проверь вывод выше.
)

echo.
set /p RUN_CFG="Хочешь сразу ввести токен Telegram и настроить меню бота? [y/N]: "
if /I "%RUN_CFG%"=="y" (
    python -m scripts.configure_telegram
) else if /I "%RUN_CFG%"=="yes" (
    python -m scripts.configure_telegram
) else if /I "%RUN_CFG%"=="д" (
    python -m scripts.configure_telegram
)

echo.
echo Готово! Дальше:
echo   1) Заполни LLM_API_KEY и модель в файле .env (если нужен AI-коуч и скриншоты).
echo   2) Запусти tools\check_bot.bat для самопроверки.
echo   3) Запусти start_bot.bat для работы бота.
echo.
pause
