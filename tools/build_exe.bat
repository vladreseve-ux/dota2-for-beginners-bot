@echo off
chcp 65001 >nul
cd /d "%~dp0.."

echo ==================================================
echo   Сборка DotaBot.exe (PyInstaller --onedir)
echo ==================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ОШИБКА] Окружение .venv не найдено. Сначала запусти tools\setup_windows.bat.
    echo.
    pause
    exit /b 1
)

call ".venv\Scripts\activate.bat"

python -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo Устанавливаю PyInstaller в .venv ...
    python -m pip install pyinstaller
    if errorlevel 1 (
        echo [ОШИБКА] Не удалось установить PyInstaller.
        pause
        exit /b 1
    )
)

echo Запускаю сборку dist\DotaBot\DotaBot.exe ...
pyinstaller --noconfirm --clean --onedir --console ^
    --name DotaBot ^
    --collect-submodules aiogram ^
    --collect-submodules pydantic_settings ^
    --collect-submodules openai ^
    --collect-submodules httpx ^
    --collect-submodules aiosqlite ^
    bot\main.py

if errorlevel 1 (
    echo [ОШИБКА] Сборка не удалась. Смотри ошибки выше.
    pause
    exit /b 1
)

echo Копирую папку data\ рядом с DotaBot.exe ...
if not exist "dist\DotaBot\data\cache" mkdir "dist\DotaBot\data\cache"
copy /Y "data\heroes.json" "dist\DotaBot\data\" >nul
copy /Y "data\items.json" "dist\DotaBot\data\" >nul
copy /Y "data\neutral_items.json" "dist\DotaBot\data\" >nul
copy /Y "data\counter_matrix.json" "dist\DotaBot\data\" >nul
copy /Y "data\glossary_ru.json" "dist\DotaBot\data\" >nul
copy /Y "data\system_prompt.txt" "dist\DotaBot\data\" >nul
copy /Y "data\vision_prompt.txt" "dist\DotaBot\data\" >nul
copy /Y ".env.example" "dist\DotaBot\" >nul

echo.
echo ==================================================
echo   Сборка готова: dist\DotaBot\DotaBot.exe
echo ==================================================
echo ВАЖНО: В целях безопасности файл .env НЕ скопирован автоматически!
echo Перед запуском DotaBot.exe скопируй свой .env вручную в папку:
echo   dist\DotaBot\.env
echo (Не передавай папку dist\DotaBot другим людям, если положил туда свой .env!)
echo.
pause
