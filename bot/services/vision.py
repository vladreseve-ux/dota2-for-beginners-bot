from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI, RateLimitError

from bot.services.knowledge_base import KnowledgeBase

logger = logging.getLogger(__name__)

VALID_SCREEN_TYPES = {
    "draft",
    "scoreboard",
    "enemy_inventory",
    "my_inventory",
    "shop_or_build",
    "not_dota_or_blurry",
}
VALID_CONFIDENCES = {"high", "medium", "low"}
CONFIDENT_LEVELS = {"high", "medium"}

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", flags=re.DOTALL | re.IGNORECASE)


@dataclass
class ResolvedEntity:
    raw_name: str
    entity_id: Optional[str]
    confidence: str = "medium"

    @property
    def is_confident(self) -> bool:
        return self.confidence in CONFIDENT_LEVELS and self.entity_id is not None


@dataclass
class VisionResult:
    screen_type: str = "not_dota_or_blurry"
    confidence: str = "low"
    game_minute: Optional[int] = None
    detected_role_hint: Optional[str] = None
    my_hero: Optional[ResolvedEntity] = None
    allies: List[ResolvedEntity] = field(default_factory=list)
    enemies: List[ResolvedEntity] = field(default_factory=list)
    enemy_items: Dict[str, List[ResolvedEntity]] = field(default_factory=dict)
    my_items: List[ResolvedEntity] = field(default_factory=list)
    unmatched_names: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    error_message: Optional[str] = None
    raw_json: Optional[Dict[str, Any]] = None

    def confident_enemy_ids(self) -> List[str]:
        return _dedupe(e.entity_id for e in self.enemies if e.is_confident and e.entity_id)

    def confident_ally_ids(self) -> List[str]:
        return _dedupe(e.entity_id for e in self.allies if e.is_confident and e.entity_id)

    def confident_my_item_ids(self) -> List[str]:
        return _dedupe(e.entity_id for e in self.my_items if e.is_confident and e.entity_id)

    def confident_enemy_items_map(self) -> Dict[str, List[str]]:
        out: Dict[str, List[str]] = {}
        for hero_id, ents in self.enemy_items.items():
            ids = _dedupe(e.entity_id for e in ents if e.is_confident and e.entity_id)
            if ids:
                out[hero_id] = ids
        return out

    def suggested_mode(self) -> str:
        mapping = {
            "draft": "pick",
            "enemy_inventory": "items",
            "my_inventory": "items",
            "scoreboard": "items",
            "shop_or_build": "items",
        }
        return mapping.get(self.screen_type, "general")


def _dedupe(items) -> List[str]:
    seen = set()
    out: List[str] = []
    for x in items:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    """Resiliently extract the first valid JSON object from model output.

    Handles:
    - clean JSON;
    - markdown ```json ... ``` fenced blocks;
    - explanatory prose before and/or after the JSON object (even if later text contains braces).
    """
    if not raw_text:
        return None
    text = raw_text.strip()

    # 1. Direct parse
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # 2. Markdown code block(s)
    for m in _JSON_BLOCK_RE.finditer(text):
        try:
            parsed = json.loads(m.group(1))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue

    # 3. Scan for the first valid JSON object with JSONDecoder.raw_decode
    decoder = json.JSONDecoder()
    idx = 0
    while True:
        brace = text.find("{", idx)
        if brace == -1:
            break
        try:
            obj, _ = decoder.raw_decode(text, brace)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        idx = brace + 1

    return None


def _norm_conf(val: Any) -> str:
    s = str(val or "low").strip().lower()
    return s if s in VALID_CONFIDENCES else "low"


def _resolve_hero(raw_name: str, kb: KnowledgeBase) -> Optional[str]:
    if not raw_name:
        return None
    hit = kb.matcher.match_single_hero(raw_name, allow_fuzzy=True)
    if hit:
        return hit
    low = raw_name.strip().lower()
    for slug, raw in kb.opendota_heroes_by_slug.items():
        if slug == low or str(raw.get("localized_name", "")).lower() == low:
            return slug if slug in kb.heroes else None
    return None


