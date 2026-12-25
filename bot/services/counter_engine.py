from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple


# Threat tags added when an enemy has already purchased a specific item
ENEMY_ITEM_THREAT_TAGS: Dict[str, List[str]] = {
    "butterfly": ["уклон_миссы", "физ_урон"],
    "radiance": ["уклон_миссы", "маг_прокаст"],
    "silver_edge": ["инвиз", "взрывной_берст"],
    "invis_sword": ["инвиз"],
    "glimmer_cape": ["инвиз", "сильные_баффы"],
    "heart": ["хил_и_реген", "много_хп_броня"],
    "satanic": ["хил_и_реген"],
    "bloodstone": ["хил_и_реген", "маг_прокаст"],
    "blade_mail": ["физ_урон"],
    "sphere": ["сильные_баффы"],
    "lotus_orb": ["сильные_баффы"],
    "ghost": ["сильные_баффы"],
    "ethereal_blade": ["сильные_баффы", "маг_прокаст", "взрывной_берст"],
    "aeon_disk": ["сильные_баффы"],
    "wind_waker": ["сильные_баффы", "эскейп"],
    "orchid": ["сайленс_и_рут"],
    "bloodthorn": ["сайленс_и_рут", "физ_урон"],
    "sheepstick": ["точечный_контроль"],
    "rod_of_atos": ["сайленс_и_рут"],
    "gungir": ["сайленс_и_рут", "массовый_контроль"],
    "diffusal_blade": ["манадрейн"],
    "disperser": ["манадрейн"],
    "manta": ["иллюзии"],
    "dagon": ["взрывной_берст", "маг_прокаст"],
    "dagon_2": ["взрывной_берст", "маг_прокаст"],
    "dagon_3": ["взрывной_берст", "маг_прокаст"],
    "dagon_4": ["взрывной_берст", "маг_прокаст"],
    "dagon_5": ["взрывной_берст", "маг_прокаст"],
    "shivas_guard": ["много_хп_броня"],
    "assault": ["много_хп_броня", "физ_урон"],
    "skadi": ["много_хп_броня"],
    "abyssal_blade": ["бкб_контроль", "точечный_контроль"],
}

ENEMY_ITEM_WARNINGS: Dict[str, str] = {
    "blade_mail": "У врага Blade Mail — не бей его, пока горят шипы (или нажимай BKB / Satanic).",
    "black_king_bar": "У врага уже есть BKB — не трать магический прокаст в жёлтый щит, пережди или дай контроль сквозь BKB.",
    "sphere": "У врага Linken's Sphere — сбей её дешёвым направленным скиллом/предметом перед главным ультом.",
    "lotus_orb": "У врага Lotus Orb — не кидай опасный направленный стан/ульт в активный щит, иначе он отразится в тебя.",
    "aeon_disk": "У врага Aeon Disk — сначала сбей диск, потом отдавай главные кнопки (или сними бафф через Nullifier).",
    "butterfly": "У врага Butterfly (уклонение) — корам с руки срочно нужен Monkey King Bar или Bloodthorn.",
    "silver_edge": "У врага Silver Edge — носи Dust/Sentry и помни, что удар из инвиза отключит твои пассивки.",
}

SUPPORT_ROLES = {"soft_support", "hard_support"}
CORE_ROLES = {"carry", "mid"}

SUPPORT_PREFERRED_ITEMS: Set[str] = {
    "glimmer_cape",
    "force_staff",
    "ghost",
    "lotus_orb",
    "dust",
    "ward_sentry",
    "solar_crest",
    "pavise",
    "aeon_disk",
    "cyclone",
    "spirit_vessel",
    "rod_of_atos",
    "pipe",
    "guardian_greaves",
    "magic_wand",
    "arcane_boots",
    "infused_raindrop",
    "wind_waker",
    "gem",
}

SUPPORT_HEAVY_CORE_ITEMS: Set[str] = {
    "monkey_king_bar",
    "silver_edge",
    "skadi",
    "bfury",
    "mjollnir",
    "radiance",
    "satanic",
    "butterfly",
    "desolator",
    "abyssal_blade",
    "bloodthorn",
    "nullifier",
    "manta",
    "disperser",
    "assault",
    "mage_slayer",
    "maelstrom",
}

CORE_PREFERRED_ITEMS: Set[str] = {
    "black_king_bar",
    "manta",
    "silver_edge",
    "monkey_king_bar",
    "skadi",
    "satanic",
    "sphere",
    "nullifier",
    "bloodthorn",
    "orchid",
    "disperser",
    "mjollnir",
    "bfury",
    "abyssal_blade",
    "sheepstick",
    "butterfly",
    "desolator",
    "dust",
    "magic_wand",
    "mage_slayer",
    "gungir",
    "shivas_guard",
}

CORE_LOW_PRIORITY_ITEMS: Set[str] = {
    "pavise",
    "solar_crest",
    "guardian_greaves",
    "glimmer_cape",
    "arcane_boots",
}

OFFLANE_PREFERRED_ITEMS: Set[str] = {
    "pipe",
    "crimson_guard",
    "lotus_orb",
    "shivas_guard",
    "heavens_halberd",
    "blade_mail",
    "assault",
    "spirit_vessel",
    "black_king_bar",
    "eternal_shroud",
    "guardian_greaves",
    "force_staff",
    "dust",
    "ward_sentry",
    "aeon_disk",
    "mage_slayer",
}


@dataclass
class RecommendedItem:
    item_id: str
    score: float
    matched_tags: List[str] = field(default_factory=list)


