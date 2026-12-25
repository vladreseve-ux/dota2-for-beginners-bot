#!/usr/bin/env python3
"""Self-diagnostic script for .env, data files, Telegram API, text LLM, and vision pipeline.

Never prints API keys, bot tokens, or base64 image payloads.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import mimetypes
import sys
import time
from pathlib import Path
from typing import Optional, Tuple

import httpx
from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI, RateLimitError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bot.config import APP_DIR, Settings, load_settings
from bot.services.knowledge_base import KnowledgeBase
from bot.services.storage import MatchContext
from bot.services.vision import VisionService

REQUIRED_DATA_FILES = [
    "heroes.json",
    "items.json",
    "neutral_items.json",
    "counter_matrix.json",
    "glossary_ru.json",
    "system_prompt.txt",
    "vision_prompt.txt",
]

# Valid 1x1 transparent PNG in bytes for lightweight vision capability probe
MINIMAL_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)

EXT_TO_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def _configure_console_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _explain_http_error(status_code: int, service_name: str) -> str:
    if status_code == 401:
        return f"{service_name}: ошибка 401 (неверный токен/API-ключ или ключ отозван)."
    if status_code == 403:
        return f"{service_name}: ошибка 403 (доступ запрещён — проверь права ключа или регион/VPN)."
    if status_code == 404:
        return f"{service_name}: ошибка 404 (неверный URL или название модели не найдено у провайдера)."
    if status_code == 429:
        return f"{service_name}: ошибка 429 (исчерпан лимит запросов или закончился баланс API)."
    if status_code >= 500:
        return f"{service_name}: ошибка сервера {status_code} (временный сбой на стороне провайдера)."
    return f"{service_name}: HTTP ошибка {status_code}."


async def check_telegram_api(token: str) -> Tuple[bool, str]:
    if not token.strip():
        return False, "TELEGRAM_BOT_TOKEN не задан в .env."
    url = f"https://api.telegram.org/bot{token.strip()}/getMe"
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.get(url)
        dt = time.perf_counter() - t0
        if resp.status_code != 200:
            return False, _explain_http_error(resp.status_code, "Telegram API")
        data = resp.json()
        if not data.get("ok"):
            return False, "Telegram API вернул неуспешный ответ. Проверь TELEGRAM_BOT_TOKEN."
        me = data.get("result") or {}
        username = me.get("username") or "unknown"
        first_name = me.get("first_name") or ""
        return True, f"OK ({dt:.2f}s) -> @{username} ({first_name}) | https://t.me/{username}"
    except httpx.TimeoutException:
        return False, "Telegram API: превышен таймаут ожидания (проверь интернет или прокси/VPN)."
    except httpx.NetworkError:
        return False, "Telegram API: нет соединения с сетью (проверь интернет/файрвол)."
    except Exception as exc:
        return False, f"Telegram API: непредвиденная ошибка ({type(exc).__name__})."


async def check_text_llm(settings: Settings) -> Tuple[bool, str]:
    if not settings.has_llm:
        return False, "LLM_API_KEY или LLM_MODEL не заданы — бот будет работать только на локальной базе и counter_engine."

    client = AsyncOpenAI(
        api_key=settings.LLM_API_KEY.strip(),
        base_url=settings.LLM_BASE_URL.strip(),
        timeout=float(settings.LLM_TIMEOUT_SECONDS),
        max_retries=0,
    )
    t0 = time.perf_counter()
    try:
        resp = await client.chat.completions.create(
            model=settings.LLM_MODEL.strip(),
            messages=[
                {"role": "system", "content": "Ответь одной короткой фразой на русском языке (до 10 слов)."},
                {"role": "user", "content": "Что такое БКБ в Dota 2?"},
            ],
            temperature=0.2,
            max_tokens=60,
        )
        dt = time.perf_counter() - t0
        reply = (resp.choices[0].message.content or "").strip() if resp.choices else ""
        if not reply:
            return False, f"Текстовая LLM ответила пустой строкой ({dt:.2f}s)."
        short_reply = reply.replace("\n", " ")[:120]
        return True, f"OK ({dt:.2f}s) | Модель: {settings.LLM_MODEL} | Ответ: «{short_reply}»"
    except APITimeoutError:
        return False, f"Текстовая LLM: таймаут ({settings.LLM_TIMEOUT_SECONDS}s). Проверь интернет или увеличь LLM_TIMEOUT_SECONDS."
    except RateLimitError:
        return False, _explain_http_error(429, "Текстовая LLM")
    except APIConnectionError:
        return False, "Текстовая LLM: не удалось подключиться к LLM_BASE_URL (проверь сеть и адрес API)."
    except APIStatusError as exc:
        return False, _explain_http_error(exc.status_code, "Текстовая LLM")
    except Exception as exc:
        return False, f"Текстовая LLM: ошибка ({type(exc).__name__})."
    finally:
        await client.close()


async def check_vision_pipeline(
    settings: Settings,
    kb: KnowledgeBase,
    image_path: Optional[Path] = None,
    caption: str = "",
) -> Tuple[bool, str]:
    if not settings.ENABLE_VISION:
        return True, "Отключено флагом ENABLE_VISION=false (пропущено)."
    if not settings.has_vision:
        return False, "Vision не настроен: не заданы VISION_API_KEY/VISION_MODEL и не удалось унаследовать от LLM_*."

    vision = VisionService(
        api_key=settings.effective_vision_api_key,
        base_url=settings.effective_vision_base_url,
        model=settings.effective_vision_model,
        enabled=True,
        timeout_seconds=settings.VISION_TIMEOUT_SECONDS,
    )
    try:
        if image_path is not None:
            if not image_path.exists():
                return False, f"Файл скриншота не найден: {image_path}"
            max_bytes = settings.VISION_MAX_IMAGE_MB * 1024 * 1024
            img_bytes = image_path.read_bytes()
            if len(img_bytes) > max_bytes:
                return False, f"Файл больше лимита {settings.VISION_MAX_IMAGE_MB} МБ."
            ext = image_path.suffix.lower()
            mime = EXT_TO_MIME.get(ext) or mimetypes.guess_type(str(image_path))[0] or "image/png"
            if mime not in ("image/png", "image/jpeg", "image/webp"):
                return False, f"Неподдерживаемый формат файла ({ext}). Используй PNG, JPG или WEBP."

            t0 = time.perf_counter()
            vr = await vision.analyze_image(img_bytes, mime, kb, user_caption=caption)
            dt = time.perf_counter() - t0
            if vr.error_message:
                return False, f"Ошибка vision ({dt:.2f}s): {vr.error_message}"

            print(f"\n--- Результат разбора скриншота ({dt:.2f}s) ---")
            if vr.raw_json is not None:
                print("Распознанный JSON:")
                print(json.dumps(vr.raw_json, ensure_ascii=False, indent=2))

            print("\nСверенные ID с базой:")
            print(f"  screen_type : {vr.screen_type} (confidence={vr.confidence})")
            print(f"  game_minute : {vr.game_minute}")
            print(f"  my_hero     : {vr.my_hero.entity_id if vr.my_hero else None}")
            print(f"  allies      : {vr.confident_ally_ids()}")
            print(f"  enemies     : {vr.confident_enemy_ids()}")
            print(f"  my_items    : {vr.confident_my_item_ids()}")
            print(f"  enemy_items : {vr.confident_enemy_items_map()}")
            if vr.unmatched_names:
                print(f"  unmatched   : {vr.unmatched_names}")
            if vr.warnings:
                print(f"  warnings    : {vr.warnings}")

            # Run counter_engine + fallback / advice summary
            flat_enemy_items = [i for lst in vr.confident_enemy_items_map().values() for i in lst]
            ctx = MatchContext(
                user_id=0,
                my_hero=vr.my_hero.entity_id if (vr.my_hero and vr.my_hero.is_confident) else None,
                role=vr.detected_role_hint,
                enemies=vr.confident_enemy_ids(),
                allies=vr.confident_ally_ids(),
                my_items=vr.confident_my_item_ids(),
                enemy_items=vr.confident_enemy_items_map(),
                game_minute=vr.game_minute,
                last_mode=vr.suggested_mode(),
            )
            analysis = kb.counter_engine.analyze(
                enemy_hero_ids=ctx.enemies,
                enemy_item_ids=flat_enemy_items,
                my_role=ctx.role,
                my_hero_id=ctx.my_hero,
                my_items=ctx.my_items,
            )
            advice = kb.format_fallback_advice(
                ctx,
                ctx.last_mode,
                analysis,
                reason_note="Предпросмотр тактического совета (counter_engine):",
            )
            print("\n" + advice)
            return True, f"OK ({dt:.2f}s) | screen_type={vr.screen_type} | enemies={len(ctx.enemies)}"

        # Without --image: lightweight probe on 1x1 PNG to verify vision support
        t0 = time.perf_counter()
        vr = await vision.analyze_image(MINIMAL_PNG_BYTES, "image/png", kb)
        dt = time.perf_counter() - t0
        if vr.error_message:
            return False, f"Vision-проба не прошла ({dt:.2f}s): {vr.error_message}"
        return True, f"OK ({dt:.2f}s) | Модель {settings.effective_vision_model} принимает изображения и вернула валидный JSON (screen_type={vr.screen_type})."
    finally:
        await vision.close()


async def run_diagnostics(image_arg: Optional[str], caption: str, skip_network: bool) -> int:
    print("=== Самодиагностика Dota 2 Tactical Bot ===")
    print(f"Папка приложения: {APP_DIR}")

    issues = 0

    # 1. Check .env presence
    env_file = APP_DIR / ".env"
    if env_file.exists():
        print("[OK] Файл .env найден.")
    else:
        print("[WARN] Файл .env не найден! Скопируй .env.example в .env и заполни ключи.")
        issues += 1

    # 2. Check data/ files
    data_dir = APP_DIR / "data"
    missing_data = [name for name in REQUIRED_DATA_FILES if not (data_dir / name).exists()]
    if missing_data:
        print(f"[ERR] В data/ не хватает файлов: {', '.join(missing_data)}")
        return 1
    kb = KnowledgeBase(data_dir)
    print(
        f"[OK] База data/ загружена: героев={len(kb.heroes)}, предметов={len(kb.items)}, "
        f"нейтралок={len(kb.neutral_items)}, тегов={len(kb.counter_matrix)}, словарь={len(kb.glossary)}."
    )

    # 3. Inspect settings (never print secrets!)
    settings = load_settings()
    token_state = "задан" if settings.TELEGRAM_BOT_TOKEN.strip() else "ПУСТО"
    llm_state = f"задан (модель: {settings.LLM_MODEL or 'ПУСТО'}, url: {settings.LLM_BASE_URL})" if settings.LLM_API_KEY.strip() else "ПУСТО (режим локальной базы)"
    vis_inherited = not settings.VISION_API_KEY.strip() and not settings.VISION_MODEL.strip()
    vis_source = "унаследован от LLM_*" if vis_inherited else "отдельные VISION_*"
    print(f"[INFO] TELEGRAM_BOT_TOKEN: {token_state}")
    print(f"[INFO] Текстовый LLM: {llm_state}")
    print(
        f"[INFO] Vision: enabled={settings.ENABLE_VISION}, модель={settings.effective_vision_model or 'ПУСТО'} ({vis_source})"
    )

    if skip_network:
        print("\n[INFO] Сетевые проверки пропущены (--offline).")
        return 0 if issues == 0 else 1

    # 4. Telegram getMe
    print("\n1) Проверка Telegram Bot API (getMe)...")
    ok_tg, msg_tg = await check_telegram_api(settings.TELEGRAM_BOT_TOKEN)
    print(f"   [{'OK' if ok_tg else 'ERR'}] {msg_tg}")
    if not ok_tg:
        issues += 1

    # 5. Text LLM test
    print("\n2) Проверка текстовой LLM...")
    ok_llm, msg_llm = await check_text_llm(settings)
    print(f"   [{'OK' if ok_llm else 'WARN'}] {msg_llm}")

    # 6. Vision check or real screenshot test
    print("\n3) Проверка Vision-пайплайна...")
    img_path = Path(image_arg).expanduser().resolve() if image_arg else None
    ok_vis, msg_vis = await check_vision_pipeline(settings, kb, image_path=img_path, caption=caption)
    print(f"   [{'OK' if ok_vis else 'WARN'}] {msg_vis}")

    print("\n=== Итог диагностики ===")
    if ok_tg and (ok_llm or not settings.LLM_API_KEY.strip()) and (ok_vis or not settings.ENABLE_VISION):
        print("Готово к запуску бота!")
        return 0
    print("Есть замечания — смотри пункты выше перед запуском бота.")
    return 1 if not ok_tg else 0


def main() -> int:
    _configure_console_utf8()
    parser = argparse.ArgumentParser(
        description="Проверка настроек, базы данных, Telegram API, LLM и разбора скриншотов."
    )
    parser.add_argument(
        "--image",
        help="Путь к реальному скриншоту Dota 2 для проверки vision-пайплайна из терминала.",
    )
    parser.add_argument(
        "--caption",
        default="",
        help="Опциональная текстовая подпись к скриншоту (например: '20 минута, что купить?').",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Проверить только локальные файлы и .env без сетевых запросов.",
    )
    args = parser.parse_args()
    return asyncio.run(run_diagnostics(args.image, args.caption, args.offline))


if __name__ == "__main__":
    raise SystemExit(main())
