from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.handlers import (
    BotServices,
    esc,
    format_match_summary_html,
    send_html_chunks,
)
from bot.keyboards.main_menu import (
    BTN_RESET,
    BTN_SCREENSHOT,
    glossary_popular_keyboard,
    main_menu_keyboard,
    match_actions_keyboard,
    start_examples_keyboard,
)

router = Router(name="common")

POPULAR_GLOSSARY_IDS = [
    "bkb",
    "dispel",
    "break",
    "hex",
    "bkb_piercing_control",
    "save",
    "positioning",
    "stack",
    "pull",
    "highground",
    "buyback",
    "tormentor",
]

EXAMPLES_TEXT_HTML = (
    "📖 <b>Примеры живых запросов</b>\n\n"
    "1️⃣ <b>Кого пикнуть:</b>\n"
    "• <i>«кого пикнуть на 5 против пуджа и бриста?»</i>\n"
    "• <i>«я на керри против рики и зевса, кого взять?»</i>\n\n"
    "2️⃣ <b>Что купить:</b>\n"
    "• <i>«22 минута, на вк против фантомки с бабочкой»</i>\n"
    "• <i>«а что купить против них?»</i> (подтянет прошлых врагов)\n\n"
    "3️⃣ <b>Что качать и как жать кнопки:</b>\n"
    "• <i>«что качать на джаггере?»</i>\n"
    "• <i>«как жать кнопки на цм против шторма?»</i>\n\n"
    "4️⃣ <b>Мгновенные справки (без нейросети):</b>\n"
    "• <code>/hero вк</code> · <code>/item бкб</code> · <code>/glossary диспел</code>\n\n"
    "📸 <b>Скриншот:</b> с ПК кидай <b>файлом без сжатия</b> с подписью вроде <i>«20 мин, что купить?»</i>."
)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    text = (
        "👋 <b>Привет! Я тактический помощник по Dota 2 для новичков.</b>\n"
        "Пиши обычным языком (можно сленгом: «вк», «мортра», «бкб», «диспел») "
        "или кидай скриншот драфта, Tab или инвентаря.\n"
        "За пару секунд подскажу, кого пикнуть, что купить, что качать и как жать кнопки.\n"
        "Выбери кнопку внизу или сразу пиши вопрос 👇"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=main_menu_keyboard())
    await message.answer(
        "Если запускаешь первый раз — можешь глянуть короткую шпаргалку:",
        reply_markup=start_examples_keyboard(),
    )


@router.callback_query(F.data == "show:examples")
async def cb_show_examples(callback: CallbackQuery) -> None:
    await callback.answer()
    if callback.message:
        await callback.message.answer(EXAMPLES_TEXT_HTML, parse_mode="HTML")


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    text = (
        "📘 <b>Памятка по боту</b>\n\n"
        "<b>Примеры запросов обычным языком:</b>\n"
        "• <i>«я на 5, против пуджа и бриста, что взять и как жать?»</i>\n"
        "• <i>«22 минута, на вк против фантомки с бабочкой»</i>\n"
        "• <i>«кого пикнуть на керри против рики и зевса»</i>\n"
        "• <i>«что качать на лионе?»</i>\n\n"
        "<b>Быстрые команды (работают мгновенно, без AI):</b>\n"
        "• <code>/hero вк</code> — карточка героя\n"
        "• <code>/item бкб</code> — карточка предмета\n"
        "• <code>/glossary диспел</code> — словарь терминов (без слова — кнопки)\n"
        "• <code>/match</code> — что бот запомнил о текущей игре\n"
        "• <code>/reset</code> — сбросить матч (или напиши «новая игра»)\n\n"
        "<b>📸 Совет по скриншотам:</b>\n"
        "С ПК отправляй скриншот <b>файлом без сжатия</b> (сними галочку «Сжать изображение»), "
        "чтобы мелкие иконки предметов оставались чёткими.\n\n"
        "⚖️ <i>Бот работает только как внешний справочник и AI-коуч: он не подключается к клиенту Dota 2, "
        "не читает память и не эмулирует ввод.</i>"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=main_menu_keyboard())


