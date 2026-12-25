#!/usr/bin/env python3
"""Atomically merge a JSON batch into data/heroes.json, data/items.json, or data/neutral_items.json."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"

TARGETS = {
    "heroes": DATA_DIR / "heroes.json",
    "items": DATA_DIR / "items.json",
    "neutral_items": DATA_DIR / "neutral_items.json",
}


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp_path, path)


def merge_batch(target_name: str, batch_data: Dict[str, dict], overwrite_existing: bool = True) -> tuple[int, int, int]:
    if target_name not in TARGETS:
        raise ValueError(f"Unknown target '{target_name}'. Choose from: {', '.join(TARGETS)}")

    if not isinstance(batch_data, dict):
        raise ValueError("Batch JSON must be an object mapping slug -> card object.")

    target_path = TARGETS[target_name]
    if target_path.exists():
        with target_path.open("r", encoding="utf-8") as f:
            existing = json.load(f)
        if not isinstance(existing, dict):
            raise ValueError(f"Target file {target_path} does not contain a JSON object.")
    else:
        existing = {}

    added = 0
    updated = 0
    for key, val in batch_data.items():
        if not isinstance(val, dict):
            raise ValueError(f"Entry '{key}' must be a JSON object.")
        if val.get("id") and val["id"] != key:
            raise ValueError(f"Key mismatch: key='{key}' != card['id']='{val['id']}'")
        if key not in existing:
            existing[key] = val
            added += 1
        elif overwrite_existing:
            existing[key] = val
            updated += 1

    # Sort keys deterministically for clean git diffs
    sorted_existing = dict(sorted(existing.items(), key=lambda kv: kv[0]))
    atomic_write_json(target_path, sorted_existing)
    return added, updated, len(sorted_existing)


def main() -> int:
    parser = argparse.ArgumentParser(description="Atomically merge a curated JSON batch into Layer B data.")
    parser.add_argument(
        "--target",
        required=True,
        choices=list(TARGETS.keys()),
        help="Target Layer B file to update.",
    )
    parser.add_argument(
        "--batch",
        required=True,
        help="Path to JSON file containing {slug: card} batch (or '-' for stdin).",
    )
    parser.add_argument(
        "--no-overwrite",
        action="store_true",
        help="Do not overwrite entries that already exist in target.",
    )
    args = parser.parse_args()

    try:
        if args.batch == "-":
            batch_data = json.load(sys.stdin)
        else:
            batch_path = Path(args.batch)
            with batch_path.open("r", encoding="utf-8") as f:
                batch_data = json.load(f)

        added, updated, total = merge_batch(
            args.target,
            batch_data,
            overwrite_existing=not args.no_overwrite,
        )
        print(
            f"[merge_batch] {args.target}: added={added}, updated={updated}, total={total} -> {TARGETS[args.target]}"
        )
        return 0
    except Exception as exc:
        print(f"[merge_batch] ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
