from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import aiosqlite


VALID_ROLES = {"carry", "mid", "offlane", "soft_support", "hard_support"}
VALID_MODES = {"pick", "items", "skills", "buttons", "general"}


@dataclass
class MatchContext:
    user_id: int
    my_hero: Optional[str] = None
    role: Optional[str] = None
    enemies: List[str] = field(default_factory=list)
    allies: List[str] = field(default_factory=list)
    enemy_items: Dict[str, List[str]] = field(default_factory=dict)
    my_items: List[str] = field(default_factory=list)
    game_minute: Optional[int] = None
    last_mode: str = "general"
    updated_at: str = ""

    def is_empty(self) -> bool:
        return (
            not self.my_hero
            and not self.role
            and not self.enemies
            and not self.allies
            and not self.enemy_items
            and not self.my_items
            and self.game_minute is None
        )


def _dedupe_list(items: Iterable[str], limit: Optional[int] = None) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in items:
        if not item or item in seen:
            continue
        seen.add(item)
        out.append(item)
        if limit is not None and len(out) >= limit:
            break
    return out


class MatchStorage:
    """Async SQLite storage for per-user current match context."""

    def __init__(self, db_path: Path, max_enemies: int = 5) -> None:
        self.db_path = Path(db_path)
        self.max_enemies = max(1, max_enemies)
        self._conn: Optional[aiosqlite.Connection] = None

    async def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(str(self.db_path))
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_matches (
                user_id INTEGER PRIMARY KEY,
                my_hero TEXT,
                role TEXT,
                enemies TEXT NOT NULL DEFAULT '[]',
                allies TEXT NOT NULL DEFAULT '[]',
                enemy_items TEXT NOT NULL DEFAULT '{}',
                my_items TEXT NOT NULL DEFAULT '[]',
                game_minute INTEGER,
                last_mode TEXT NOT NULL DEFAULT 'general',
                updated_at TEXT NOT NULL
            )
            """
        )
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    def _require_conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("MatchStorage is not initialized. Call await storage.init() first.")
        return self._conn

    async def get_match(self, user_id: int) -> MatchContext:
        conn = self._require_conn()
        async with conn.execute(
            "SELECT * FROM user_matches WHERE user_id = ?", (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return MatchContext(user_id=user_id)

        return MatchContext(
            user_id=row["user_id"],
            my_hero=row["my_hero"],
            role=row["role"],
            enemies=self._load_json_list(row["enemies"]),
            allies=self._load_json_list(row["allies"]),
            enemy_items=self._load_json_dict(row["enemy_items"]),
            my_items=self._load_json_list(row["my_items"]),
            game_minute=row["game_minute"],
            last_mode=row["last_mode"] if row["last_mode"] in VALID_MODES else "general",
            updated_at=row["updated_at"] or "",
        )

    async def save_match(self, ctx: MatchContext) -> MatchContext:
        conn = self._require_conn()
        ctx.enemies = _dedupe_list(ctx.enemies, self.max_enemies)
        ctx.allies = _dedupe_list(ctx.allies, 4)
        ctx.my_items = _dedupe_list(ctx.my_items, 12)
        cleaned_enemy_items: Dict[str, List[str]] = {}
        for hero_id, item_list in ctx.enemy_items.items():
            if not hero_id:
                continue
            deduped = _dedupe_list(item_list, 12)
            if deduped:
                cleaned_enemy_items[hero_id] = deduped
        ctx.enemy_items = cleaned_enemy_items
        if ctx.role not in VALID_ROLES:
            ctx.role = None
        if ctx.last_mode not in VALID_MODES:
            ctx.last_mode = "general"
        ctx.updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

        await conn.execute(
            """
            INSERT INTO user_matches (
                user_id, my_hero, role, enemies, allies, enemy_items,
                my_items, game_minute, last_mode, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                my_hero = excluded.my_hero,
                role = excluded.role,
                enemies = excluded.enemies,
                allies = excluded.allies,
                enemy_items = excluded.enemy_items,
                my_items = excluded.my_items,
                game_minute = excluded.game_minute,
                last_mode = excluded.last_mode,
                updated_at = excluded.updated_at
            """,
            (
                ctx.user_id,
                ctx.my_hero,
                ctx.role,
                json.dumps(ctx.enemies, ensure_ascii=False),
                json.dumps(ctx.allies, ensure_ascii=False),
                json.dumps(ctx.enemy_items, ensure_ascii=False),
                json.dumps(ctx.my_items, ensure_ascii=False),
                ctx.game_minute,
                ctx.last_mode,
                ctx.updated_at,
            ),
        )
        await conn.commit()
        return ctx

    async def merge_update(
        self,
        user_id: int,
        *,
        my_hero: Optional[str] = None,
        role: Optional[str] = None,
        enemies: Optional[Iterable[str]] = None,
        allies: Optional[Iterable[str]] = None,
        enemy_items: Optional[Dict[str, List[str]]] = None,
        my_items: Optional[Iterable[str]] = None,
        game_minute: Optional[int] = None,
        last_mode: Optional[str] = None,
        replace_enemies: bool = False,
        replace_my_items: bool = False,
    ) -> MatchContext:
        ctx = await self.get_match(user_id)

        if my_hero:
            ctx.my_hero = my_hero
            # Ensure my_hero is not listed as an enemy or ally
            ctx.enemies = [e for e in ctx.enemies if e != my_hero]
            ctx.allies = [a for a in ctx.allies if a != my_hero]

        if role and role in VALID_ROLES:
            ctx.role = role

        if enemies is not None:
            new_enemies = [e for e in enemies if e and e != ctx.my_hero]
            if replace_enemies and new_enemies:
                ctx.enemies = _dedupe_list(new_enemies, self.max_enemies)
            elif new_enemies:
                merged = list(ctx.enemies) + new_enemies
                # Keep the most recent enemies if exceeding max_enemies
                deduped = _dedupe_list(merged)
                if len(deduped) > self.max_enemies:
                    deduped = deduped[-self.max_enemies :]
                ctx.enemies = deduped

        if allies is not None:
            new_allies = [a for a in allies if a and a != ctx.my_hero and a not in ctx.enemies]
            if new_allies:
                ctx.allies = _dedupe_list(list(ctx.allies) + new_allies, 4)

        if enemy_items:
            for hero_id, items in enemy_items.items():
                if not hero_id or not items:
                    continue
                existing = ctx.enemy_items.get(hero_id, [])
                ctx.enemy_items[hero_id] = _dedupe_list(existing + list(items), 12)
                if hero_id != ctx.my_hero and hero_id not in ctx.enemies and len(ctx.enemies) < self.max_enemies:
                    ctx.enemies.append(hero_id)

        if my_items is not None:
            new_my_items = [i for i in my_items if i]
            if replace_my_items and new_my_items:
                ctx.my_items = _dedupe_list(new_my_items, 12)
            elif new_my_items:
                ctx.my_items = _dedupe_list(list(ctx.my_items) + new_my_items, 12)

        if game_minute is not None and 0 <= game_minute <= 180:
            ctx.game_minute = game_minute

        if last_mode and last_mode in VALID_MODES:
            ctx.last_mode = last_mode

        return await self.save_match(ctx)

    async def reset_match(self, user_id: int) -> None:
        conn = self._require_conn()
        await conn.execute("DELETE FROM user_matches WHERE user_id = ?", (user_id,))
        await conn.commit()

    @staticmethod
    def _load_json_list(raw: Optional[str]) -> List[str]:
        if not raw:
            return []
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                return [str(x) for x in data if x]
        except json.JSONDecodeError:
            pass
        return []

    @staticmethod
    def _load_json_dict(raw: Optional[str]) -> Dict[str, List[str]]:
        if not raw:
            return {}
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                out: Dict[str, List[str]] = {}
                for k, v in data.items():
                    if isinstance(v, list):
                        out[str(k)] = [str(x) for x in v if x]
                return out
        except json.JSONDecodeError:
            pass
        return {}
