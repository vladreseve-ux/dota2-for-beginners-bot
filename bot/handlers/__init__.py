from __future__ import annotations

import html
from dataclasses import dataclass
from typing import List, Optional

from aiogram.enums import ChatAction
from aiogram.types import InlineKeyboardMarkup, Message, ReplyKeyboardMarkup

from bot.config import Settings
from bot.services.knowledge_base import ROLE_NAMES_RU, KnowledgeBase
from bot.services.llm_client import LLMClient
from bot.services.opendota import OpenDotaSyncService
from bot.services.rate_limit import RateLimiter
from bot.services.storage import MatchContext, MatchStorage
from bot.services.vision import VisionService

TELEGRAM_MAX_LEN = 4096


@dataclass
class BotServices:
    settings: Settings
    kb: KnowledgeBase
    storage: MatchStorage
    llm: LLMClient
    vision: VisionService
    opendota: OpenDotaSyncService
    rate_limiter: RateLimiter


def esc(text: str) -> str:
    """Safely escape any dynamic text for Telegram HTML parse_mode."""
    return html.escape(str(text or ""), quote=False)


def split_text_chunks(text: str, max_len: int = 3900) -> List[str]:
    """Split long text into Telegram-safe chunks under 4096 chars."""
    if len(text) <= max_len:
        return [text]

    chunks: List[str] = []
    current: List[str] = []
    current_len = 0

    for line in text.split("\n"):
        if len(line) > max_len:
            # Flush current buffer first
            if current:
                chunks.append("\n".join(current))
                current = []
                current_len = 0
            # Hard-split overly long single line
            for idx in range(0, len(line), max_len):
                chunks.append(line[idx : idx + max_len])
            continue

        added_len = len(line) + (1 if current else 0)
        if current_len + added_len > max_len:
            chunks.append("\n".join(current))
            current = [line]
            current_len = len(line)
        else:
            current.append(line)
            current_len += added_len

    if current:
        chunks.append("\n".join(current))
    return chunks


async def send_html_chunks(
    message: Message,
    html_text: str,
    reply_markup: Optional[InlineKeyboardMarkup | ReplyKeyboardMarkup] = None,
) -> None:
    """Send pre-escaped HTML text, splitting safely if it exceeds Telegram limits."""
    chunks = split_text_chunks(html_text, max_len=3900)
    for idx, chunk in enumerate(chunks):
        markup = reply_markup if idx == len(chunks) - 1 else None
        await message.answer(chunk, parse_mode="HTML", reply_markup=markup)


async def send_typing(message: Message) -> None:
    try:
        if message.bot is not None:
            await message.bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.TYPING)
    except Exception:
        pass


def format_match_summary_html(ctx: MatchContext, kb: KnowledgeBase) -> str:
    if ctx.is_empty():
        return (
            "📋 <b>Текущий матч пуст</b>\n"
            "Напиши своего героя, роль или врагов (например: <i>«я на 5 против пуджа и бриста»</i>) "
            "или отправь скриншот."
        )

    lines: List[str] = ["📋 <b>Запомненный контекст матча</b>"]
    if ctx.my_hero:
        lines.append(f"• Мой герой: <b>{esc(kb.hero_name(ctx.my_hero))}</b>")
    if ctx.role:
        lines.append(f"• Роль: <b>{esc(ROLE_NAMES_RU.get(ctx.role, ctx.role))}</b>")
    if ctx.game_minute is not None:
        lines.append(f"• Минута: <b>{ctx.game_minute}</b>")
    if ctx.allies:
        allies_str = ", ".join(esc(kb.hero_short_name(a)) for a in ctx.allies)
        lines.append(f"• Союзники: {allies_str}")
    if ctx.enemies:
        enemies_str = ", ".join(esc(kb.hero_short_name(e)) for e in ctx.enemies)
        lines.append(f"• Враги: <b>{enemies_str}</b>")
    if ctx.my_items:
        my_items_str = ", ".join(esc(kb.item_short_name(i)) for i in ctx.my_items)
        lines.append(f"• Мои предметы: {my_items_str}")
    if ctx.enemy_items:
        ei_parts = []
        for hid, items in ctx.enemy_items.items():
            items_str = ", ".join(esc(kb.item_short_name(i)) for i in items)
            ei_parts.append(f"{esc(kb.hero_short_name(hid))}: {items_str}")
        lines.append("• Предметы врагов: " + "; ".join(ei_parts))
    lines.append(f"• Последний режим: <code>{esc(ctx.last_mode)}</code>")
    return "\n".join(lines)


async def generate_tactical_advice(
    services: BotServices,
    ctx: MatchContext,
    mode: str,
    user_query: str,
) -> str:
    """Run deterministic counter_engine + compact KB context + LLM (with deterministic fallback)."""
    kb = services.kb
    settings = services.settings

    # Optional on-demand OpenDota enrichment for my_hero
    if ctx.my_hero and ctx.my_hero in kb.heroes:
        od_id = kb.heroes[ctx.my_hero].get("opendota_id")
        if isinstance(od_id, int):
            if settings.ENABLE_OPENDOTA_POPULARITY:
                await services.opendota.ensure_hero_popularity(od_id)
            if settings.ENABLE_OPENDOTA_MATCHUPS and ctx.enemies:
                await services.opendota.ensure_hero_matchups(od_id)

    flat_enemy_items: List[str] = []
    for item_list in ctx.enemy_items.values():
        flat_enemy_items.extend(item_list)

    counter_analysis = kb.counter_engine.analyze(
        enemy_hero_ids=ctx.enemies,
        enemy_item_ids=flat_enemy_items,
        my_role=ctx.role,
        my_hero_id=ctx.my_hero,
        my_items=ctx.my_items,
    )

    if services.llm.is_configured:
        llm_context = kb.build_llm_context(
            ctx=ctx,
            mode=mode,
            user_query=user_query,
            counter_analysis=counter_analysis,
            include_popularity=settings.ENABLE_OPENDOTA_POPULARITY,
            include_matchups=settings.ENABLE_OPENDOTA_MATCHUPS,
        )
        advice = await services.llm.generate_advice(
            system_prompt=kb.system_prompt,
            user_context=llm_context,
            temperature=0.3,
            max_tokens=500,
        )
        if advice:
            return advice

    reason = (
        "AI-ключ не задан — отвечаю по локальной базе и матрице контр-предметов."
        if not services.llm.is_configured
        else "AI-коуч временно недоступен — отвечаю по локальной базе и матрице контр-предметов."
    )
    return kb.format_fallback_advice(
        ctx=ctx,
        mode=mode,
        counter_analysis=counter_analysis,
        reason_note=reason,
    )
