#!/usr/bin/env python3
"""Interactive Telegram bot token & profile configurator via Telegram Bot API.

Safely stores TELEGRAM_BOT_TOKEN in .env (using getpass so it isn't echoed) and
applies Russian command menu, short description, and start description.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import re
import shutil
import sys
from pathlib import Path
from typing import Optional, Tuple

from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bot.config import APP_DIR, load_settings
from bot.keyboards.main_menu import (
    BOT_DESCRIPTION,
    BOT_SHORT_DESCRIPTION,
    get_bot_commands,
)

TOKEN_RE = re.compile(r"^\d{6,15}:[A-Za-z0-9_-]{20,}$")


def _configure_console_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def is_valid_token_format(token: str) -> bool:
    return bool(TOKEN_RE.match((token or "").strip()))


def upsert_env_var(env_path: Path, key: str, value: str, example_path: Optional[Path] = None) -> None:
    """Update or append a single KEY=VALUE line in .env without disturbing other variables."""
    if not env_path.exists():
        if example_path and example_path.exists():
            shutil.copyfile(example_path, env_path)
        else:
            env_path.write_text("", encoding="utf-8")

    lines = env_path.read_text(encoding="utf-8").splitlines()
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    replaced = False
    new_lines = []
    for line in lines:
        if not replaced and pattern.match(line):
            new_lines.append(f"{key}={value}")
            replaced = True
        else:
            new_lines.append(line)
    if not replaced:
        new_lines.append(f"{key}={value}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


async def apply_bot_profile(bot: Bot) -> Tuple[str, str]:
    """Verify token via getMe and apply commands, short description, and description."""
    me = await bot.get_me()
    await bot.set_my_commands(get_bot_commands())
    await bot.set_my_short_description(short_description=BOT_SHORT_DESCRIPTION)
    await bot.set_my_description(description=BOT_DESCRIPTION)
    username = me.username or "unknown"
    first_name = me.first_name or ""
    return username, first_name


async def configure_telegram(apply_profile_flag: bool = False, reset_token: bool = False) -> int:
    env_path = APP_DIR / ".env"
    example_path = APP_DIR / ".env.example"

    print("=== Настройка Telegram-бота (Dota 2 Tactical Assistant) ===")
    settings = load_settings()
    token = "" if reset_token else settings.TELEGRAM_BOT_TOKEN.strip()

    if not token:
        print(
            "TELEGRAM_BOT_TOKEN сейчас не задан (см. docs/BOTFATHER_SETUP.md, как получить токен у @BotFather)."
        )
        try:
            entered = getpass.getpass("Вставь токен от @BotFather (ввод скрыт) и нажми Enter: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nОтменено пользователем.")
            return 1

        if not is_valid_token_format(entered):
            print(
                "[ERR] Похоже, формат токена неверный. Токен выглядит примерно так: 123456789:AAH..."
            )
            return 1

        upsert_env_var(env_path, "TELEGRAM_BOT_TOKEN", entered, example_path=example_path)
        token = entered
        print(f"[OK] Токен безопасно сохранён в {env_path} (остальные настройки не затронуты).")

    bot = Bot(token=token)
    try:
        me = await bot.get_me()
        username = me.username or "unknown"
        print(f"\n[OK] Подключение успешно!")
        print(f"  Имя бота : {me.first_name}")
        print(f"  Username : @{username}")
        print(f"  Ссылка   : https://t.me/{username}")

        should_apply = apply_profile_flag
        if not should_apply:
            try:
                ans = input(
                    "\nПрименить русское меню команд и описания профиля в Telegram сейчас? [y/n]: "
                ).strip().lower()
            except (EOFError, KeyboardInterrupt):
                print("\nПропущено.")
                return 0
            should_apply = ans in ("y", "yes", "д", "да")

        if should_apply:
            await bot.set_my_commands(get_bot_commands())
            await bot.set_my_short_description(short_description=BOT_SHORT_DESCRIPTION)
            await bot.set_my_description(description=BOT_DESCRIPTION)
            print("[OK] Меню команд (/start, /match, /hero, /item, /glossary, /reset, /help) обновлено.")
            print("[OK] Описание профиля и экран приветствия применены.")
            print(f"Открой бота на телефоне: https://t.me/{username}")
        else:
            print("Профиль не изменён. Его можно применить позже этой же командой.")
        return 0
    except TelegramUnauthorizedError:
        print(
            "[ERR] Ошибка 401 Unauthorized: Telegram отклонил токен. "
            "Проверь TELEGRAM_BOT_TOKEN в .env или запусти скрипт с флагом --reset-token."
        )
        return 1
    except TelegramNetworkError:
        print(
            "[ERR] Не удалось подключиться к серверам Telegram. Проверь интернет, прокси или VPN."
        )
        return 1
    except Exception as exc:
        print(f"[ERR] Ошибка при настройке Telegram: {type(exc).__name__}")
        return 1
    finally:
        await bot.session.close()


def main() -> int:
    _configure_console_utf8()
    parser = argparse.ArgumentParser(
        description="Интерактивная настройка токена и профиля Telegram-бота через Bot API."
    )
    parser.add_argument(
        "--apply-profile",
        action="store_true",
        help="Применить меню команд и описания без интерактивного подтверждения.",
    )
    parser.add_argument(
        "--reset-token",
        action="store_true",
        help="Запросить и перезаписать TELEGRAM_BOT_TOKEN в .env.",
    )
    args = parser.parse_args()
    return asyncio.run(
        configure_telegram(
            apply_profile_flag=args.apply_profile,
            reset_token=args.reset_token,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
