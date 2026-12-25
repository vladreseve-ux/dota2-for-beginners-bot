from __future__ import annotations

import time
from typing import Dict, Tuple


class RateLimiter:
    """In-memory per-user cooldown limiter with separate text and photo buckets."""

    def __init__(self, text_cooldown: float = 2.0, photo_cooldown: float = 5.0) -> None:
        self.text_cooldown = max(0.0, float(text_cooldown))
        self.photo_cooldown = max(0.0, float(photo_cooldown))
        self._last_text: Dict[int, float] = {}
        self._last_photo: Dict[int, float] = {}

    def check_text(self, user_id: int) -> Tuple[bool, float]:
        return self._check(self._last_text, user_id, self.text_cooldown)

    def check_photo(self, user_id: int) -> Tuple[bool, float]:
        return self._check(self._last_photo, user_id, self.photo_cooldown)

    @staticmethod
    def _check(bucket: Dict[int, float], user_id: int, cooldown: float) -> Tuple[bool, float]:
        if cooldown <= 0:
            return True, 0.0
        now = time.monotonic()
        last = bucket.get(user_id)
        if last is not None:
            elapsed = now - last
            if elapsed < cooldown:
                return False, round(cooldown - elapsed, 1)
        bucket[user_id] = now
        # Periodic lightweight cleanup to keep memory bounded
        if len(bucket) > 5000:
            cutoff = now - max(cooldown * 10, 60.0)
            stale = [uid for uid, ts in bucket.items() if ts < cutoff]
            for uid in stale:
                bucket.pop(uid, None)
        return True, 0.0
