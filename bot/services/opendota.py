from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

OPENDOTA_BASE_URL = "https://api.opendota.com/api"


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def _is_fresh(path: Path, max_age_hours: float) -> bool:
    if not path.exists():
        return False
    age_seconds = time.time() - path.stat().st_mtime
    return age_seconds < max_age_hours * 3600


class OpenDotaSyncService:
    """Async background sync for OpenDota Layer A cache files without touching curated Layer B."""

    def __init__(
        self,
        cache_dir: Path,
        sync_interval_hours: int = 24,
        enable_sync: bool = True,
        enable_popularity: bool = False,
        enable_matchups: bool = False,
        on_sync_complete=None,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.sync_interval_hours = max(1, sync_interval_hours)
        self.enable_sync = enable_sync
        self.enable_popularity = enable_popularity
        self.enable_matchups = enable_matchups
        self.on_sync_complete = on_sync_complete

        self._client: Optional[httpx.AsyncClient] = None
        self._task: Optional[asyncio.Task[None]] = None
        self._request_lock = asyncio.Lock()
        self._last_request_ts: float = 0.0
        self._min_request_gap: float = 1.15  # Stay well within public OpenDota rate limits

    async def start(self) -> None:
        self._client = httpx.AsyncClient(
            base_url=OPENDOTA_BASE_URL,
            timeout=httpx.Timeout(20.0, connect=10.0),
            headers={"User-Agent": "dota2-beginner-tactical-bot/1.0"},
        )
        if self.enable_sync:
            self._task = asyncio.create_task(self._sync_loop(), name="opendota_sync_loop")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _get_json(self, endpoint: str) -> Optional[Any]:
        if self._client is None:
            return None
        async with self._request_lock:
            now = time.monotonic()
            wait = self._min_request_gap - (now - self._last_request_ts)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request_ts = time.monotonic()

            try:
                resp = await self._client.get(endpoint)
                if resp.status_code == 429:
                    logger.warning("OpenDota rate limit (429) on %s; using cached data.", endpoint)
                    return None
                if resp.status_code >= 500:
                    logger.warning("OpenDota server error (%s) on %s; using cached data.", resp.status_code, endpoint)
                    return None
                resp.raise_for_status()
                return resp.json()
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                logger.warning("OpenDota network/timeout error on %s: %s", endpoint, exc)
                return None
            except Exception as exc:
                logger.warning("OpenDota unexpected error on %s: %s", endpoint, exc)
                return None

    async def sync_core_snapshots(self, force: bool = False) -> bool:
        """Refresh opendota_heroes.json, opendota_items.json, opendota_item_ids.json."""
        updated = False
        heroes_path = self.cache_dir / "opendota_heroes.json"
        items_path = self.cache_dir / "opendota_items.json"
        item_ids_path = self.cache_dir / "opendota_item_ids.json"

        if force or not _is_fresh(heroes_path, self.sync_interval_hours):
            heroes = await self._get_json("/heroStats")
            if isinstance(heroes, list) and heroes:
                _atomic_write_json(heroes_path, heroes)
                logger.info("Synced OpenDota heroes snapshot: %d heroes.", len(heroes))
                updated = True

        if force or not _is_fresh(items_path, self.sync_interval_hours):
            items = await self._get_json("/constants/items")
            if isinstance(items, dict) and items:
                _atomic_write_json(items_path, items)
                logger.info("Synced OpenDota items snapshot: %d raw entries.", len(items))
                updated = True

        if force or not _is_fresh(item_ids_path, self.sync_interval_hours):
            item_ids = await self._get_json("/constants/item_ids")
            if isinstance(item_ids, dict) and item_ids:
                _atomic_write_json(item_ids_path, item_ids)
                updated = True

        if updated and self.on_sync_complete is not None:
            try:
                self.on_sync_complete()
            except Exception as exc:
                logger.warning("on_sync_complete callback failed: %s", exc)
        return updated

    async def ensure_hero_popularity(self, opendota_hero_id: int) -> Optional[Dict[str, Any]]:
        if not self.enable_popularity:
            return None
        path = self.cache_dir / "popularity" / f"{opendota_hero_id}.json"
        if _is_fresh(path, 24.0):
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass
        data = await self._get_json(f"/heroes/{opendota_hero_id}/itemPopularity")
        if isinstance(data, dict) and data:
            _atomic_write_json(path, data)
            return data
        return None

    async def ensure_hero_matchups(self, opendota_hero_id: int, min_games: int = 50) -> Optional[List[Dict[str, Any]]]:
        if not self.enable_matchups:
            return None
        path = self.cache_dir / "matchups" / f"{opendota_hero_id}.json"
        if _is_fresh(path, 24.0):
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass
        data = await self._get_json(f"/heroes/{opendota_hero_id}/matchups")
        if isinstance(data, list) and data:
            filtered = [row for row in data if int(row.get("games_played", 0)) >= min_games]
            _atomic_write_json(path, filtered)
            return filtered
        return None

    async def _sync_loop(self) -> None:
        # Small startup delay so Telegram polling starts immediately without waiting
        await asyncio.sleep(2.0)
        while True:
            try:
                await self.sync_core_snapshots(force=False)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Background OpenDota sync failed: %s", exc)
            await asyncio.sleep(self.sync_interval_hours * 3600)