def _resolve_item(raw_name: str, kb: KnowledgeBase) -> Optional[str]:
    if not raw_name:
        return None
    hit = kb.matcher.match_single_item(raw_name, allow_fuzzy=True)
    if hit:
        return hit
    hit_neutral = kb.matcher.match_single_neutral(raw_name, allow_fuzzy=True)
    if hit_neutral:
        return hit_neutral
    low = raw_name.strip().lower()
    for slug, raw in kb.opendota_items_by_slug.items():
        if slug == low or str(raw.get("dname", "")).lower() == low:
            if slug in kb.items or slug in kb.neutral_items:
                return slug
    return None


def parse_vision_payload(raw_text: str, kb: KnowledgeBase) -> Tuple[Optional[VisionResult], Optional[str]]:
    """Parse and post-validate JSON output from the vision model against KnowledgeBase."""
    payload = extract_json_object(raw_text)
    if payload is None:
        return None, "Не удалось разобрать JSON-ответ от vision-модели."

    screen_type = str(payload.get("screen_type") or "not_dota_or_blurry").strip()
    if screen_type not in VALID_SCREEN_TYPES:
        screen_type = "not_dota_or_blurry"

    res = VisionResult(
        screen_type=screen_type,
        confidence=_norm_conf(payload.get("confidence")),
        raw_json=payload,
    )

    minute_val = payload.get("game_minute")
    if isinstance(minute_val, (int, float)) and not isinstance(minute_val, bool):
        minute_int = int(minute_val)
        if 0 <= minute_int <= 180:
            res.game_minute = minute_int

    role_hint = payload.get("detected_role_hint")
    if isinstance(role_hint, str) and role_hint.strip():
        clean_role = role_hint.strip()
        res.detected_role_hint = kb.matcher.extract_role(clean_role) or (
            clean_role
            if clean_role in {"carry", "mid", "offlane", "soft_support", "hard_support"}
            else None
        )

    warnings = payload.get("warnings")
    if isinstance(warnings, list):
        res.warnings = [str(w).strip() for w in warnings if str(w).strip()]

    # my_hero
    raw_my_hero = payload.get("my_hero")
    if isinstance(raw_my_hero, dict) and raw_my_hero.get("raw_name"):
        rn = str(raw_my_hero["raw_name"]).strip()
        conf = _norm_conf(raw_my_hero.get("confidence"))
        hid = _resolve_hero(rn, kb)
        if hid:
            res.my_hero = ResolvedEntity(raw_name=rn, entity_id=hid, confidence=conf)
        else:
            res.unmatched_names.append(rn)

    # allies
    for entry in payload.get("allies") or []:
        if not isinstance(entry, dict) or not entry.get("raw_name"):
            continue
        rn = str(entry["raw_name"]).strip()
        conf = _norm_conf(entry.get("confidence"))
        hid = _resolve_hero(rn, kb)
        if hid:
            res.allies.append(ResolvedEntity(raw_name=rn, entity_id=hid, confidence=conf))
        else:
            res.unmatched_names.append(rn)

    # enemies
    for entry in payload.get("enemies") or []:
        if not isinstance(entry, dict) or not entry.get("raw_name"):
            continue
        rn = str(entry["raw_name"]).strip()
        conf = _norm_conf(entry.get("confidence"))
        hid = _resolve_hero(rn, kb)
        if hid:
            res.enemies.append(ResolvedEntity(raw_name=rn, entity_id=hid, confidence=conf))
        else:
            res.unmatched_names.append(rn)

    # enemy_items
    for block in payload.get("enemy_items") or []:
        if not isinstance(block, dict):
            continue
        hero_raw = str(block.get("hero_raw_name") or "").strip()
        hid = _resolve_hero(hero_raw, kb) if hero_raw else None
        if hero_raw and not hid:
            res.unmatched_names.append(hero_raw)
            continue
        if not hid:
            continue
        for item_entry in block.get("items") or []:
            if not isinstance(item_entry, dict) or not item_entry.get("raw_name"):
                continue
            irn = str(item_entry["raw_name"]).strip()
            iconf = _norm_conf(item_entry.get("confidence"))
            iid = _resolve_item(irn, kb)
            if iid:
                res.enemy_items.setdefault(hid, []).append(
                    ResolvedEntity(raw_name=irn, entity_id=iid, confidence=iconf)
                )
            else:
                res.unmatched_names.append(irn)

    # my_items
    for item_entry in payload.get("my_items") or []:
        if not isinstance(item_entry, dict) or not item_entry.get("raw_name"):
            continue
        irn = str(item_entry["raw_name"]).strip()
        iconf = _norm_conf(item_entry.get("confidence"))
        iid = _resolve_item(irn, kb)
        if iid:
            res.my_items.append(ResolvedEntity(raw_name=irn, entity_id=iid, confidence=iconf))
        else:
            res.unmatched_names.append(irn)

    res.unmatched_names = _dedupe(res.unmatched_names)
    return res, None