@dataclass
class CounterAnalysis:
    threat_counts: Dict[str, int] = field(default_factory=dict)
    threat_sources: Dict[str, List[str]] = field(default_factory=dict)
    recommended_items: List[RecommendedItem] = field(default_factory=list)
    special_warnings: List[str] = field(default_factory=list)
    how_to_counter: List[str] = field(default_factory=list)
    avoid_tips: List[str] = field(default_factory=list)


class CounterEngine:
    """Deterministic counter-item and threat analyzer independent of any LLM."""

    def __init__(
        self,
        heroes: Dict[str, dict],
        items: Dict[str, dict],
        counter_matrix: Dict[str, dict],
    ) -> None:
        self.heroes = heroes
        self.items = items
        self.counter_matrix = counter_matrix

    def analyze(
        self,
        enemy_hero_ids: Iterable[str],
        enemy_item_ids: Optional[Iterable[str]] = None,
        my_role: Optional[str] = None,
        my_hero_id: Optional[str] = None,
        my_items: Optional[Iterable[str]] = None,
        top_n: int = 6,
    ) -> CounterAnalysis:
        result = CounterAnalysis()
        owned_items = set(my_items or [])

        # 1. Gather threat tags from enemy heroes
        for hero_id in enemy_hero_ids:
            card = self.heroes.get(hero_id)
            if not card:
                continue
            hero_label = card.get("name_ru") or card.get("name_en") or hero_id
            for tag in card.get("tags", []) or []:
                if tag in self.counter_matrix:
                    result.threat_counts[tag] = result.threat_counts.get(tag, 0) + 1
                    result.threat_sources.setdefault(tag, [])
                    if hero_label not in result.threat_sources[tag]:
                        result.threat_sources[tag].append(hero_label)

        # 2. Gather threat tags & warnings from already purchased enemy items
        seen_warnings: Set[str] = set()
        for item_id in enemy_item_ids or []:
            item_card = self.items.get(item_id)
            item_label = (
                (item_card.get("name_ru") or item_card.get("name_en"))
                if item_card
                else item_id
            )
            for tag in ENEMY_ITEM_THREAT_TAGS.get(item_id, []):
                if tag in self.counter_matrix:
                    # Bought counter-worthy items carry high immediate urgency
                    result.threat_counts[tag] = result.threat_counts.get(tag, 0) + 2
                    result.threat_sources.setdefault(tag, [])
                    src = f"предмет {item_label}"
                    if src not in result.threat_sources[tag]:
                        result.threat_sources[tag].append(src)
            warn = ENEMY_ITEM_WARNINGS.get(item_id)
            if warn and warn not in seen_warnings:
                seen_warnings.add(warn)
                result.special_warnings.append(warn)

        if not result.threat_counts:
            return result

        # Infer role from my_hero if role is not explicitly set
        effective_role = my_role
        if not effective_role and my_hero_id and my_hero_id in self.heroes:
            roles = self.heroes[my_hero_id].get("roles") or []
            if roles:
                effective_role = roles[0]

        # 3. Score counter items from counter_matrix
        item_scores: Dict[str, float] = {}
        item_tags: Dict[str, List[str]] = {}

        sorted_threats = sorted(
            result.threat_counts.items(), key=lambda kv: kv[1], reverse=True
        )

        for tag, count in sorted_threats:
            entry = self.counter_matrix.get(tag)
            if not entry:
                continue
            for idx, item_id in enumerate(entry.get("items", [])):
                # Higher weight for top-ranked items in matrix + repeated threat tags
                position_bonus = max(0.4, 1.3 - idx * 0.15)
                base_points = count * position_bonus
                item_scores[item_id] = item_scores.get(item_id, 0.0) + base_points
                item_tags.setdefault(item_id, [])
                if tag not in item_tags[item_id]:
                    item_tags[item_id].append(tag)

        # Apply role weighting & owned-item de-duplication
        scored_list: List[RecommendedItem] = []
        for item_id, score in item_scores.items():
            adj_score = score
            if effective_role in SUPPORT_ROLES:
                if item_id in SUPPORT_PREFERRED_ITEMS:
                    adj_score *= 1.65
                elif item_id in SUPPORT_HEAVY_CORE_ITEMS:
                    adj_score *= 0.25
                elif item_id == "black_king_bar":
                    adj_score *= 0.65
            elif effective_role in CORE_ROLES:
                if item_id in CORE_PREFERRED_ITEMS:
                    adj_score *= 1.35
                elif item_id in CORE_LOW_PRIORITY_ITEMS:
                    adj_score *= 0.45
            elif effective_role == "offlane":
                if item_id in OFFLANE_PREFERRED_ITEMS:
                    adj_score *= 1.45
                elif item_id in {"bfury", "butterfly", "desolator"}:
                    adj_score *= 0.55

            # Already owned items drop down so we suggest the NEXT slot
            if item_id in owned_items:
                adj_score *= 0.15

            scored_list.append(
                RecommendedItem(
                    item_id=item_id,
                    score=round(adj_score, 2),
                    matched_tags=item_tags[item_id],
                )
            )

        scored_list.sort(key=lambda r: r.score, reverse=True)
        result.recommended_items = scored_list[:top_n]

        # 4. Collect concise tips & avoid notes for top 3 threat tags
        for tag, _ in sorted_threats[:3]:
            entry = self.counter_matrix.get(tag, {})
            how = entry.get("how_to_counter")
            avoid = entry.get("avoid")
            if how:
                result.how_to_counter.append(f"{entry.get('title', tag)}: {how}")
            if avoid:
                result.avoid_tips.append(avoid)

        return result
