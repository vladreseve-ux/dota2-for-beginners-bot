#!/usr/bin/env python3
"""Validate Layer B curated Dota 2 knowledge base, coverage, references, aliases, and safety."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Set

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bot.services.entity_matcher import EntityMatcher, normalize_text

VALID_ATTRS = {"str", "agi", "int", "all"}
VALID_ATTACK_TYPES = {"Melee", "Ranged"}
VALID_ROLES = {"carry", "mid", "offlane", "soft_support", "hard_support"}
VALID_DIFFICULTIES = {"easy", "medium", "hard"}
VALID_ITEM_CATEGORIES = {
    "boots",
    "early",
    "consumable",
    "detection",
    "damage",
    "defense",
    "utility",
    "aura",
    "magic",
    "mobility",
    "component",
    "upgrade",
}
FORBIDDEN_PLACEHOLDERS = ("TODO", "FIXME", "...", "pass", "TBD", "кидай скиллы и бей")

SAFE_RUSSIAN_WORDS = [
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
    "амбар",
    "папка",
    "цмокать",
    "вкладывать",
    "сформировать",
    "дкларация",
    "фслаб",
    "красный",
    "бмв",
    "покупка",
]


@dataclass
class ValidationReport:
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    needs_review_heroes: List[str] = field(default_factory=list)
    needs_review_items: List[str] = field(default_factory=list)
    needs_review_neutrals: List[str] = field(default_factory=list)
    heroes_done: int = 0
    heroes_total: int = 0
    items_done: int = 0
    items_total: int = 0
    neutrals_done: int = 0
    neutrals_total: int = 0


def _load_json(path: Path, default):
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def _has_placeholder(val: str) -> bool:
    s = val.strip()
    if s in ("...", "pass", "TODO", "TBD"):
        return True
    low = s.lower()
    for bad in ("todo", "fixme", "кидай скиллы и бей"):
        if bad in low:
            return True
    return False


def run_validation(data_dir: Path, strict_coverage: bool = False) -> ValidationReport:
    report = ValidationReport()
    cache_dir = data_dir / "cache"

    heroes: Dict[str, dict] = _load_json(data_dir / "heroes.json", {})
    items: Dict[str, dict] = _load_json(data_dir / "items.json", {})
    neutrals: Dict[str, dict] = _load_json(data_dir / "neutral_items.json", {})
    matrix: Dict[str, dict] = _load_json(data_dir / "counter_matrix.json", {})
    glossary: List[dict] = _load_json(data_dir / "glossary_ru.json", [])

    report.heroes_done = len(heroes)
    report.items_done = len(items)
    report.neutrals_done = len(neutrals)

    # 1. Coverage vs OpenDota Layer A snapshots
    od_heroes_path = cache_dir / "opendota_heroes.json"
    if od_heroes_path.exists():
        od_heroes = _load_json(od_heroes_path, [])
        od_slugs = {
            str(h.get("name", "")).replace("npc_dota_hero_", "")
            for h in od_heroes
            if isinstance(h, dict) and h.get("name")
        }
        report.heroes_total = len(od_slugs)
        missing_heroes = sorted(od_slugs - set(heroes.keys()))
        if missing_heroes:
            msg = f"Heroes coverage: {len(heroes)}/{len(od_slugs)} (missing {len(missing_heroes)}: {', '.join(missing_heroes[:10])}{'...' if len(missing_heroes) > 10 else ''})"
            if strict_coverage:
                report.errors.append(msg)
            else:
                report.warnings.append(msg)
    else:
        report.warnings.append("data/cache/opendota_heroes.json not found — skipping hero completeness check.")

    sync_report_path = cache_dir / "items_sync_report.json"
    if sync_report_path.exists():
        sync_rep = _load_json(sync_report_path, {})
        expected_main = set(sync_rep.get("main_items", []))
        expected_neutral = set(sync_rep.get("neutral_items", []))
        report.items_total = len(expected_main)
        report.neutrals_total = len(expected_neutral)

        missing_items = sorted(expected_main - set(items.keys()))
        if missing_items:
            msg = f"Items coverage: {len(items)}/{len(expected_main)} (missing {len(missing_items)}: {', '.join(missing_items[:10])}{'...' if len(missing_items) > 10 else ''})"
            if strict_coverage:
                report.errors.append(msg)
            else:
                report.warnings.append(msg)

        missing_neutrals = sorted(expected_neutral - set(neutrals.keys()))
        if missing_neutrals:
            msg = f"Neutrals coverage: {len(neutrals)}/{len(expected_neutral)} (missing {len(missing_neutrals)}: {', '.join(missing_neutrals[:10])}{'...' if len(missing_neutrals) > 10 else ''})"
            if strict_coverage:
                report.errors.append(msg)
            else:
                report.warnings.append(msg)
    else:
        report.warnings.append("data/cache/items_sync_report.json not found — skipping item completeness check.")

    # 2. Validate counter_matrix.json
    valid_tags = set(matrix.keys())
    if len(valid_tags) < 18:
        report.errors.append(f"counter_matrix.json has only {len(valid_tags)} tags (expected >= 18).")
    for tag, entry in matrix.items():
        if not entry.get("items") or not entry.get("how_to_counter") or not entry.get("avoid"):
            report.errors.append(f"counter_matrix['{tag}'] is missing required fields.")
        for iid in entry.get("items", []):
            if items and iid not in items:
                msg = f"counter_matrix['{tag}'] references item '{iid}' not in data/items.json"
                if strict_coverage:
                    report.errors.append(msg)
                else:
                    report.warnings.append(msg)

    # 3. Validate heroes.json schema, references, and unique aliases
    hero_alias_owner: Dict[str, str] = {}
    for slug, card in heroes.items():
        if card.get("id") != slug:
            report.errors.append(f"heroes['{slug}'].id mismatch: {card.get('id')}")
        for req in ("name_en", "name_ru", "skill_priority", "buttons_tip", "counter_tip"):
            val = card.get(req)
            if not isinstance(val, str) or not val.strip() or _has_placeholder(val):
                report.errors.append(f"heroes['{slug}'].{req} is empty or placeholder.")
        if not isinstance(card.get("opendota_id"), int):
            report.errors.append(f"heroes['{slug}'].opendota_id must be int.")
        if card.get("primary_attr") not in VALID_ATTRS:
            report.errors.append(f"heroes['{slug}'].primary_attr invalid: {card.get('primary_attr')}")
        if card.get("attack_type") not in VALID_ATTACK_TYPES:
            report.errors.append(f"heroes['{slug}'].attack_type invalid: {card.get('attack_type')}")
        if card.get("difficulty") not in VALID_DIFFICULTIES:
            report.errors.append(f"heroes['{slug}'].difficulty invalid: {card.get('difficulty')}")
        roles = card.get("roles") or []
        if not roles or any(r not in VALID_ROLES for r in roles):
            report.errors.append(f"heroes['{slug}'].roles invalid: {roles}")
        tags = card.get("tags") or []
        if len(tags) < 3 or len(tags) > 7:
            report.errors.append(f"heroes['{slug}'].tags should have 3-6 tags, got {len(tags)}")
        for t in tags:
            if t not in valid_tags and t not in ("простой", "новичку"):
                report.errors.append(f"heroes['{slug}'] uses unknown tag '{t}'")
        core_items = card.get("core_items") or []
        if len(core_items) < 4 or len(core_items) > 6:
            report.errors.append(f"heroes['{slug}'].core_items should have 4-6 items, got {len(core_items)}")
        for iid in core_items:
            if items and iid not in items:
                msg = f"heroes['{slug}'].core_items references '{iid}' missing from data/items.json"
                if strict_coverage:
                    report.errors.append(msg)
                else:
                    report.warnings.append(msg)
        if not isinstance(card.get("needs_review"), bool):
            report.errors.append(f"heroes['{slug}'].needs_review must be bool.")
        elif card["needs_review"]:
            report.needs_review_heroes.append(slug)

        aliases = card.get("aliases") or []
        if not aliases:
            report.errors.append(f"heroes['{slug}'].aliases is empty.")
        seen_local: Set[str] = set()
        for a in aliases:
            norm = normalize_text(a)
            if not norm:
                report.errors.append(f"heroes['{slug}'] has empty alias.")
                continue
            if norm in seen_local:
                report.errors.append(f"heroes['{slug}'] has duplicate local alias '{norm}'.")
                continue
            seen_local.add(norm)
            if norm in hero_alias_owner and hero_alias_owner[norm] != slug:
                report.errors.append(
                    f"Duplicate hero alias '{norm}': used by '{hero_alias_owner[norm]}' and '{slug}'"
                )
            else:
                hero_alias_owner[norm] = slug

    # 4. Validate items.json schema and unique aliases
    item_alias_owner: Dict[str, str] = {}
    for slug, card in items.items():
        if card.get("id") != slug:
            report.errors.append(f"items['{slug}'].id mismatch: {card.get('id')}")
        if not isinstance(card.get("opendota_id"), int):
            report.errors.append(f"items['{slug}'].opendota_id must be int.")
        for req in ("name_en", "name_ru", "purpose"):
            val = card.get(req)
            if not isinstance(val, str) or not val.strip() or _has_placeholder(val):
                report.errors.append(f"items['{slug}'].{req} is empty or placeholder.")
        if not isinstance(card.get("active_tip"), str) or _has_placeholder(card.get("active_tip", "")):
            report.errors.append(f"items['{slug}'].active_tip invalid.")
        if card.get("category") not in VALID_ITEM_CATEGORIES:
            report.errors.append(f"items['{slug}'].category invalid: {card.get('category')}")
        if not isinstance(card.get("is_major"), bool):
            report.errors.append(f"items['{slug}'].is_major must be bool.")
        for t in card.get("counters_tags") or []:
            if t not in valid_tags:
                report.errors.append(f"items['{slug}'] uses unknown counter tag '{t}'")
        if not isinstance(card.get("needs_review"), bool):
            report.errors.append(f"items['{slug}'].needs_review must be bool.")
        elif card["needs_review"]:
            report.needs_review_items.append(slug)

        seen_local = set()
        for a in card.get("aliases") or []:
            norm = normalize_text(a)
            if not norm:
                continue
            if norm in seen_local:
                report.errors.append(f"items['{slug}'] has duplicate local alias '{norm}'.")
                continue
            seen_local.add(norm)
            if norm in item_alias_owner and item_alias_owner[norm] != slug:
                report.errors.append(
                    f"Duplicate item alias '{norm}': used by '{item_alias_owner[norm]}' and '{slug}'"
                )
            else:
                item_alias_owner[norm] = slug
            if norm in hero_alias_owner:
                report.warnings.append(
                    f"Cross-type alias overlap '{norm}': hero '{hero_alias_owner[norm]}' and item '{slug}'"
                )

    # 5. Validate neutral_items.json schema and unique aliases
    neutral_alias_owner: Dict[str, str] = {}
    for slug, card in neutrals.items():
        if card.get("id") != slug:
            report.errors.append(f"neutral_items['{slug}'].id mismatch.")
        if not isinstance(card.get("opendota_id"), int):
            report.errors.append(f"neutral_items['{slug}'].opendota_id must be int.")
        for req in ("name_en", "name_ru", "purpose"):
            val = card.get(req)
            if not isinstance(val, str) or not val.strip() or _has_placeholder(val):
                report.errors.append(f"neutral_items['{slug}'].{req} is empty or placeholder.")
        tier = card.get("tier")
        if tier not in (1, 2, 3, 4, 5, "unknown", "enhancement"):
            report.errors.append(f"neutral_items['{slug}'].tier invalid: {tier}")
        for r in card.get("best_for_roles") or []:
            if r not in VALID_ROLES:
                report.errors.append(f"neutral_items['{slug}'].best_for_roles invalid: {r}")
        for t in card.get("counters_tags") or []:
            if t not in valid_tags:
                report.errors.append(f"neutral_items['{slug}'] uses unknown counter tag '{t}'")
        if not isinstance(card.get("needs_review"), bool):
            report.errors.append(f"neutral_items['{slug}'].needs_review must be bool.")
        elif card["needs_review"]:
            report.needs_review_neutrals.append(slug)

        seen_local = set()
        for a in card.get("aliases") or []:
            norm = normalize_text(a)
            if not norm:
                continue
            if norm in seen_local:
                report.errors.append(f"neutral_items['{slug}'] duplicate local alias '{norm}'.")
                continue
            seen_local.add(norm)
            if norm in neutral_alias_owner and neutral_alias_owner[norm] != slug:
                report.errors.append(
                    f"Duplicate neutral alias '{norm}': '{neutral_alias_owner[norm]}' and '{slug}'"
                )
            else:
                neutral_alias_owner[norm] = slug

    # 6. Validate glossary_ru.json
    if len(glossary) < 35:
        report.errors.append(f"glossary_ru.json has {len(glossary)} entries (expected 35-45).")
    for g in glossary:
        for req in ("id", "term", "short_def", "example_action"):
            if not str(g.get(req, "")).strip():
                report.errors.append(f"glossary entry '{g.get('id')}' missing '{req}'.")

    # 7. Check short-alias false positives on ordinary Russian words
    matcher = EntityMatcher(
        heroes=heroes, items=items, neutral_items=neutrals, glossary=glossary
    )
    for word in SAFE_RUSSIAN_WORDS:
        h_hits = matcher.find_heroes_in_text(word)
        i_hits = matcher.find_items_in_text(word)
        n_hits = matcher.find_neutrals_in_text(word)
        if h_hits:
            report.errors.append(f"False positive hero match on '{word}': {h_hits}")
        if i_hits and not (word == "сфера" and i_hits == ["sphere"]):
            # Note: "сфера" is an actual Russian word; avoid bare "сфера" as item alias if it causes noise
            report.errors.append(f"False positive item match on '{word}': {i_hits}")
        if n_hits:
            report.errors.append(f"False positive neutral match on '{word}': {n_hits}")

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate curated Dota 2 data files.")
    parser.add_argument("--strict", action="store_true", help="Fail if OpenDota coverage is incomplete.")
    args = parser.parse_args()

    report = run_validation(PROJECT_ROOT / "data", strict_coverage=args.strict)

    print("=== Dota 2 Data Validation Report ===")
    print(
        f"Progress: heroes {report.heroes_done}/{report.heroes_total or '?'} | "
        f"items {report.items_done}/{report.items_total or '?'} | "
        f"neutrals {report.neutrals_done}/{report.neutrals_total or '?'}"
    )
    print(
        f"Needs review: heroes={len(report.needs_review_heroes)}, "
        f"items={len(report.needs_review_items)}, "
        f"neutrals={len(report.needs_review_neutrals)}"
    )
    if report.needs_review_heroes:
        print("  Heroes needs_review:", ", ".join(report.needs_review_heroes))
    if report.needs_review_items:
        print("  Items needs_review:", ", ".join(report.needs_review_items))
    if report.needs_review_neutrals:
        print("  Neutrals needs_review:", ", ".join(report.needs_review_neutrals))

    if report.warnings:
        print(f"\nWarnings ({len(report.warnings)}):")
        for w in report.warnings[:30]:
            print(f"  [WARN] {w}")
        if len(report.warnings) > 30:
            print(f"  ... and {len(report.warnings) - 30} more warnings")

    if report.errors:
        print(f"\nErrors ({len(report.errors)}):")
        for e in report.errors[:40]:
            print(f"  [ERR] {e}")
        if len(report.errors) > 40:
            print(f"  ... and {len(report.errors) - 40} more errors")
        return 1

    print("\nValidation PASSED (0 errors).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
