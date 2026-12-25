from __future__ import annotations

import io
import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from aiogram import F, Router
from aiogram.types import Document, Message

from bot.handlers import (
    BotServices,
    esc,
    generate_tactical_advice,
    send_html_chunks,
    send_typing,
)
from bot.keyboards.main_menu import post_vision_keyboard
from bot.services.knowledge_base import KnowledgeBase
from bot.services.vision import ResolvedEntity, VisionResult

logger = logging.getLogger(__name__)
router = Router(name="photo")

ALLOWED_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp"}
EXT_TO_MIME: Dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

SCREEN_TYPE_LABELS = {
    "draft": "Экран драфта",
    "scoreboard": "Таблица счёта (Tab)",
    "enemy_inventory": "Инвентарь врага",
    "my_inventory": "Твой инвентарь",
    "shop_or_build": "Магазин / сборка",
    "not_dota_or_blurry": "Не удалось распознать экран Dota 2",
}


def detect_document_image_mime(doc: Optional[Document]) -> Optional[str]:
    """Detect whether a Telegram Document is a supported image by MIME or file extension.

    Desktop Telegram clients occasionally send uncompressed images with an empty or
    generic MIME (e.g. application/octet-stream), so checking extension is essential.
    """
    if doc is None:
        return None
    mime = (doc.mime_type or "").strip().lower()
    if mime in ALLOWED_IMAGE_MIMES:
        return mime
    filename = (doc.file_name or "").strip()
    if filename:
        ext = Path(filename).suffix.lower()
        if ext in EXT_TO_MIME:
            return EXT_TO_MIME[ext]
    return None


def _is_image_document(message: Message) -> bool:
    return detect_document_image_mime(message.document) is not None


def _fmt_entity(ent: ResolvedEntity, kb: KnowledgeBase, is_hero: bool = True) -> str:
    if ent.entity_id:
        name = kb.hero_short_name(ent.entity_id) if is_hero else kb.item_short_name(ent.entity_id)
    else:
        name = ent.raw_name
    mark = " (?)" if ent.confidence == "low" else ""
    return f"{esc(name)}{mark}"


def _format_vision_summary_html(vr: VisionResult, kb: KnowledgeBase) -> str:
    lines: List[str] = [
        f"👁 <b>Что увидел на скриншоте</b> ({esc(SCREEN_TYPE_LABELS.get(vr.screen_type, vr.screen_type))}):"
    ]
    if vr.game_minute is not None:
        lines.append(f"• Минута: <b>{vr.game_minute}</b>")
    if vr.my_hero:
        lines.append(f"• Твой герой: <b>{_fmt_entity(vr.my_hero, kb, is_hero=True)}</b>")
    if vr.allies:
        allies_str = ", ".join(_fmt_entity(a, kb, is_hero=True) for a in vr.allies)
        lines.append(f"• Союзники: {allies_str}")
    if vr.enemies:
        enemies_str = ", ".join(_fmt_entity(e, kb, is_hero=True) for e in vr.enemies)
        lines.append(f"• Враги: <b>{enemies_str}</b>")
    if vr.my_items:
        my_items_str = ", ".join(_fmt_entity(i, kb, is_hero=False) for i in vr.my_items)
        lines.append(f"• Твои слоты: {my_items_str}")
    if vr.enemy_items:
        parts = []
        for hid, ents in vr.enemy_items.items():
            items_str = ", ".join(_fmt_entity(i, kb, is_hero=False) for i in ents)
            parts.append(f"{esc(kb.hero_short_name(hid))}: {items_str}")
        lines.append("• Слоты врагов: " + "; ".join(parts))

    if vr.unmatched_names:
        unmatched_fmt = ", ".join(f"{esc(n)} (?)" for n in vr.unmatched_names[:6])
        lines.append(f"• Не удалось точно сверить с базой: {unmatched_fmt}")
    if vr.warnings:
        lines.append("⚠️ " + "; ".join(esc(w) for w in vr.warnings[:3]))
    if vr.confidence == "low" or vr.warnings:
        lines.append(
            "💡 <i>Совет: чтобы иконки не мылились, отправляй скриншот с ПК файлом без сжатия.</i>"
        )
    return "\n".join(lines)


async def _extract_image_file(
    message: Message, max_mb: int
) -> Tuple[Optional[bytes], Optional[str], Optional[str]]:
    """Download Telegram photo or image document strictly into memory (BytesIO)."""
    max_bytes = max_mb * 1024 * 1024
    file_id: Optional[str] = None
    mime_type: Optional[str] = None
    file_size: Optional[int] = None

    if message.photo:
        best = message.photo[-1]
        file_id = best.file_id
        file_size = best.file_size
        mime_type = "image/jpeg"
    elif message.document:
        detected_mime = detect_document_image_mime(message.document)
        if not detected_mime:
            return None, None, None
        file_id = message.document.file_id
        file_size = message.document.file_size
        mime_type = detected_mime

    if not file_id or not mime_type:
        return None, None, None

    if file_size and file_size > max_bytes:
        return (
            None,
            None,
            f"Файл слишком большой (лимит {max_mb} МБ). Сожми или обрежь скриншот до таблицы счёта/инвентаря и пришли снова.",
        )

    if message.bot is None:
        return None, None, "Внутренняя ошибка загрузки изображения."

    buf = io.BytesIO()
    try:
        tg_file = await message.bot.get_file(file_id)
        if tg_file.file_size and tg_file.file_size > max_bytes:
            return (
                None,
                None,
                f"Файл слишком большой (лимит {max_mb} МБ). Обрежь или сожми скриншот и отправь снова.",
            )
        await message.bot.download_file(tg_file.file_path, destination=buf)
    except Exception as exc:
        logger.warning("Failed to download image from Telegram: %s", type(exc).__name__)
        return None, None, "Не удалось скачать изображение из Telegram. Попробуй отправить ещё раз."

    data = buf.getvalue()
    if len(data) > max_bytes:
        return (
            None,
            None,
            f"Файл превышает лимит {max_mb} МБ. Пожалуйста, обрежь или сожми скриншот.",
        )
    return data, mime_type, None


