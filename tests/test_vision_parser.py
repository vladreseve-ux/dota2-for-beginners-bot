from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.handlers.photo import _format_vision_summary_html, detect_document_image_mime
from bot.services.knowledge_base import KnowledgeBase
from bot.services.vision import VisionService, extract_json_object, parse_vision_payload


def _mini_kb(tmp_path: Path) -> KnowledgeBase:
    data_dir = tmp_path / "data"
    (data_dir / "cache").mkdir(parents=True)
    heroes = {
        "skeleton_king": {
            "id": "skeleton_king",
            "name_en": "Wraith King",
            "name_ru": "Врейс Кинг",
            "aliases": ["вк", "wraith king"],
        },
        "phantom_assassin": {
            "id": "phantom_assassin",
            "name_en": "Phantom Assassin",
            "name_ru": "Фантомка",
            "aliases": ["па", "мортра", "phantom assassin"],
        },
        "pudge": {
            "id": "pudge",
            "name_en": "Pudge",
            "name_ru": "Пудж",
            "aliases": ["пудж", "pudge"],
        },
    }
    items = {
        "butterfly": {
            "id": "butterfly",
            "name_en": "Butterfly",
            "name_ru": "Бабочка",
            "aliases": ["бабочка", "butterfly"],
        },
        "black_king_bar": {
            "id": "black_king_bar",
            "name_en": "Black King Bar",
            "name_ru": "БКБ",
            "aliases": ["бкб", "bkb"],
        },
    }
    (data_dir / "heroes.json").write_text(json.dumps(heroes, ensure_ascii=False), encoding="utf-8")
    (data_dir / "items.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    (data_dir / "neutral_items.json").write_text("{}", encoding="utf-8")
    (data_dir / "counter_matrix.json").write_text("{}", encoding="utf-8")
    (data_dir / "glossary_ru.json").write_text("[]", encoding="utf-8")
    (data_dir / "vision_prompt.txt").write_text("Return JSON only.", encoding="utf-8")
    return KnowledgeBase(data_dir)


def test_parse_markdown_wrapped_json_and_entities(tmp_path: Path) -> None:
    kb = _mini_kb(tmp_path)
    raw = """Вот результат:
```json
{
  "screen_type": "enemy_inventory",
  "confidence": "high",
  "game_minute": 24,
  "detected_role_hint": "carry",
  "my_hero": {"raw_name": "Wraith King", "confidence": "high"},
  "allies": [],
  "enemies": [
    {"raw_name": "Phantom Assassin", "confidence": "high"},
    {"raw_name": "Pudge", "confidence": "low"}
  ],
  "enemy_items": [
    {
      "hero_raw_name": "Phantom Assassin",
      "items": [
        {"raw_name": "Butterfly", "confidence": "high"},
        {"raw_name": "Mystery Sword 999", "confidence": "low"}
      ]
    }
  ],
  "my_items": [
    {"raw_name": "Black King Bar", "confidence": "medium"}
  ],
  "warnings": ["Одна иконка размыта"]
}
```
"""
    res, err = parse_vision_payload(raw, kb)
    assert err is None
    assert res is not None
    assert res.screen_type == "enemy_inventory"
    assert res.game_minute == 24
    assert res.my_hero is not None and res.my_hero.entity_id == "skeleton_king"
    assert res.confident_enemy_ids() == ["phantom_assassin"]
    assert len(res.enemies) == 2
    assert res.confident_enemy_items_map() == {"phantom_assassin": ["butterfly"]}
    assert res.confident_my_item_ids() == ["black_king_bar"]
    assert "Mystery Sword 999" in res.unmatched_names
    assert res.suggested_mode() == "items"

    html_block = _format_vision_summary_html(res, kb)
    assert "Пудж (?)" in html_block
    assert "Mystery Sword 999 (?)" in html_block


def test_extract_json_with_surrounding_prose_and_trailing_braces(tmp_path: Path) -> None:
    kb = _mini_kb(tmp_path)
    raw = (
        'Я посмотрел картинку, вот данные: '
        '{"screen_type": "draft", "confidence": "medium", "game_minute": null, '
        '"enemies": [{"raw_name": "Pudge", "confidence": "high"}], "warnings": []} '
        'Примечание: {это просто текст в фигурных скобках после JSON}.'
    )
    res, err = parse_vision_payload(raw, kb)
    assert err is None
    assert res is not None
    assert res.screen_type == "draft"
    assert res.confident_enemy_ids() == ["pudge"]


def test_parse_not_dota_screen(tmp_path: Path) -> None:
    kb = _mini_kb(tmp_path)
    raw = json.dumps(
        {
            "screen_type": "not_dota_or_blurry",
            "confidence": "low",
            "game_minute": None,
            "detected_role_hint": None,
            "my_hero": None,
            "allies": [],
            "enemies": [],
            "enemy_items": [],
            "my_items": [],
            "warnings": ["На фото не экран Dota 2"],
        },
        ensure_ascii=False,
    )
    res, err = parse_vision_payload(raw, kb)
    assert err is None
    assert res is not None
    assert res.screen_type == "not_dota_or_blurry"
    assert res.confidence == "low"
    assert "На фото не экран Dota 2" in res.warnings


def test_parse_broken_json_handled_cleanly(tmp_path: Path) -> None:
    kb = _mini_kb(tmp_path)
    assert extract_json_object("not valid json at all") is None
    res, err = parse_vision_payload("{broken: json", kb)
    assert res is None
    assert err is not None


@pytest.mark.asyncio
async def test_vision_service_retries_once_on_broken_json(tmp_path: Path) -> None:
    kb = _mini_kb(tmp_path)
    service = VisionService(
        api_key="test-key",
        base_url="https://example.invalid/v1",
        model="vision-test",
        enabled=True,
    )

    broken_resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="{not valid json"))]
    )
    valid_resp = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=json.dumps(
                        {
                            "screen_type": "scoreboard",
                            "confidence": "high",
                            "game_minute": 18,
                            "enemies": [{"raw_name": "Phantom Assassin", "confidence": "high"}],
                            "warnings": [],
                        }
                    )
                )
            )
        ]
    )

    mock_create = AsyncMock(side_effect=[broken_resp, valid_resp])
    service._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=mock_create)),
        close=AsyncMock(),
    )

    result = await service.analyze_image(b"\x89PNG\r\n\x1a\n", "image/png", kb)
    await service.close()

    assert mock_create.await_count == 2
    assert result.error_message is None
    assert result.screen_type == "scoreboard"
    assert result.game_minute == 18
    assert result.confident_enemy_ids() == ["phantom_assassin"]


def test_detect_document_image_mime_handles_empty_or_generic_mime() -> None:
    doc_empty_mime = SimpleNamespace(mime_type=None, file_name="dota_tab.PNG")
    assert detect_document_image_mime(doc_empty_mime) == "image/png"

    doc_octet = SimpleNamespace(mime_type="application/octet-stream", file_name="screen.jpeg")
    assert detect_document_image_mime(doc_octet) == "image/jpeg"

    doc_webp = SimpleNamespace(mime_type="", file_name="inv.webp")
    assert detect_document_image_mime(doc_webp) == "image/webp"

    doc_pdf = SimpleNamespace(mime_type="application/pdf", file_name="guide.pdf")
    assert detect_document_image_mime(doc_pdf) is None
