from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from bot.config import Settings
from bot.handlers import BotServices, generate_tactical_advice
from bot.services.knowledge_base import KnowledgeBase
from bot.services.llm_client import LLMClient
from bot.services.opendota import OpenDotaSyncService
from bot.services.rate_limit import RateLimiter
from bot.services.storage import MatchContext, MatchStorage
from bot.services.vision import VisionService


def _build_temp_kb(tmp_path: Path) -> KnowledgeBase:
    data_dir = tmp_path / "data"
    (data_dir / "cache").mkdir(parents=True)

    heroes = {
        "skeleton_king": {
            "id": "skeleton_king",
            "opendota_id": 42,
            "name_en": "Wraith King",
            "name_ru": "Врейс Кинг",
            "primary_attr": "str",
            "attack_type": "Melee",
            "roles": ["carry"],
            "difficulty": "easy",
            "aliases": ["вк", "wk"],
            "tags": ["физ_урон", "простой"],
            "core_items": ["armlet", "black_king_bar"],
            "skill_priority": "Макси скелетов и стан.",
            "buttons_tip": "Стан -> БКБ -> бей.",
            "counter_tip": "Выжигай ману и кайти.",
            "needs_review": False,
        },
        "meepo": {
            "id": "meepo",
            "opendota_id": 82,
            "name_en": "Meepo",
            "name_ru": "Мипо",
            "primary_attr": "agi",
            "attack_type": "Melee",
            "roles": ["carry", "mid"],
            "difficulty": "hard",
            "aliases": ["мипо"],
            "tags": ["эскейп", "точечный_контроль", "пуш_и_саммоны"],
            "core_items": ["blink"],
            "skill_priority": "Макси Poof.",
            "buttons_tip": "Блинк + сетка + пуфы.",
            "counter_tip": "Бери массовый контроль.",
            "needs_review": False,
        },
        "riki": {
            "id": "riki",
            "opendota_id": 32,
            "name_en": "Riki",
            "name_ru": "Рики",
            "primary_attr": "agi",
            "attack_type": "Melee",
            "roles": ["carry"],
            "difficulty": "medium",
            "aliases": ["рики"],
            "tags": ["инвиз", "сайленс_и_рут"],
            "core_items": ["diffusal_blade"],
            "skill_priority": "Макси тучку и блинк.",
            "buttons_tip": "Тучка -> блинк -> бей в спину.",
            "counter_tip": "Носи дасты и форс стафф.",
            "needs_review": False,
        },
    }
    items = {
        "armlet": {
            "id": "armlet",
            "opendota_id": 151,
            "name_en": "Armlet of Mordiggian",
            "name_ru": "Армлет",
            "category": "damage",
            "is_major": True,
            "aliases": ["армлет"],
            "counters_tags": [],
            "purpose": "Сила и урон силовикам",
            "active_tip": "Включай в начале драки",
            "needs_review": False,
        },
        "black_king_bar": {
            "id": "black_king_bar",
            "opendota_id": 116,
            "name_en": "Black King Bar",
            "name_ru": "БКБ",
            "category": "defense",
            "is_major": True,
            "aliases": ["бкб"],
            "counters_tags": ["маг_прокаст", "сайленс_и_рут"],
            "purpose": "Защита от магии и контроля",
            "active_tip": "Жми до вражеского прокаста",
            "needs_review": False,
        },
        "dust": {
            "id": "dust",
            "opendota_id": 40,
            "name_en": "Dust of Appearance",
            "name_ru": "Дасты",
            "category": "detection",
            "is_major": True,
            "aliases": ["дасты"],
            "counters_tags": ["инвиз"],
            "purpose": "Раскрывает невидимых врагов",
            "active_tip": "Жми сразу в начале драки",
            "needs_review": False,
        },
        "blink": {
            "id": "blink",
            "opendota_id": 1,
            "name_en": "Blink Dagger",
            "name_ru": "Блинк",
            "category": "mobility",
            "is_major": True,
            "aliases": ["блинк"],
            "counters_tags": [],
            "purpose": "Мгновенный прыжок",
            "active_tip": "Прыгай в ключевую цель",
            "needs_review": False,
        },
        "diffusal_blade": {
            "id": "diffusal_blade",
            "opendota_id": 174,
            "name_en": "Diffusal Blade",
            "name_ru": "Диффуза",
            "category": "damage",
            "is_major": True,
            "aliases": ["диффуза"],
            "counters_tags": [],
            "purpose": "Выжигает ману и замедляет",
            "active_tip": "Нажимай на убегающего врага",
            "needs_review": False,
        },
    }
    matrix = {
        "инвиз": {
            "title": "Инвиз",
            "items": ["dust"],
            "how_to_counter": "Носи Dust of Appearance.",
            "avoid": "Не ходи без просвета.",
        }
    }

    (data_dir / "heroes.json").write_text(json.dumps(heroes, ensure_ascii=False), encoding="utf-8")
    (data_dir / "items.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    (data_dir / "neutral_items.json").write_text("{}", encoding="utf-8")
    (data_dir / "counter_matrix.json").write_text(json.dumps(matrix, ensure_ascii=False), encoding="utf-8")
    (data_dir / "glossary_ru.json").write_text("[]", encoding="utf-8")
    (data_dir / "system_prompt.txt").write_text("Test prompt", encoding="utf-8")
    (data_dir / "vision_prompt.txt").write_text("Vision prompt", encoding="utf-8")
    return KnowledgeBase(data_dir)


def test_hard_heroes_excluded_from_pick(tmp_path: Path) -> None:
    kb = _build_temp_kb(tmp_path)
    picks = kb.suggest_beginner_picks(role="carry", enemy_hero_ids=["riki"], limit=5)
    pick_ids = [hid for hid, _ in picks]
    assert "meepo" not in pick_ids
    assert "skeleton_king" in pick_ids


@pytest.mark.asyncio
async def test_storage_merge_and_reset_in_sqlite(tmp_path: Path) -> None:
    storage = MatchStorage(tmp_path / "match.db", max_enemies=5)
    await storage.init()

    # Step 1: initial pick query saves role and enemies
    ctx1 = await storage.merge_update(
        user_id=777,
        role="hard_support",
        enemies=["riki", "pudge"],
        last_mode="pick",
    )
    assert ctx1.role == "hard_support"
    assert ctx1.enemies == ["riki", "pudge"]

    # Step 2: follow-up query adds my_hero and enemy_items without losing previous enemies/role
    ctx2 = await storage.merge_update(
        user_id=777,
        my_hero="skeleton_king",
        enemy_items={"riki": ["diffusal_blade"]},
        game_minute=18,
        last_mode="items",
    )
    assert ctx2.role == "hard_support"
    assert ctx2.my_hero == "skeleton_king"
    assert "riki" in ctx2.enemies and "pudge" in ctx2.enemies
    assert ctx2.enemy_items == {"riki": ["diffusal_blade"]}
    assert ctx2.game_minute == 18

    # Step 3: reset clears everything
    await storage.reset_match(777)
    ctx3 = await storage.get_match(777)
    assert ctx3.is_empty() is True
    await storage.close()


@pytest.mark.asyncio
async def test_llm_failure_falls_back_gracefully(tmp_path: Path) -> None:
    kb = _build_temp_kb(tmp_path)
    settings = Settings(
        TELEGRAM_BOT_TOKEN="dummy",
        LLM_API_KEY="fake-key",
        LLM_MODEL="gpt-4o-mini",
        ENABLE_OPENDOTA_SYNC=False,
    )
    storage = MatchStorage(tmp_path / "test.db")
    await storage.init()

    llm = LLMClient(api_key="fake-key", base_url="https://example.invalid/v1", model="gpt-4o-mini")
    # Simulate API failure returning None
    llm.generate_advice = AsyncMock(return_value=None)  # type: ignore[method-assign]

    vision = VisionService(api_key="", base_url="", model="", enabled=False)
    opendota = OpenDotaSyncService(tmp_path / "data" / "cache", enable_sync=False)
    services = BotServices(
        settings=settings,
        kb=kb,
        storage=storage,
        llm=llm,
        vision=vision,
        opendota=opendota,
        rate_limiter=RateLimiter(),
    )

    ctx = MatchContext(user_id=1, my_hero="skeleton_king", role="carry", enemies=["riki"])
    reply = await generate_tactical_advice(services, ctx, "items", "что купить против рики?")
    await storage.close()
    await llm.close()

    assert "Дасты" in reply or "dust" in reply.lower()
    assert "временно недоступен" in reply.lower() or "локальной базе" in reply.lower()