async def _process_screenshot(message: Message, services: BotServices) -> None:
    if not message.from_user:
        return

    allowed, wait = services.rate_limiter.check_photo(message.from_user.id)
    if not allowed:
        await message.answer(f"⏳ Скриншоты можно отправлять раз в несколько секунд. Подожди {wait} сек.")
        return

    if not services.vision.is_available:
        await message.answer(
            "📸 Распознавание скриншотов сейчас отключено или не настроена vision-модель.\n"
            "Напиши героев и предметы текстом (например: <i>«на вк против фантомки с бабочкой»</i>) — я сразу помогу!",
            parse_mode="HTML",
        )
        return

    image_bytes, mime_type, err = await _extract_image_file(
        message, services.settings.VISION_MAX_IMAGE_MB
    )
    if err:
        await message.answer(esc(err), parse_mode="HTML")
        return
    if not image_bytes or not mime_type:
        return

    await send_typing(message)
    status_msg = await message.answer("📸 Смотрю скриншот…")

    caption = (message.caption or "").strip()
    vr = await services.vision.analyze_image(
        image_bytes=image_bytes,
        mime_type=mime_type,
        kb=services.kb,
        user_caption=caption,
    )

    try:
        await status_msg.delete()
    except Exception:
        pass

    if vr.error_message:
        await message.answer(esc(vr.error_message), parse_mode="HTML")
        return

    if vr.screen_type == "not_dota_or_blurry":
        warn_text = "; ".join(vr.warnings) if vr.warnings else "экран не похож на Dota 2 или слишком размыт"
        await message.answer(
            f"😕 <b>Не удалось разобрать скриншот</b> ({esc(warn_text)}).\n"
            "Попробуй отправить скриншот с ПК <b>файлом без сжатия</b> (или обрежь поближе к таблице счёта/инвентарю) "
            "либо напиши героев текстом.",
            parse_mode="HTML",
        )
        return

    caption_pq = services.kb.matcher.parse_query(caption) if caption else None
    mode = (
        caption_pq.intent
        if (caption_pq and caption_pq.intent != "general")
        else vr.suggested_mode()
    )
    role = (caption_pq.role if (caption_pq and caption_pq.role) else None) or vr.detected_role_hint

    # Merge ONLY confident (high/medium) entities into SQLite context
    my_hero_id = vr.my_hero.entity_id if (vr.my_hero and vr.my_hero.is_confident) else None
    if not my_hero_id and caption_pq and caption_pq.my_hero:
        my_hero_id = caption_pq.my_hero

    enemy_ids = vr.confident_enemy_ids()
    if caption_pq and caption_pq.enemies:
        enemy_ids = list(dict.fromkeys(enemy_ids + caption_pq.enemies))

    ally_ids = vr.confident_ally_ids()
    my_item_ids = vr.confident_my_item_ids()
    enemy_items_map = vr.confident_enemy_items_map()
    minute = vr.game_minute if vr.game_minute is not None else (caption_pq.game_minute if caption_pq else None)

    ctx = await services.storage.merge_update(
        message.from_user.id,
        my_hero=my_hero_id,
        role=role,
        enemies=enemy_ids if enemy_ids else None,
        allies=ally_ids if ally_ids else None,
        my_items=my_item_ids if my_item_ids else None,
        enemy_items=enemy_items_map if enemy_items_map else None,
        game_minute=minute,
        last_mode=mode,
    )

    await send_typing(message)
    query_for_llm = caption or f"Разбор скриншота ({SCREEN_TYPE_LABELS.get(vr.screen_type, vr.screen_type)})."
    advice = await generate_tactical_advice(services, ctx, mode, query_for_llm)

    block_1 = _format_vision_summary_html(vr, services.kb)
    block_2 = f"🎯 <b>Тактический совет:</b>\n{esc(advice)}"
    full_reply = f"{block_1}\n\n{block_2}"
    await send_html_chunks(message, full_reply, reply_markup=post_vision_keyboard())


@router.message(F.photo)
async def handle_photo(message: Message, services: BotServices) -> None:
    await _process_screenshot(message, services)


@router.message(F.document, _is_image_document)
async def handle_image_document(message: Message, services: BotServices) -> None:
    await _process_screenshot(message, services)
