from __future__ import annotations

import asyncio
import logging
from typing import Optional

from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI, RateLimitError

logger = logging.getLogger(__name__)


class LLMClient:
    """Async OpenAI-compatible text client with retry and graceful fallback support."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        timeout_seconds: int = 20,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or "https://api.openai.com/v1").strip()
        self.model = (model or "").strip()
        self.timeout_seconds = max(5, int(timeout_seconds))
        self._client: Optional[AsyncOpenAI] = None

        if self.is_configured:
            self._client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=float(self.timeout_seconds),
                max_retries=0,  # Controlled explicit single retry below
            )

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.model)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None

    async def generate_advice(
        self,
        system_prompt: str,
        user_context: str,
        temperature: float = 0.3,
        max_tokens: int = 500,
    ) -> Optional[str]:
        """Call OpenAI-compatible chat completion. Returns None on failure so caller can fall back."""
        if not self._client:
            return None

        last_err: Optional[Exception] = None
        for attempt in range(2):
            try:
                resp = await self._client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_context},
                    ],
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                content = (resp.choices[0].message.content or "").strip() if resp.choices else ""
                if content:
                    return content
                logger.warning("LLM returned empty content (attempt %d).", attempt + 1)
            except (APITimeoutError, RateLimitError, APIConnectionError) as exc:
                last_err = exc
                logger.warning("Transient LLM error (attempt %d): %s", attempt + 1, type(exc).__name__)
                if attempt == 0:
                    await asyncio.sleep(1.0)
            except APIStatusError as exc:
                last_err = exc
                logger.warning(
                    "LLM HTTP status %s (attempt %d).", exc.status_code, attempt + 1
                )
                if attempt == 0 and exc.status_code in (429, 500, 502, 503, 504):
                    await asyncio.sleep(1.0)
                else:
                    break
            except Exception as exc:
                last_err = exc
                logger.error("Unexpected LLM error: %s", type(exc).__name__)
                break

        if last_err is not None:
            logger.info("Falling back to deterministic counter_engine after LLM error.")
        return None
