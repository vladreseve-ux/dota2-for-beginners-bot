#!/usr/bin/env python3
"""Sync Layer A items snapshot from OpenDota API and build items_sync_report.json.

Never overwrites curated Layer B files (data/items.json, data/neutral_items.json).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
ITEMS_CACHE_PATH = CACHE_DIR / "opendota_items.json"
ITEM_IDS_CACHE_PATH = CACHE_DIR / "opendota_item_ids.json"
REPORT_PATH = CACHE_DIR / "items_sync_report.json"
CURATED_ITEMS_PATH = DATA_DIR / "items.json"
CURATED_NEUTRALS_PATH = DATA_DIR / "neutral_items.json"

OPENDOTA_ITEMS_URL = "https://api.opendota.com/api/constants/items"
OPENDOTA_ITEM_IDS_URL = "https://api.opendota.com/api/constants/item_ids"

# Explicit exclusions for retired, event, cosmetic, hero-innate, or duplicate upgrade entries
RETIRED_OR_EVENT_ITEMS: Dict[str, str] = {
    "diffusal_blade_2": "retired item (historical replay entry)",
    "necronomicon": "retired item",
    "necronomicon_2": "retired item",
    "necronomicon_3": "retired item",
    "stout_shield": "retired item",
    "poor_mans_shield": "retired item",
    "iron_talon": "retired item",
    "hood_of_defiance": "retired item",
    "medallion_of_courage": "retired item",
    "ring_of_aquila": "retired item",
    "wraith_pact": "retired item",
    "trident": "retired item",
    "tome_of_knowledge": "retired item",
    "courier": "automatic unit (not bought in modern Dota 2)",
    "flying_courier": "automatic unit (not bought in modern Dota 2)",
    "tango_single": "shared variant covered by tango",
    "ward_dispenser": "combined inventory stack of ward_observer + ward_sentry",
    "aghanims_shard_roshan": "consumable variant covered by aghanims_shard",
    "ultimate_scepter_roshan": "Roshan variant covered by ultimate_scepter_2",
    "dagon_2": "upgrade tier covered by dagon",
    "dagon_3": "upgrade tier covered by dagon",
    "dagon_4": "upgrade tier covered by dagon",
    "dagon_5": "upgrade tier covered by dagon",
    "great_famango": "upgrade tier covered by famango",
    "greater_famango": "upgrade tier covered by famango",
    "pocket_roshan": "event / custom mode item",
    "pocket_tower": "event / custom mode item",
    "mutation_tombstone": "event / mutation mode item",
    "stone_of_recall": "event / retired consumable",
    "horn_of_battle": "event / special mode consumable",
    "horn_of_battle_greater": "event / special mode consumable",
    "madstone_bundle": "neutral crafting resource token (not a wearable slot)",
    "furion_gold_bag": "hero-specific event/ability drop",
    "tidehunter_fish": "hero-specific event/ability drop",
    "black_grimoire": "hero-specific innate item (Warlock)",
    "grisgris": "hero-specific innate item (Witch Doctor)",
    "muertas_gun": "hero-specific event/innate item (Muerta)",
    "foragers_kit": "hero/event mode item",
    "foragers_health": "hero/event mode item",
    "foragers_stats": "hero/event mode item",
    "foragers_mana": "hero/event mode item",
    "brick": "event / special item",
    "balmhook": "event / special item",
    "divine_regalia_broken": "broken state of divine_regalia",
    "mango_tree": "retired neutral consumable",
    "royal_jelly": "retired neutral consumable",
    "repair_kit": "retired neutral consumable",
    "greater_faerie_fire": "retired neutral consumable",
    "elixer": "retired neutral consumable",
    "tome_of_aghanim": "retired neutral consumable",
    "third_eye": "retired neutral item",
    "fusion_rune": "retired neutral consumable",
}

# Zero-cost shop/Roshan/map consumables that belong in main items.json
ZERO_COST_MAIN_ITEMS = {
    "ward_observer",
    "aegis",
    "roshans_banner",
    "famango",
    "royale_with_cheese",
}

# Current/recent Dota 2 neutral artifacts (7.37–7.40+ pool) + enhancements.
# Legacy retired neutral items are logged in excluded so data/neutral_items.json stays clean and relevant.
ACTIVE_NEUTRAL_ARTIFACTS = {
    # Tier 1–2 / recent artifacts
    "mana_draught",
    "rippers_lash",
    "polliwog_charm",
    "kobold_cup",
    "dormant_curio",
    "sisters_shroud",
    "spark_of_courage",
    "trusty_shovel",
    "occult_bracelet",
    "safety_bubble",
    "pig_pole",
    "unstable_wand",
    "chipped_vest",
    "weighted_dice",
    "ash_legion_shield",
    "foragers_kit",
    "spellslinger",
    "stonefeather_satchel",
    "enchanters_bauble",
    # Tier 2–3 artifacts
    "gossamer_cape",
    "searing_signet",
    "essence_ring",
    "gale_guard",
    "brigands_blade",
    "misericorde",
    "gunpowder_gauntlets",
    "jidi_pollen_bag",
    "serrated_shiv",
    "whisper_of_the_dread",
    "nemesis_curse",
    "defiant_shell",
    "ogre_seal_totem",
    "vindicators_axe",
    "grove_bow",
    "pupils_gift",
    "enchanted_quiver",
    "paladin_sword",
    "craggy_coat",
    "cloak_of_flames",
    "magnifying_monocle",
    "prophets_pendulum",
    "harmonizer",
    "conjurers_catalyst",
    "partisans_brand",
    "red_ledger",
    "berserkers_hood",
    "vile_phial",
    "nothl_sigil",
    # Tier 4 artifacts
    "crippling_crossbow",
    "pyrrhic_cloak",
    "outworld_staff",
    "dezun_bloodrite",
    "giant_maul",
    "mind_breaker",
    "ninja_gear",
    "timeless_relic",
    "rattlecage",
    "avianas_feather",
    "havoc_hammer",
    "trickster_cloak",
    "stormcrafter",
    "ascetic_cap",
    "martyrs_plate",
    "riftshadow_prism",
    "metamorphic_mandible",
    "idol_of_screeauk",
    "flayers_bota",
    "claszian_timepiece",
    # Tier 5 artifacts
    "stygian_desolator",
    "fallen_sky",
    "demonicon",
    "mirror_shield",
    "minotaur_horn",
    "seer_stone",
    "unrelenting_eye",
    "divine_regalia",
    "helm_of_the_undying",
    "pirate_hat",
    "force_boots",
    "giants_ring",
    "apex",
    "eldwurms_edda",
    "helm_of_the_hivemind",
    "book_of_shadows",
    "unwavering_condition",
}


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp_path, path)


async def fetch_opendota_items(timeout: float = 25.0) -> Tuple[Dict[str, Any], Dict[str, str]]:
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(timeout, connect=10.0),
        headers={"User-Agent": "dota2-beginner-tactical-bot-sync/1.0"},
    ) as client:
        resp_items = await client.get(OPENDOTA_ITEMS_URL)
        resp_items.raise_for_status()
        items = resp_items.json()
        if not isinstance(items, dict) or not items:
            raise ValueError("OpenDota /constants/items returned unexpected empty payload.")

        try:
            resp_ids = await client.get(OPENDOTA_ITEM_IDS_URL)
            resp_ids.raise_for_status()
            item_ids = resp_ids.json()
        except Exception:
            item_ids = {str(v["id"]): k for k, v in items.items() if isinstance(v, dict) and v.get("id") is not None}

        return items, item_ids


def classify_items(raw_items: Dict[str, Any]) -> Dict[str, Any]:
    main_items: List[str] = []
    neutral_items: List[str] = []
    excluded: Dict[str, str] = {}

    for slug, info in sorted(raw_items.items()):
        if not isinstance(info, dict):
            excluded[slug] = "non-object entry"
            continue

        if slug.startswith("recipe_"):
            excluded[slug] = "recipe entry"
            continue

        if slug.startswith("river_painter"):
            excluded[slug] = "cosmetic river vial"
            continue

        if slug.startswith("ofrenda"):
            excluded[slug] = "event item (Muerta / Ofrenda)"
            continue

        if slug.startswith("tier") and slug.endswith("_token"):
            excluded[slug] = "neutral tier token placeholder"
            continue

        if slug in RETIRED_OR_EVENT_ITEMS:
            excluded[slug] = RETIRED_OR_EVENT_ITEMS[slug]
            continue

        dname = info.get("dname")
        if not dname or not str(dname).strip():
            excluded[slug] = "hidden/unnamed stub (no dname)"
            continue

        cost = info.get("cost")
        qual = info.get("qual")

        # Neutral enchantments (7.38+ system)
        if slug.startswith("enhancement_"):
            neutral_items.append(slug)
            continue

        # Active zero-cost shop / Roshan / Lotus items
        if slug in ZERO_COST_MAIN_ITEMS:
            main_items.append(slug)
            continue

        # Active shop items with positive cost
        if isinstance(cost, int) and cost > 0:
            main_items.append(slug)
            continue

        # Neutral artifacts (cost == 0 or null, no shop qual or in active neutral set)
        if slug in ACTIVE_NEUTRAL_ARTIFACTS:
            neutral_items.append(slug)
            continue

        if (cost == 0 or cost is None) and not qual:
            excluded[slug] = "legacy/retired neutral item (not in active neutral pool)"
            continue

        excluded[slug] = f"unclassified zero/null cost item (qual={qual}, cost={cost})"

    return {
        "total_raw": len(raw_items),
        "main_count": len(main_items),
        "neutral_count": len(neutral_items),
        "excluded_count": len(excluded),
        "main_items": main_items,
        "neutral_items": neutral_items,
        "excluded": excluded,
    }


def print_diff_report(report: Dict[str, Any]) -> None:
    curated_items = {}
    if CURATED_ITEMS_PATH.exists():
        curated_items = json.loads(CURATED_ITEMS_PATH.read_text(encoding="utf-8"))
    curated_neutrals = {}
    if CURATED_NEUTRALS_PATH.exists():
        curated_neutrals = json.loads(CURATED_NEUTRALS_PATH.read_text(encoding="utf-8"))

    missing_main = [s for s in report["main_items"] if s not in curated_items]
    missing_neutral = [s for s in report["neutral_items"] if s not in curated_neutrals]

    print(
        f"[sync_items] Raw={report['total_raw']} | Main={report['main_count']} | "
        f"Neutral={report['neutral_count']} | Excluded={report['excluded_count']}"
    )
    print(f"[sync_items] Curated data/items.json: {len(curated_items)} (missing: {len(missing_main)})")
    print(f"[sync_items] Curated data/neutral_items.json: {len(curated_neutrals)} (missing: {len(missing_neutral)})")
    if missing_main:
        print("  Sample missing main:", ", ".join(missing_main[:20]))
    if missing_neutral:
        print("  Sample missing neutral:", ", ".join(missing_neutral[:20]))


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync OpenDota items constants and build items_sync_report.json.")
    parser.add_argument("--offline", action="store_true", help="Do not fetch; classify existing cached snapshot.")
    args = parser.parse_args()

    try:
        if args.offline:
            if not ITEMS_CACHE_PATH.exists():
                print(f"[sync_items] Cache not found: {ITEMS_CACHE_PATH}", file=sys.stderr)
                return 1
            raw_items = json.loads(ITEMS_CACHE_PATH.read_text(encoding="utf-8"))
        else:
            raw_items, item_ids = asyncio.run(fetch_opendota_items())
            atomic_write_json(ITEMS_CACHE_PATH, raw_items)
            atomic_write_json(ITEM_IDS_CACHE_PATH, item_ids)
            print(f"[sync_items] Saved snapshots -> {ITEMS_CACHE_PATH}, {ITEM_IDS_CACHE_PATH}")

        report = classify_items(raw_items)
        atomic_write_json(REPORT_PATH, report)
        print(f"[sync_items] Saved sync report -> {REPORT_PATH}")
        print_diff_report(report)
        return 0
    except Exception as exc:
        print(f"[sync_items] ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
