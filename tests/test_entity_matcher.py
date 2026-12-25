from __future__ import annotations

from pathlib import Path

from bot.services.entity_matcher import EntityMatcher, normalize_text
from bot.services.knowledge_base import KnowledgeBase

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _make_sample_matcher() -> EntityMatcher:
    heroes = {
        "skeleton_king": {
            "id": "skeleton_king",
            "name_en": "Wraith King",
            "name_ru": "Врейс Кинг",
            "aliases": ["вк", "wk", "врейс кинг", "леорик", "скелет"],
        },
        "phantom_assassin": {
            "id": "phantom_assassin",
            "name_en": "Phantom Assassin",
            "name_ru": "Фантом Ассасин",
            "aliases": ["па", "pa", "мортра", "фантомка", "фантом ассасин"],
        },
        "pudge": {
            "id": "pudge",
            "name_en": "Pudge",
            "name_ru": "Пудж",
            "aliases": ["пудж", "падж", "мясник"],
        },
        "bristleback": {
            "id": "bristleback",
            "name_en": "Bristleback",
            "name_ru": "Бристлбэк",
            "aliases": ["брист", "бристл", "бристлбэк", "еж"],
        },
        "slark": {
            "id": "slark",
            "name_en": "Slark",
            "name_ru": "Сларк",
            "aliases": ["сларк", "жаба"],
        },
        "slardar": {
            "id": "slardar",
            "name_en": "Slardar",
            "name_ru": "Слардар",
            "aliases": ["слардар", "селедка"],
        },
        "lion": {
            "id": "lion",
            "name_en": "Lion",
            "name_ru": "Лион",
            "aliases": ["лион"],
        },
        "lina": {
            "id": "lina",
            "name_en": "Lina",
            "name_ru": "Лина",
            "aliases": ["лина"],
        },
        "antimage": {
            "id": "antimage",
            "name_en": "Anti-Mage",
            "name_ru": "Анти-Маг",
            "aliases": ["ам", "am", "антимаг", "анти маг"],
        },
        "axe": {
            "id": "axe",
            "name_en": "Axe",
            "name_ru": "Акс",
            "aliases": ["акс", "акса", "аксу", "аксом", "аксе"],
        },
        "nevermore": {
            "id": "nevermore",
            "name_en": "Shadow Fiend",
            "name_ru": "Шадоу Финд",
            "aliases": ["сф", "sf", "финд", "невермор"],
        },
        "crystal_maiden": {
            "id": "crystal_maiden",
            "name_en": "Crystal Maiden",
            "name_ru": "Кристал Мейден",
            "aliases": ["цм", "cm", "цмка", "кристалка"],
        },
    }
    items = {
        "black_king_bar": {
            "id": "black_king_bar",
            "name_en": "Black King Bar",
            "name_ru": "БКБ",
            "aliases": ["бкб", "bkb", "блэк кинг бар", "аватар"],
        },
        "butterfly": {
            "id": "butterfly",
            "name_en": "Butterfly",
            "name_ru": "Бабочка",
            "aliases": ["бабочка", "батерфляй", "butterfly"],
        },
        "force_staff": {
            "id": "force_staff",
            "name_en": "Force Staff",
            "name_ru": "Форс Стафф",
            "aliases": ["фс", "форс", "форс стафф", "форсик"],
        },
    }
    glossary = [
        {
            "id": "dispel",
            "term": "Диспел",
            "aliases": ["диспел", "развеивание"],
            "short_def": "Снятие эффектов.",
            "example_action": "Нажми Манту или Лотус.",
        }
    ]
    return EntityMatcher(heroes=heroes, items=items, neutral_items={}, glossary=glossary)


def test_short_alias_word_boundaries_no_false_positives() -> None:
    matcher = _make_sample_matcher()
    safe_sentence = (
        "вконтакте америка папа сфера складывать бристоль банка сокращать "
        "блокнот лимон аксиома доктор цмокать амбар папка"
    )
    assert matcher.find_heroes_in_text(safe_sentence) == []
    assert matcher.find_items_in_text(safe_sentence) == []


def test_russian_cases_and_slang_parsing() -> None:
    matcher = _make_sample_matcher()
    pq = matcher.parse_query("22 минута, на вк против фантомки с бабочкой, что купить?")
    assert pq.game_minute == 22
    assert pq.my_hero == "skeleton_king"
    assert pq.enemies == ["phantom_assassin"]
    assert pq.enemy_items == {"phantom_assassin": ["butterfly"]}
    assert pq.intent == "items"

    # Explicit case checks across slang
    assert matcher.find_heroes_in_text("против пуджа, мортры и бриста") == [
        "pudge",
        "phantom_assassin",
        "bristleback",
    ]
    assert matcher.find_heroes_in_text("закрыть фантомку на цм и сф") == [
        "phantom_assassin",
        "crystal_maiden",
        "nevermore",
    ]
    assert matcher.find_items_in_text("собрал бкб против бабочки") == [
        "black_king_bar",
        "butterfly",
    ]


def test_role_and_multi_enemy_parsing() -> None:
    matcher = _make_sample_matcher()
    pq = matcher.parse_query("я на 5, против пуджа и бриста, что взять и как жать?")
    assert pq.role == "hard_support"
    assert pq.enemies == ["pudge", "bristleback"]

    assert matcher.extract_role("играю на керри") == "carry"
    assert matcher.extract_role("поз 2") == "mid"
    assert matcher.extract_role("на тройке") == "offlane"
    assert matcher.extract_role("четвёрка роум") == "soft_support"
    assert matcher.extract_role("фуллсап поз 5") == "hard_support"


def test_similar_hero_names_do_not_collide() -> None:
    matcher = _make_sample_matcher()
    assert matcher.find_heroes_in_text("против сларка") == ["slark"]
    assert matcher.find_heroes_in_text("против слардара") == ["slardar"]
    assert matcher.find_heroes_in_text("против лиона") == ["lion"]
    assert matcher.find_heroes_in_text("против лины") == ["lina"]
    assert matcher.find_heroes_in_text("против антимага") == ["antimage"]
    assert matcher.find_heroes_in_text("против акса") == ["axe"]


def test_reset_and_minute_formats() -> None:
    matcher = _make_sample_matcher()
    assert matcher.is_reset_phrase("Давай новый матч") is True
    assert matcher.is_reset_phrase("новая игра") is True
    assert matcher.is_reset_phrase("следующая катка") is True
    assert matcher.extract_minute("22:30 идем на рошана") == 22
    assert matcher.extract_minute("15 минута что собрать") == 15
    assert matcher.extract_minute("на 20й минуте") == 20
    assert normalize_text("Ёлка и БКБ!") == "елка и бкб"


def test_real_kb_short_aliases_safe_corpus() -> None:
    kb = KnowledgeBase(DATA_DIR)
    if not kb.heroes:
        return
    safe_words = [
        "вконтакте",
        "америка",
        "папа",
        "сфера",
        "складывать",
        "бристоль",
        "банка",
        "сокращать",
        "блокнот",
        "лимон",
        "аксиома",
        "доктор",
    ]
    for word in safe_words:
        assert kb.matcher.find_heroes_in_text(word) == [], f"False hero match on '{word}'"
        assert kb.matcher.find_items_in_text(word) == [], f"False item match on '{word}'"
