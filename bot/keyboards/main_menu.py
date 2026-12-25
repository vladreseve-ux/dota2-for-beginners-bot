from __future__ import annotations

from typing import List, Tuple

from aiogram.types import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

BTN_PICK = "🎯 Кого пикнуть"
BTN_ITEMS = "🛒 Что купить"
BTN_SKILLS = "⬆️ Что качать"
BTN_BUTTONS = "🎮 Как жать кнопки"
BTN_SCREENSHOT = "📸 Разбор скриншота"
BTN_RESET = "🔄 Новый матч"

ROLE_LABELS = {
    "carry": "Керри (1)",
    "mid": "Мид (2)",
    "offlane": "Тройка (3)",
    "soft_support": "Четвёрка (4)",
    "hard_support": "Пятёрка (5)",
}

# Single source of truth for Telegram Bot API menu & profile texts
BOT_COMMANDS_SPEC: List[Tuple[str, str]] = [
    ("start", "Главное меню и старт"),
    ("match", "Что бот запомнил о текущем матче"),
    ("hero", "Мгновенная карточка героя (/hero вк)"),
    ("item", "Мгновенная карточка предмета (/item бкб)"),
    ("glossary", "Словарь терминов Dota 2 (/glossary диспел)"),
    ("reset", "Сбросить контекст и начать новый матч"),
    ("help", "Инструкция и примеры запросов"),
]

BOT_SHORT_DESCRIPTION = (
    "Тактический помощник и AI-коуч по Dota 2 для новичков: пики, контр-предметы, скиллы, кнопки и разбор скриншотов."
)

BOT_DESCRIPTION = (
    "Тактический помощник по Dota 2 для новичков прямо во время матча.\n\n"
    "Пиши обычным русским языком (включая сленг: «вк», «мортра», «бкб», «диспел») или отправляй скриншот "
    "драфта, таблицы счёта (Tab) или инвентаря — за пару секунд подскажу:\n"
    "• кого простого пикнуть против врагов;\n"
    "• что купить следующим слотом и чем контрить врага;\n"
    "• что качать и в каком порядке жать кнопки.\n\n"
    "Бот не подключается к клиенту Dota 2 и полностью безопасен для аккаунта."
)


def get_bot_commands() -> List[BotCommand]:
    return [BotCommand(command=cmd, description=desc) for cmd, desc in BOT_COMMANDS_SPEC]


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_PICK), KeyboardButton(text=BTN_ITEMS)],
            [KeyboardButton(text=BTN_SKILLS), KeyboardButton(text=BTN_BUTTONS)],
            [KeyboardButton(text=BTN_SCREENSHOT), KeyboardButton(text=BTN_RESET)],
        ],
        resize_keyboard=True,
        input_field_placeholder="Напиши героев, роль или скинь скриншот...",
    )


def start_examples_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📖 Примеры запросов", callback_data="show:examples")],
        ]
    )


def role_selection_keyboard(mode: str = "pick") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⚔️ Керри", callback_data=f"role:{mode}:carry"),
                InlineKeyboardButton(text="🔮 Мид", callback_data=f"role:{mode}:mid"),
                InlineKeyboardButton(text="🛡 Тройка", callback_data=f"role:{mode}:offlane"),
            ],
            [
                InlineKeyboardButton(text="🧭 Четвёрка", callback_data=f"role:{mode}:soft_support"),
                InlineKeyboardButton(text="💚 Пятёрка", callback_data=f"role:{mode}:hard_support"),
            ],
        ]
    )


def match_actions_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🛒 Что купить", callback_data="act:items"),
                InlineKeyboardButton(text="⬆️ Что качать", callback_data="act:skills"),
            ],
            [
                InlineKeyboardButton(text="🎮 Как жать кнопки", callback_data="act:buttons"),
                InlineKeyboardButton(text="🎯 Кого пикнуть", callback_data="act:pick"),
            ],
            [
                InlineKeyboardButton(text="🔄 Сбросить матч", callback_data="act:reset"),
            ],
        ]
    )


def post_vision_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🛒 Что купить", callback_data="act:items"),
                InlineKeyboardButton(text="⬆️ Что качать", callback_data="act:skills"),
            ],
            [
                InlineKeyboardButton(text="🎮 Как жать кнопки", callback_data="act:buttons"),
                InlineKeyboardButton(text="🔄 Сбросить матч", callback_data="act:reset"),
            ],
        ]
    )


def glossary_popular_keyboard(terms: List[Tuple[str, str]]) -> InlineKeyboardMarkup:
    rows = []
    row: List[InlineKeyboardButton] = []
    for term_id, label in terms:
        row.append(InlineKeyboardButton(text=label, callback_data=f"gloss:{term_id}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)
