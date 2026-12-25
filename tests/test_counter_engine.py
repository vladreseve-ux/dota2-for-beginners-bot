from __future__ import annotations

import json
from pathlib import Path

from bot.services.counter_engine import CounterEngine

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _load_matrix() -> dict:
    with (DATA_DIR / "counter_matrix.json").open("r", encoding="utf-8") as f:
        return json.load(f)


def _sample_engine() -> CounterEngine:
    heroes = {
        "riki": {
            "id": "riki",
            "name_en": "Riki",
            "name_ru": "Рики",
            "roles": ["carry"],
            "tags": ["инвиз", "физ_урон", "сайленс_и_рут"],
        },
        "phantom_assassin": {
            "id": "phantom_assassin",
            "name_en": "Phantom Assassin",
            "name_ru": "Фантомка",
            "roles": ["carry"],
            "tags": ["физ_урон", "уклон_миссы", "сильные_пассивки", "взрывной_берст"],
        },
        "bristleback": {
            "id": "bristleback",
            "name_en": "Bristleback",
            "name_ru": "Бристлбэк",
            "roles": ["offlane"],
            "tags": ["сильные_пассивки", "хил_и_реген", "много_хп_броня"],
        },
        "zeus": {
            "id": "zeus",
            "name_en": "Zeus",
            "name_ru": "Зевс",
            "roles": ["mid"],
            "tags": ["маг_прокаст", "глобалка", "взрывной_берст"],
        },
    }
    items = {
        "dust": {"id": "dust", "name_ru": "Дасты", "purpose": "Раскрывает инвиз"},
        "ward_sentry": {"id": "ward_sentry", "name_ru": "Сентри", "purpose": "Просвет инвиза"},
        "glimmer_cape": {"id": "glimmer_cape", "name_ru": "Глиммер", "purpose": "Сейв и маг-резист"},
        "force_staff": {"id": "force_staff", "name_ru": "Форс Стафф", "purpose": "Толкает из тучки"},
        "ghost": {"id": "ghost", "name_ru": "Гост", "purpose": "Защита от физ-урона"},
        "monkey_king_bar": {"id": "monkey_king_bar", "name_ru": "МКБ", "purpose": "Бьёт сквозь миссы"},
        "silver_edge": {"id": "silver_edge", "name_ru": "Сильвер", "purpose": "Отключает пассивки"},
        "black_king_bar": {"id": "black_king_bar", "name_ru": "БКБ", "purpose": "Защита от магии"},
        "butterfly": {"id": "butterfly", "name_ru": "Бабочка", "purpose": "Уклонение"},
        "blade_mail": {"id": "blade_mail", "name_ru": "Блейдмейл", "purpose": "Возврат урона"},
    }
    return CounterEngine(heroes=heroes, items=items, counter_matrix=_load_matrix())


def test_support_vs_carry_recommendations_differ() -> None:
    engine = _sample_engine()
    support_res = engine.analyze(
        enemy_hero_ids=["phantom_assassin", "riki"],
        my_role="hard_support",
        top_n=5,
    )
    carry_res = engine.analyze(
        enemy_hero_ids=["phantom_assassin", "riki"],
        my_role="carry",
        top_n=5,
    )
    support_ids = [r.item_id for r in support_res.recommended_items]
    carry_ids = [r.item_id for r in carry_res.recommended_items]

    # Support should prioritize defensive/detection items, not MKB/Silver Edge
    assert any(i in support_ids[:4] for i in ("ghost", "force_staff", "glimmer_cape", "dust", "ward_sentry"))
    assert "monkey_king_bar" not in support_ids[:3]

    # Carry should get MKB / BKB / Silver Edge / Dust high up
    assert any(i in carry_ids[:4] for i in ("monkey_king_bar", "silver_edge", "black_king_bar", "manta"))


def test_enemy_items_add_threat_tags_and_warnings() -> None:
    engine = _sample_engine()
    res = engine.analyze(
        enemy_hero_ids=["bristleback"],
        enemy_item_ids=["butterfly", "blade_mail"],
        my_role="carry",
    )
    assert "уклон_миссы" in res.threat_counts
    assert any("Blade Mail" in w for w in res.special_warnings)
    assert any("Butterfly" in w for w in res.special_warnings)
    top_ids = [r.item_id for r in res.recommended_items]
    assert "monkey_king_bar" in top_ids or "bloodthorn" in top_ids