class VisionService:
    """In-memory screenshot parser using an OpenAI-compatible vision model."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        enabled: bool = True,
        timeout_seconds: int = 30,
    ) -> None:
        self.enabled = enabled
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or "https://api.openai.com/v1").strip()
        self.model = (model or "").strip()
        self.timeout_seconds = max(5, int(timeout_seconds))
        self._client: Optional[AsyncOpenAI] = None

        if self.is_available:
            self._client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=float(self.timeout_seconds),
                max_retries=0,
            )

    @property
    def is_available(self) -> bool:
        return bool(self.enabled and self.api_key and self.model)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None

    async def analyze_image(
        self,
        image_bytes: bytes,
        mime_type: str,
        kb: KnowledgeBase,
        user_caption: str = "",
    ) -> VisionResult:
        if not self._client:
            return VisionResult(
                error_message=(
                    "Распознавание скриншотов сейчас отключено или не настроена vision-модель. "
                    "Напиши героев и предметы текстом — я сразу помогу!"
                )
            )

        b64 = base64.b64encode(image_bytes).decode("ascii")
        data_uri = f"data:{mime_type};base64,{b64}"
        user_text = (
            f"Подпись игрока к скриншоту: {user_caption}\nИзвлеки только видимые данные строго в JSON."
            if user_caption
            else "Извлеки только видимые данные со скриншота Dota 2 строго в JSON."
        )

        # Up to 2 attempts: retries once on broken JSON or transient 429/timeout/5xx error
        for attempt in range(2):
            try:
                resp = await self._client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": kb.vision_prompt},
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": user_text},
                                {"type": "image_url", "image_url": {"url": data_uri}},
                            ],
                        },
                    ],
                    temperature=0.1,
                    max_tokens=900,
                )
                raw = (resp.choices[0].message.content or "").strip() if resp.choices else ""
            except (APITimeoutError, RateLimitError, APIConnectionError) as exc:
                logger.warning(
                    "Transient Vision API error (attempt %d): %s", attempt + 1, type(exc).__name__
                )
                if attempt == 0:
                    await asyncio.sleep(1.0)
                    continue
                return VisionResult(
                    error_message=(
                        "Vision-модель сейчас перегружена или не успела ответить. "
                        "Попробуй ещё раз через пару секунд или опиши героев и слоты текстом."
                    )
                )
            except APIStatusError as exc:
                logger.warning(
                    "Vision API HTTP status %s (attempt %d).", exc.status_code, attempt + 1
                )
                if attempt == 0 and exc.status_code in (429, 500, 502, 503, 504):
                    await asyncio.sleep(1.0)
                    continue
                if exc.status_code in (400, 404, 422):
                    return VisionResult(
                        error_message=(
                            "Выбранная vision-модель не поддерживает изображения или отклонила формат запроса. "
                            "Напиши героев и предметы текстом — я сразу помогу!"
                        )
                    )
                return VisionResult(
                    error_message=(
                        "Не удалось обработать скриншот через vision-модель (ошибка API). "
                        "Напиши героев и слоты текстом — разберём за пару секунд!"
                    )
                )
            except Exception as exc:
                # Never log base64 image payload
                logger.warning("Vision API request failed (attempt %d): %s", attempt + 1, type(exc).__name__)
                return VisionResult(
                    error_message=(
                        "Не удалось обработать скриншот через vision-модель. "
                        "Напиши героев и слоты текстом — разберём за пару секунд!"
                    )
                )

            parsed, err = parse_vision_payload(raw, kb)
            if parsed is not None:
                return parsed
            logger.warning("Vision JSON parse failed (attempt %d): %s", attempt + 1, err)

        return VisionResult(
            error_message=(
                "Vision-модель вернула некорректный формат данных. "
                "Попробуй отправить скриншот файлом без сжатия или опиши героев текстом."
            )
        )
