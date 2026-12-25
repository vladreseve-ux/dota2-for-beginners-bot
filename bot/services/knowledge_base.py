from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from bot.services.counter_engine import CounterAnalysis, CounterEngine
from bot.services.entity_matcher import EntityMatcher
from bot.services.storage import MatchContext

logger = logging.getLogger(__name__)

ROLE_NAMES_RU = {
    "carry": "Керри (поз. 1)",
    "mid": "Мид (поз. 2)",
    "offlane": "Оффлейн / Тройка (поз. 3)",
    "soft_support": "Четвёрка (поз. 4)",
    "hard_support": "Пятёрка (поз. 5)",
}


def _load_json(path: Path, default):
    if not path.exists():
        logger.warning("Data file not found: %s", path)
        return default
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as exc:
        logger.error("Failed to load JSON %s: %s", path, exc)
        return default


class KnowledgeBase:
    """In-memory curated Russian Dota 2 knowledge base + OpenDota cache helpers."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.cache_dir = self.data_dir / "cache"

        self.heroes: Dict[str, dict] = {}
        self.items: Dict[str, dict] = {}
        self.neutral_items: Dict[str, dict] = {}
        self.counter_matrix: Dict[str, dict] = {}
        self.glossary: List[dict] = []
        self.glossary_by_id: Dict[str, dict] = {}

        self.opendota_heroes_by_id: Dict[int, dict] = {}
        self.opendota_heroes_by_slug: Dict[str, dict] = {}
        self.opendota_items_by_slug: Dict[str, dict] = {}
        self.opendota_item_ids: Dict[str, str] = {}

        self.system_prompt: str = ""
        self.vision_prompt: str = ""

        self.matcher: EntityMatcher
        self.counter_engine: CounterEngine
        self.reload()

    def reload(self) -> None:
        self.heroes = _load_json(self.data_dir / "heroes.json", {})
        self.items = _load_json(self.data_dir / "items.json", {})
        self.neutral_items = _load_json(self.data_dir / "neutral_items.json", {})
        self.counter_matrix = _load_json(self.data_dir / "counter_matrix.json", {})
        self.glossary = _load_json(self.data_dir / "glossary_ru.json", [])
        self.glossary_by_id = {g["id"]: g for g in self.glossary if isinstance(g, dict) and g.get("id")}

        sys_path = self.data_dir / "system_prompt.txt"
        vis_path = self.data_dir / "vision_prompt.txt"
        self.system_prompt = sys_path.read_text(encoding="utf-8").strip() if sys_path.exists() else ""
        self.vision_prompt = vis_path.read_text(encoding="utf-8").strip() if vis_path.exists() else ""

        self.reload_opendota_cache()

        self.matcher = EntityMatcher(
            heroes=self.heroes,
            items=self.items,
            neutral_items=self.neutral_items,
            glossary=self.glossary,
        )
        self.counter_engine = CounterEngine(
            heroes=self.heroes,
            items=self.items,
            counter_matrix=self.counter_matrix,
        )

    def reload_opendota_cache(self) -> None:
        self.opendota_heroes_by_id.clear()
        self.opendota_heroes_by_slug.clear()
        raw_heroes = _load_json(self.cache_dir / "opendota_heroes.json", [])
        if isinstance(raw_heroes, list):
            for h in raw_heroes:
                hid = h.get("id")
                raw_name = str(h.get("name", ""))
                slug = raw_name.replace("npc_dota_hero_", "")
                if isinstance(hid, int):
                    self.opendota_heroes_by_id[hid] = h
                if slug:
                    self.opendota_heroes_by_slug[slug] = h

        raw_items = _load_json(self.cache_dir / "opendota_items.json", {})
        self.opendota_items_by_slug = raw_items if isinstance(raw_items, dict) else {}

        raw_item_ids = _load_json(self.cache_dir / "opendota_item_ids.json", {})
        self.opendota_item_ids = raw_item_ids if isinstance(raw_item_ids, dict) else {}

    def hero_name(self, hero_id: str) -> str:
        card = self.heroes.get(hero_id)
        if not card:
            return hero_id
        ru = card.get("name_ru") or ""
        en = card.get("name_en") or hero_id
        if ru and ru.lower() != en.lower():
            return f"{ru} ({en})"
        return en

    def hero_short_name(self, hero_id: str) -> str:
        card = self.heroes.get(hero_id)
        if not card:
            return hero_id
        return card.get("name_ru") or card.get("name_en") or hero_id

    def item_name(self, item_id: str) -> str:
        card = self.items.get(item_id) or self.neutral_items.get(item_id)
        if not card:
            return item_id
        ru = card.get("name_ru") or ""
        en = card.get("name_en") or item_id
        if ru and ru.lower() != en.lower():
            return f"{ru} ({en})"
        return en

    def item_short_name(self, item_id: str) -> str:
        card = self.items.get(item_id) or self.neutral_items.get(item_id)
        if not card:
            return item_id
        return card.get("name_ru") or card.get("name_en") or item_id

    def suggest_beginner_picks(
        self,
        role: Optional[str],
        enemy_hero_ids: Iterable[str],
        exclude_ids: Optional[Iterable[str]] = None,
        limit: int = 3,
    ) -> List[Tuple[str, str]]:
        """Suggest easy/medium heroes for beginners (NEVER difficulty=='hard')."""
        excluded = set(enemy_hero_ids) | set(exclude_ids or [])
        enemy_tags = set()
        for eid in enemy_hero_ids:
            card = self.heroes.get(eid)
            if card:
                enemy_tags.update(card.get("tags") or [])

        candidates: List[Tuple[float, str, str]] = []
        for hero_id, card in self.heroes.items():
            if hero_id in excluded:
                continue
            diff = card.get("difficulty", "medium")
            if diff == "hard":
                continue

            roles = card.get("roles") or []
            if role and role not in roles:
                continue

            score = 2.0 if diff == "easy" else 1.0
            hero_tags = set(card.get("tags") or [])
            reasons: List[str] = []

            if "простой" in hero_tags or "новичку" in hero_tags:
                score += 0.6

            # Counter synergies against enemy threat tags
            if "эскейп" in enemy_tags and (
                "точечный_контроль" in hero_tags or "сайленс_и_рут" in hero_tags
            ):
                score += 1.5
                reasons.append("хорошо ловит подвижных врагов контролем")
            if "инвиз" in enemy_tags and ("массовый_контроль" in hero_tags or "точечный_контроль" in hero_tags):
                score += 0.8
                reasons.append("надёжный контроль в драке")
            if "иллюзии" in enemy_tags and ("массовый_контроль" in hero_tags or "маг_прокаст" in hero_tags):
                score += 1.3
                reasons.append("быстро чистит иллюзии уроном по области")
            if "физ_урон" in enemy_tags and ("много_хп_броня" in hero_tags or "бкб_контроль" in hero_tags):
                score += 1.0
                reasons.append("плотный герой, тяжело убить с руки")
            if "маг_прокаст" in enemy_tags and ("много_хп_броня" in hero_tags or "хил_и_реген" in hero_tags):
                score += 0.9
                reasons.append("переживает вражеский прокаст")
            if "хил_и_реген" in enemy_tags and ("взрывной_берст" in hero_tags or "маг_прокаст" in hero_tags):
                score += 0.8
                reasons.append("хватает урона забрать цель за контроль")

            if not reasons:
                reasons.append(
                    "простой и надёжный герой для новичка на этой роли"
                    if diff == "easy"
                    else "стабильный выбор под твою роль"
                )

            candidates.append((score, hero_id, "; ".join(reasons[:2])))

        candidates.sort(key=lambda x: (-x[0], self.hero_short_name(x[1])))
        return [(hid, reason) for _, hid, reason in candidates[:limit]]

    def load_popularity_summary(self, hero_id: str) -> Optional[str]:
        card = self.heroes.get(hero_id)
        if not card:
            return None
        od_id = card.get("opendota_id")
        if not od_id:
            return None
        path = self.cache_dir / "popularity" / f"{od_id}.json"
        data = _load_json(path, None)
        if not isinstance(data, dict):
            return None

        parts: List[str] = []
        for stage_key, label in (
            ("early_game_items", "ранние"),
            ("mid_game_items", "мидгейм"),
            ("late_game_items", "лейт"),
        ):
            stage = data.get(stage_key)
            if not isinstance(stage, dict) or not stage:
                continue
            top_ids = sorted(stage.items(), key=lambda kv: kv[1], reverse=True)[:4]
            names = []
            for raw_id, _ in top_ids:
                slug = self.opendota_item_ids.get(str(raw_id))
                if slug and slug in self.items:
                    names.append(self.item_short_name(slug))
            if names:
                parts.append(f"{label}: {', '.join(names)}")
        return "; ".join(parts) if parts else None

    def load_matchups_summary(self, hero_id: str, enemy_ids: Iterable[str]) -> Optional[str]:
        card = self.heroes.get(hero_id)
        if not card:
            return None
        od_id = card.get("opendota_id")
        if not od_id:
            return None
        path = self.cache_dir / "matchups" / f"{od_id}.json"
        data = _load_json(path, None)
        if not isinstance(data, list):
            return None

        enemy_od_map = {}
        for eid in enemy_ids:
            ec = self.heroes.get(eid)
            if ec and ec.get("opendota_id"):
                enemy_od_map[ec["opendota_id"]] = eid

        notes: List[str] = []
        for row in data:
            opp_id = row.get("hero_id")
            games = row.get("games_played", 0)
            wins = row.get("wins", 0)
            if opp_id in enemy_od_map and games >= 50:
                wr = round(wins / games * 100, 1)
                notes.append(f"vs {self.hero_short_name(enemy_od_map[opp_id])}: {wr}% ({games} игр)")
        return ", ".join(notes) if notes else None

    def build_llm_context(
        self,
        ctx: MatchContext,
        mode: str,
        user_query: str,
        counter_analysis: CounterAnalysis,
        include_popularity: bool = False,
        include_matchups: bool = False,
    ) -> str:
        """Build a compact, focused context block for the LLM (never dumps the whole database)."""
        lines: List[str] = [f"РЕЖИМ ОТВЕТА: {mode}"]
        if ctx.role:
            lines.append(f"РОЛЬ ИГРОКА: {ROLE_NAMES_RU.get(ctx.role, ctx.role)}")
        if ctx.game_minute is not None:
            lines.append(f"МИНУТА ИГРЫ: {ctx.game_minute}")

        if ctx.my_hero and ctx.my_hero in self.heroes:
            hc = self.heroes[ctx.my_hero]
            core_names = [self.item_short_name(i) for i in hc.get("core_items", [])]
            lines.append(
                f"МОЙ ГЕРОЙ: {self.hero_name(ctx.my_hero)} "
                f"(сложность: {hc.get('difficulty')}, роли: {', '.join(hc.get('roles', []))})"
            )
            lines.append(f"  Базовые предметы: {', '.join(core_names)}")
            lines.append(f"  Прокачка: {hc.get('skill_priority', '')}")
            lines.append(f"  Кнопки в драке: {hc.get('buttons_tip', '')}")
            if hc.get("needs_review"):
                lines.append("  [!] Примечание: герой недавно менялся/новый, уточнить детали в патче.")
            if include_popularity:
                pop = self.load_popularity_summary(ctx.my_hero)
                if pop:
                    lines.append(f"  OpenDota популярные слоты: {pop}")
            if include_matchups and ctx.enemies:
                mu = self.load_matchups_summary(ctx.my_hero, ctx.enemies)
                if mu:
                    lines.append(f"  OpenDota матчапы: {mu}")

        if ctx.my_items:
            lines.append(
                "У МЕНЯ УЖЕ ЕСТЬ ПРЕДМЕТЫ: "
                + ", ".join(self.item_short_name(i) for i in ctx.my_items)
            )

        if ctx.allies:
            lines.append(
                "СОЮЗНИКИ: " + ", ".join(self.hero_short_name(a) for a in ctx.allies)
            )

        if ctx.enemies:
            lines.append("ВРАГИ:")
            for eid in ctx.enemies:
                ec = self.heroes.get(eid)
                if not ec:
                    lines.append(f"- {eid}")
                    continue
                tags_str = ", ".join(ec.get("tags", []))
                items_list = ctx.enemy_items.get(eid, [])
                items_str = (
                    f" | слоты врага: {', '.join(self.item_short_name(i) for i in items_list)}"
                    if items_list
                    else ""
                )
                lines.append(
                    f"- {self.hero_name(eid)} [теги: {tags_str}]{items_str}. "
                    f"Контр-совет: {ec.get('counter_tip', '')}"
                )

        if mode == "pick":
            picks = self.suggest_beginner_picks(
                role=ctx.role,
                enemy_hero_ids=ctx.enemies,
                exclude_ids=ctx.allies,
                limit=4,
            )
            if picks:
                lines.append("ПРОВЕРЕННЫЕ ПРОСТЫЕ КАНДИДАТЫ ДЛЯ НОВИЧКА (НЕ hard):")
                for hid, reason in picks:
                    lines.append(f"- {self.hero_name(hid)}: {reason}")

        if counter_analysis.threat_counts:
            top_threats = sorted(
                counter_analysis.threat_counts.items(), key=lambda kv: kv[1], reverse=True
            )[:5]
            lines.append(
                "ГЛАВНЫЕ УГРОЗЫ ВРАГА (counter_engine): "
                + ", ".join(f"{t} (x{c})" for t, c in top_threats)
            )
        if counter_analysis.recommended_items:
            rec_parts = []
            for rec in counter_analysis.recommended_items[:5]:
                ic = self.items.get(rec.item_id)
                purpose = ic.get("purpose", "") if ic else ""
                rec_parts.append(
                    f"{self.item_short_name(rec.item_id)} (против {', '.join(rec.matched_tags)}: {purpose})"
                )
            lines.append("РЕКОМЕНДОВАННЫЕ КОНТР-ПРЕДМЕТЫ:\n  • " + "\n  • ".join(rec_parts))
        if counter_analysis.special_warnings:
            lines.append("ВАЖНЫЕ ПРЕДУПРЕЖДЕНИЯ:\n  • " + "\n  • ".join(counter_analysis.special_warnings))
        if counter_analysis.avoid_tips:
            lines.append("ЧЕГО НЕ ДЕЛАТЬ:\n  • " + "\n  • ".join(counter_analysis.avoid_tips[:2]))

        lines.append(f"ЗАПРОС ИГРОКА: {user_query}")
        return "\n".join(lines)

    def format_fallback_advice(
        self,
        ctx: MatchContext,
        mode: str,
        counter_analysis: CounterAnalysis,
        reason_note: str = "AI-коуч сейчас недоступен — отвечаю по локальной базе и матрице контр-тегов.",
    ) -> str:
        """High-quality deterministic fallback response when LLM is unavailable."""
        lines: List[str] = [f"ℹ️ {reason_note}", ""]

        if mode == "pick":
            picks = self.suggest_beginner_picks(
                role=ctx.role,
                enemy_hero_ids=ctx.enemies,
                exclude_ids=ctx.allies,
                limit=3,
            )
            role_label = ROLE_NAMES_RU.get(ctx.role, "любая роль") if ctx.role else "твоя роль"
            lines.append(f"🎯 Простые пики ({role_label}):")
            if picks:
                for hid, reason in picks:
                    lines.append(f"• {self.hero_name(hid)} — {reason}")
            else:
                lines.append("• Укажи роль и 1–2 врагов, чтобы подобрать простых героев.")
            if counter_analysis.avoid_tips:
                lines.append(f"⚠️ Совет: {counter_analysis.avoid_tips[0]}")
            return "\n".join(lines)

        if mode == "skills":
            if ctx.my_hero and ctx.my_hero in self.heroes:
                hc = self.heroes[ctx.my_hero]
                lines.append(f"⬆️ Прокачка на {self.hero_name(ctx.my_hero)}:")
                lines.append(f"• {hc.get('skill_priority', 'Макси основной боевой скилл и бери ульт по готовности.')}")
                lines.append(f"• Кнопки: {hc.get('buttons_tip', '')}")
                if hc.get("needs_review"):
                    lines.append("• Уточни таланты в игре — герой недавно обновлялся.")
            else:
                lines.append("⬆️ Напиши, на каком ты герое (например: «что качать на ВК»), и я дам точный порядок прокачки.")
            return "\n".join(lines)

        if mode == "buttons":
            if ctx.my_hero and ctx.my_hero in self.heroes:
                hc = self.heroes[ctx.my_hero]
                lines.append(f"🎮 Как жать кнопки на {self.hero_name(ctx.my_hero)}:")
                lines.append(f"• {hc.get('buttons_tip', '')}")
            if ctx.enemies:
                first_enemy = self.heroes.get(ctx.enemies[0])
                if first_enemy and first_enemy.get("counter_tip"):
                    lines.append(
                        f"• Против {self.hero_short_name(ctx.enemies[0])}: {first_enemy['counter_tip']}"
                    )
            if counter_analysis.special_warnings:
                lines.append(f"⚠️ {counter_analysis.special_warnings[0]}")
            elif counter_analysis.avoid_tips:
                lines.append(f"⚠️ Не делай так: {counter_analysis.avoid_tips[0]}")
            if len(lines) <= 2:
                lines.append("🎮 Напиши своего героя и врагов, чтобы получить порядок кнопок в драке.")
            return "\n".join(lines)

        # items or general
        if ctx.my_hero and ctx.my_hero in self.heroes:
            hc = self.heroes[ctx.my_hero]
            core = [
                self.item_short_name(i)
                for i in hc.get("core_items", [])
                if i not in ctx.my_items
            ]
            if core:
                lines.append(f"🛒 Базовые слоты на {self.hero_short_name(ctx.my_hero)}: {', '.join(core[:3])}")

        if counter_analysis.recommended_items:
            lines.append("🛡 Контр-предметы против текущих врагов:")
            for rec in counter_analysis.recommended_items[:3]:
                ic = self.items.get(rec.item_id)
                purpose = ic.get("purpose", "") if ic else ""
                active = ic.get("active_tip", "") if ic else ""
                extra = f" ({active})" if active else ""
                lines.append(f"• {self.item_short_name(rec.item_id)} — {purpose}{extra}")

        if counter_analysis.special_warnings:
            lines.append(f"⚠️ {counter_analysis.special_warnings[0]}")
        elif counter_analysis.avoid_tips:
            lines.append(f"⚠️ {counter_analysis.avoid_tips[0]}")

        if mode == "general" and ctx.my_hero and ctx.my_hero in self.heroes:
            lines.append(f"🎮 В драке: {self.heroes[ctx.my_hero].get('buttons_tip', '')}")

        if len(lines) <= 2:
            lines.append("Напиши своего героя, роль или врагов (например: «я на 5 против пуджа и бриста»), и я соберу совет.")
        return "\n".join(lines)

    def format_hero_card(self, hero_id: str) -> str:
        card = self.heroes[hero_id]
        roles_str = ", ".join(ROLE_NAMES_RU.get(r, r) for r in card.get("roles", []))
        diff_map = {"easy": "Лёгкий (отлично новичку)", "medium": "Средний", "hard": "Сложный (не для старта)"}
        core_str = ", ".join(self.item_short_name(i) for i in card.get("core_items", []))
        tags_str = ", ".join(card.get("tags", []))
        lines = [
            f"🦸 {self.hero_name(hero_id)}",
            f"Роли: {roles_str}",
            f"Сложность: {diff_map.get(card.get('difficulty', 'medium'), card.get('difficulty'))}",
            f"Сильные стороны/теги: {tags_str}",
            f"🛒 Базовые слоты: {core_str}",
            f"⬆️ Прокачка: {card.get('skill_priority', '')}",
            f"🎮 Кнопки в драке: {card.get('buttons_tip', '')}",
            f"🛡 Как контрить: {card.get('counter_tip', '')}",
        ]
        if card.get("needs_review"):
            lines.append("⚠️ Примечание: герой новый или недавно переработан — уточни мелкие детали в игре.")
        return "\n".join(lines)

    def format_item_card(self, item_id: str, is_neutral: bool = False) -> str:
        card = self.neutral_items[item_id] if is_neutral else self.items[item_id]
        lines = [f"🎒 {self.item_name(item_id)}"]
        if is_neutral:
            tier = card.get("tier", "unknown")
            roles = ", ".join(ROLE_NAMES_RU.get(r, r) for r in card.get("best_for_roles", []))
            lines.append(f"Нейтральный предмет (Тир {tier})")
            if roles:
                lines.append(f"Кому лучше: {roles}")
        lines.append(f"Зачем брать: {card.get('purpose', '')}")
        if card.get("active_tip"):
            lines.append(f"Как жать: {card['active_tip']}")
        ctags = card.get("counters_tags") or []
        if ctags:
            lines.append(f"Контрит: {', '.join(ctags)}")
        if card.get("needs_review"):
            lines.append("⚠️ Уточни детали предмета в текущем патче.")
        return "\n".join(lines)

    def format_glossary_card(self, term_id: str) -> str:
        entry = self.glossary_by_id[term_id]
        return (
            f"📖 {entry['term']}\n\n"
            f"Что это: {entry['short_def']}\n"
            f"Что делать новичку: {entry['example_action']}"
        )
