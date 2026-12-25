#!/usr/bin/env python3
"""Sync Layer A heroes snapshot from OpenDota API without overwriting Layer B data/heroes.json."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
HEROES_CACHE_PATH = CACHE_DIR / "opendota_heroes.json"
CURATED_HEROES_PATH = DATA_DIR / "heroes.json"
OPENDOTA_HERO_STATS_URL = "https://api.opendota.com/api/heroStats"


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp_path, path)


async def fetch_heroes(timeout: float = 25.0) -> List[Dict[str, Any]]:
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(timeout, connect=10.0),
        headers={"User-Agent": "dota2-beginner-tactical-bot-sync/1.0"},
    ) as client:
        resp = await client.get(OPENDOTA_HERO_STATS_URL)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, list) or not data:
            raise ValueError("OpenDota heroStats returned unexpected empty payload.")
        return data


def print_diff_report(raw_heroes: List[Dict[str, Any]]) -> None:
    curated: Dict[str, dict] = {}
    if CURATED_HEROES_PATH.exists():
        with CURATED_HEROES_PATH.open("r", encoding="utf-8") as f:
            curated = json.load(f)

    by_attr: Dict[str, List[str]] = {"str": [], "agi": [], "int": [], "all": []}
    missing: List[str] = []

    for h in sorted(raw_heroes, key=lambda x: (x.get("primary_attr", ""), x.get("localized_name", ""))):
        slug = str(h.get("name", "")).replace("npc_dota_hero_", "")
        attr = str(h.get("primary_attr", "all"))
        by_attr.setdefault(attr, []).append(slug)
        if slug not in curated:
            missing.append(f"{slug} (id={h.get('id')}, {h.get('localized_name')}, {attr}, {h.get('attack_type')})")

    print(f"[sync_heroes] OpenDota total heroes: {len(raw_heroes)}")
    for attr in ("str", "agi", "int", "all"):
        print(f"  - {attr}: {len(by_attr.get(attr, []))}")
    print(f"[sync_heroes] Curated data/heroes.json: {len(curated)} heroes (NOT overwritten)")
    print(f"[sync_heroes] Missing in Layer B: {len(missing)}")
    if missing:
        for line in missing[:25]:
            print(f"    * {line}")
        if len(missing) > 25:
            print(f"    ... and {len(missing) - 25} more")


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync OpenDota heroStats to data/cache/opendota_heroes.json.")
    parser.add_argument("--offline", action="store_true", help="Do not fetch; only inspect existing cache.")
    args = parser.parse_args()

    try:
        if args.offline:
            if not HEROES_CACHE_PATH.exists():
                print(f"[sync_heroes] Cache not found: {HEROES_CACHE_PATH}", file=sys.stderr)
                return 1
            with HEROES_CACHE_PATH.open("r", encoding="utf-8") as f:
                raw_heroes = json.load(f)
        else:
            raw_heroes = asyncio.run(fetch_heroes())
            atomic_write_json(HEROES_CACHE_PATH, raw_heroes)
            print(f"[sync_heroes] Saved snapshot -> {HEROES_CACHE_PATH}")

        print_diff_report(raw_heroes)
        return 0
    except Exception as exc:
        print(f"[sync_heroes] ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
