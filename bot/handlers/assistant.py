from __future__ import annotations

from typing import Optional

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot.handlers import (
    BotServices,
    esc,
    generate_tactical_advice,
    send_html_chunks,
    send_typing,
)
from bot.keyboards.main_menu import (
    BTN_BUTTONS,
    BTN_ITEMS,
    BTN_PICK,
    BTN_SKILLS,
    ROLE_LABELS,
    main_menu_keyboard,
    match_actions_keyboard,
    role_selection_keyboard,
)

router = Router(name="assistant")


class AssistantStates(StatesGroup):
    waiting_pick = State()
    waiting_items = State()
    waiting_skills = State()
    waiting_buttons = State()


STATE_TO_MODE = {
    AssistantStates.waiting_pick.state: "pick",
    AssistantStates.waiting_items.state: "items",
    AssistantStates.waiting_skills.state: "skills",
    AssistantStates.waiting_buttons.state: "buttons",
}


@router.message(F.text == BTN_PICK)
async def mode_pick(message: Message, state: FSMContext, services: BotServices) -> None:
    await state.set_state(AssistantStates.waiting_pick)
    extra = ""
    if message.from_user:
        ctx = await services.storage.get_match(message.from_user.id)
        if ctx.enemies:
            enemies_str = ", ".join(esc(services.kb.hero_short_name(e)) for e in ctx.enemies)
            extra = f"\nУже запомнил врагов: <b>{enemies_str}</b>."
    await message.answer(
        "🎯 <b>Режим: Кого пикнуть</b>\n"
        "Выбери свою роль кнопкой ниже и/или напиши вражеских героев "
        "(например: <i>«против пуджа и бриста»</i>)." + extra,
        parse_mode="HTML",
        reply_markup=role_selection_keyboard("pick"),
    )


@router.message(F.text == BTN_ITEMS)
async def mode_items(message: Message, state: FSMContext, services: BotServices) -> None:
    await state.set_state(AssistantStates.waiting_items)
    if not message.from_user:
        return
    ctx = await services.storage.get_match(message.from_user.id)
    if ctx.my_hero or ctx.enemies:
        allowed, wait = services.rate_limiter.check_text(message.from_user.id)
        if not allowed:
            await message.answer(f"⏳ Подожди {wait} сек. перед следующим запросом.")
            return
        ctx = await services.storage.merge_update(message.from_user.id, last_mode="items")
        await send_typing(message)
        advice = await generate_tactical_advice(services, ctx, "items", "Что купить в текущем матче?")
        await state.clear()
        await send_html_chunks(message, esc(advice), reply_markup=match_actions_keyboard())
        return

    await message.answer(
        "🛒 <b>Режим: Что купить</b>\n"
        "Напиши своего героя (или роль) и врагов, например:\n"
        "<i>«22 минута, на вк против фантомки с бабочкой»</i> или <i>«я на 5 против рики и зевса»</i>.",
        parse_mode="HTML",
        reply_markup=role_selection_keyboard("items"),
    )


@router.message(F.text == BTN_SKILLS)
async def mode_skills(message: Message, state: FSMContext, services: BotServices) -> None:
    await state.set_state(AssistantStates.waiting_skills)
    if not message.from_user:
        return
    ctx = await services.storage.get_match(message.from_user.id)
    if ctx.my_hero:
        allowed, wait = services.rate_limiter.check_text(message.from_user.id)
        if not allowed:
            await message.answer(f"⏳ Подожди {wait} сек. перед следующим запросом.")
            return
        ctx = await services.storage.merge_update(message.from_user.id, last_mode="skills")
        await send_typing(message)
        advice = await generate_tactical_advice(services, ctx, "skills", "Что качать на моём герое?")
        await state.clear()
        await send_html_chunks(message, esc(advice), reply_markup=match_actions_keyboard())
        return

    await message.answer(
        "⬆️ <b>Режим: Что качать</b>\n"
        "Напиши своего героя (например: <i>«вк»</i>, <i>«цм»</i>, <i>«джаггер»</i>).",
        parse_mode="HTML",
    )