@router.message(Command("reset"))
@router.message(F.text == BTN_RESET)
async def cmd_reset(message: Message, state: FSMContext, services: BotServices) -> None:
    await state.clear()
    if message.from_user:
        await services.storage.reset_match(message.from_user.id)
    await message.answer(
        "🔄 <b>Контекст матча очищен!</b>\nГотов к новой игре — напиши роль, врагов или скинь скриншот драфта.",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.message(F.text == BTN_SCREENSHOT)
async def btn_screenshot_help(message: Message) -> None:
    text = (
        "📸 <b>Разбор скриншота матча</b>\n\n"
        "Просто отправь скриншот драфта, таблицы счёта (Tab) или инвентаря прямо сюда.\n"
        "• <b>С ПК:</b> прикрепляй скриншот <b>как файл (без сжатия)</b> — так иконки предметов читаются гораздо точнее.\n"
        "• <b>С телефона:</b> сфоткай поближе нужную часть экрана (инвентарь или панель героев).\n"
        "• Можно добавить подпись, например: <i>«20 мин, что купить?»</i> или <i>«как жать кнопки?»</i>."
    )
    await message.answer(text, parse_mode="HTML")


@router.message(Command("match"))
async def cmd_match(message: Message, services: BotServices) -> None:
    if not message.from_user:
        return
    ctx = await services.storage.get_match(message.from_user.id)
    summary = format_match_summary_html(ctx, services.kb)
    await message.answer(summary, parse_mode="HTML", reply_markup=match_actions_keyboard())


@router.message(Command("hero"))
async def cmd_hero(message: Message, command: CommandObject, services: BotServices) -> None:
    query = (command.args or "").strip()
    if not query:
        await message.answer(
            "Напиши имя или сленг героя после команды, например:\n<code>/hero вк</code> или <code>/hero мортра</code>",
            parse_mode="HTML",
        )
        return
    hero_id = services.kb.matcher.match_single_hero(query, allow_fuzzy=True)
    if not hero_id or hero_id not in services.kb.heroes:
        await message.answer(
            f"Не нашёл героя по запросу «{esc(query)}». Попробуй полное название или популярный сленг (например, <code>/hero пудж</code>).",
            parse_mode="HTML",
        )
        return
    card_text = services.kb.format_hero_card(hero_id)
    await send_html_chunks(message, esc(card_text))


@router.message(Command("item"))
async def cmd_item(message: Message, command: CommandObject, services: BotServices) -> None:
    query = (command.args or "").strip()
    if not query:
        await message.answer(
            "Напиши название или сленг предмета после команды, например:\n<code>/item бкб</code> или <code>/item форс стафф</code>",
            parse_mode="HTML",
        )
        return
    item_id = services.kb.matcher.match_single_item(query, allow_fuzzy=True)
    if item_id and item_id in services.kb.items:
        card_text = services.kb.format_item_card(item_id, is_neutral=False)
        await send_html_chunks(message, esc(card_text))
        return
    neutral_id = services.kb.matcher.match_single_neutral(query, allow_fuzzy=True)
    if neutral_id and neutral_id in services.kb.neutral_items:
        card_text = services.kb.format_item_card(neutral_id, is_neutral=True)
        await send_html_chunks(message, esc(card_text))
        return
    await message.answer(
        f"Не нашёл предмет по запросу «{esc(query)}». Попробуй, например: <code>/item бкб</code> или <code>/item глиммер</code>.",
        parse_mode="HTML",
    )


@router.message(Command("glossary"))
async def cmd_glossary(message: Message, command: CommandObject, services: BotServices) -> None:
    query = (command.args or "").strip()
    kb = services.kb
    if not query:
        buttons = []
        for gid in POPULAR_GLOSSARY_IDS:
            entry = kb.glossary_by_id.get(gid)
            if entry:
                short_label = entry["term"].split("(")[0].strip()
                buttons.append((gid, short_label))
        await message.answer(
            "📖 <b>Словарь Dota 2 для новичков</b>\nВыбери термин кнопкой или напиши <code>/glossary диспел</code>:",
            parse_mode="HTML",
            reply_markup=glossary_popular_keyboard(buttons),
        )
        return

    term_id = kb.matcher.match_single_glossary(query, allow_fuzzy=True)
    if not term_id or term_id not in kb.glossary_by_id:
        await message.answer(
            f"Термин «{esc(query)}» не найден в словаре. Нажми <code>/glossary</code> без параметров, чтобы посмотреть список.",
            parse_mode="HTML",
        )
        return
    await send_html_chunks(message, esc(kb.format_glossary_card(term_id)))


@router.callback_query(F.data.startswith("gloss:"))
async def cb_glossary(callback: CallbackQuery, services: BotServices) -> None:
    term_id = (callback.data or "").split(":", 1)[1]
    if term_id not in services.kb.glossary_by_id:
        await callback.answer("Термин не найден.", show_alert=False)
        return
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            esc(services.kb.format_glossary_card(term_id)),
            parse_mode="HTML",
        )