@router.message(F.text == BTN_BUTTONS)
async def mode_buttons(message: Message, state: FSMContext, services: BotServices) -> None:
    await state.set_state(AssistantStates.waiting_buttons)
    if not message.from_user:
        return
    ctx = await services.storage.get_match(message.from_user.id)
    if ctx.my_hero or ctx.enemies:
        allowed, wait = services.rate_limiter.check_text(message.from_user.id)
        if not allowed:
            await message.answer(f"⏳ Подожди {wait} сек. перед следующим запросом.")
            return
        ctx = await services.storage.merge_update(message.from_user.id, last_mode="buttons")
        await send_typing(message)
        advice = await generate_tactical_advice(
            services, ctx, "buttons", "В каком порядке жать кнопки в драке?"
        )
        await state.clear()
        await send_html_chunks(message, esc(advice), reply_markup=match_actions_keyboard())
        return

    await message.answer(
        "🎮 <b>Режим: Как жать кнопки</b>\n"
        "Напиши своего героя и врагов, например: <i>«на леоне против шторма и пуджа»</i>.",
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("role:"))
async def cb_select_role(callback: CallbackQuery, state: FSMContext, services: BotServices) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 3 or not callback.from_user:
        await callback.answer()
        return
    _, mode, role_id = parts
    ctx = await services.storage.merge_update(callback.from_user.id, role=role_id, last_mode=mode)
    role_label = ROLE_LABELS.get(role_id, role_id)
    await callback.answer(f"Роль: {role_label}")

    if not callback.message:
        return

    if mode == "pick" and ctx.enemies:
        await state.clear()
        await send_typing(callback.message)
        advice = await generate_tactical_advice(
            services, ctx, "pick", f"Кого пикнуть на роль {role_label} против этих врагов?"
        )
        await send_html_chunks(callback.message, esc(advice), reply_markup=match_actions_keyboard())
    elif mode == "items" and (ctx.enemies or ctx.my_hero):
        await state.clear()
        await send_typing(callback.message)
        advice = await generate_tactical_advice(
            services, ctx, "items", f"Что купить на роль {role_label}?"
        )
        await send_html_chunks(callback.message, esc(advice), reply_markup=match_actions_keyboard())
    else:
        await callback.message.answer(
            f"✅ Запомнил роль: <b>{esc(role_label)}</b>.\n"
            "Теперь напиши 1–5 вражеских героев (или скинь скриншот драфта) — сразу дам совет!",
            parse_mode="HTML",
        )


@router.callback_query(F.data.startswith("act:"))
async def cb_quick_action(callback: CallbackQuery, state: FSMContext, services: BotServices) -> None:
    if not callback.from_user or not callback.message:
        await callback.answer()
        return
    action = (callback.data or "").split(":", 1)[1]
    if action == "reset":
        await state.clear()
        await services.storage.reset_match(callback.from_user.id)
        await callback.answer("Матч сброшен")
        await callback.message.answer(
            "🔄 <b>Контекст матча очищен!</b> Готов к новой игре.",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
        return

    if action not in {"pick", "items", "skills", "buttons"}:
        await callback.answer()
        return

    allowed, wait = services.rate_limiter.check_text(callback.from_user.id)
    if not allowed:
        await callback.answer(f"Подожди {wait} сек.", show_alert=False)
        return

    await callback.answer("Собираю совет...")
    ctx = await services.storage.merge_update(callback.from_user.id, last_mode=action)
    if action == "pick" and not ctx.role:
        await state.set_state(AssistantStates.waiting_pick)
        await callback.message.answer(
            "🎯 Выбери свою роль для подбора героя:",
            reply_markup=role_selection_keyboard("pick"),
        )
        return

    if ctx.is_empty():
        await callback.message.answer(
            "Сначала напиши своего героя или врагов (либо скинь скриншот).",
            parse_mode="HTML",
        )
        return

    await state.clear()
    await send_typing(callback.message)
    prompts = {
        "pick": "Кого простого пикнуть в этой игре?",
        "items": "Что купить следующим слотом и чем контрить врагов?",
        "skills": "Что качать по скиллам?",
        "buttons": "В каком порядке жать кнопки в драке?",
    }
    advice = await generate_tactical_advice(services, ctx, action, prompts[action])
    await send_html_chunks(callback.message, esc(advice), reply_markup=match_actions_keyboard())


@router.message(F.text & ~F.text.startswith("/"))
async def handle_free_text(message: Message, state: FSMContext, services: BotServices) -> None:
    if not message.from_user or not message.text:
        return
    text = message.text.strip()
    if not text:
        return

    allowed, wait = services.rate_limiter.check_text(message.from_user.id)
    if not allowed:
        await message.answer(f"⏳ Слишком быстро! Подожди {wait} сек.")
        return

    current_state = await state.get_state()
    forced_mode: Optional[str] = STATE_TO_MODE.get(current_state or "")

    pq = services.kb.matcher.parse_query(text, forced_mode=forced_mode)

    if pq.is_reset:
        await state.clear()
        await services.storage.reset_match(message.from_user.id)
        await message.answer(
            "🔄 <b>Матч сброшен!</b> Начинаем с чистого листа — пиши новых героев или скинь скриншот.",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
        return

    # Instant glossary lookup without LLM when user asks "что такое <термин>"
    if (
        pq.intent == "glossary"
        and pq.glossary_ids
        and not pq.mentioned_heroes
        and not pq.mentioned_items
    ):
        card = services.kb.format_glossary_card(pq.glossary_ids[0])
        await send_html_chunks(message, esc(card))
        return

    mode = forced_mode or pq.intent
    ctx = await services.storage.merge_update(
        message.from_user.id,
        my_hero=pq.my_hero,
        role=pq.role,
        enemies=pq.enemies if pq.enemies else None,
        allies=pq.allies if pq.allies else None,
        enemy_items=pq.enemy_items if pq.enemy_items else None,
        my_items=pq.my_items if pq.my_items else None,
        game_minute=pq.game_minute,
        last_mode=mode,
    )

    if current_state:
        await state.clear()

    await send_typing(message)
    advice = await generate_tactical_advice(services, ctx, mode, text)
    await send_html_chunks(message, esc(advice), reply_markup=match_actions_keyboard())
