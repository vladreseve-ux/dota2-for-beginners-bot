from __future__ import annotations

import sys
from pathlib import Path
from typing import Set

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def get_app_dir() -> Path:
    """Resolve application root both for normal Python runs and PyInstaller frozen .exe."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_DIR: Path = get_app_dir()


class Settings(BaseSettings):
    """Application settings loaded from environment / .env next to APP_DIR."""

    model_config = SettingsConfigDict(
        env_file=str(APP_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Telegram
    TELEGRAM_BOT_TOKEN: str = Field(default="")
    AUTO_SET_TELEGRAM_MENU: bool = Field(default=True)

    # Text LLM
    LLM_API_KEY: str = Field(default="")
    LLM_BASE_URL: str = Field(default="https://api.openai.com/v1")
    LLM_MODEL: str = Field(default="gpt-4o-mini")
    LLM_TIMEOUT_SECONDS: int = Field(default=20, ge=5, le=120)

    # Vision LLM
    ENABLE_VISION: bool = Field(default=True)
    VISION_API_KEY: str = Field(default="")
    VISION_BASE_URL: str = Field(default="")
    VISION_MODEL: str = Field(default="")
    VISION_TIMEOUT_SECONDS: int = Field(default=30, ge=5, le=120)
    VISION_MAX_IMAGE_MB: int = Field(default=10, ge=1, le=25)

    # Storage & OpenDota
    DB_PATH: str = Field(default="data/bot.db")
    ENABLE_OPENDOTA_SYNC: bool = Field(default=True)
    ENABLE_OPENDOTA_POPULARITY: bool = Field(default=False)
    ENABLE_OPENDOTA_MATCHUPS: bool = Field(default=False)
    OPENDOTA_SYNC_INTERVAL_HOURS: int = Field(default=24, ge=1, le=168)

    # Rate limiting & access
    RATE_LIMIT_SECONDS: float = Field(default=2.0, ge=0.0)
    PHOTO_RATE_LIMIT_SECONDS: float = Field(default=5.0, ge=0.0)
    ALLOWED_USER_IDS: str = Field(default="")
    MAX_CONTEXT_ENEMIES: int = Field(default=5, ge=1, le=10)

    @property
    def project_root(self) -> Path:
        return APP_DIR

    @property
    def data_dir(self) -> Path:
        return APP_DIR / "data"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def env_path(self) -> Path:
        return APP_DIR / ".env"

    @property
    def resolved_db_path(self) -> Path:
        p = Path(self.DB_PATH)
        if not p.is_absolute():
            p = APP_DIR / p
        return p

    @property
    def effective_vision_api_key(self) -> str:
        return (self.VISION_API_KEY or self.LLM_API_KEY).strip()

    @property
    def effective_vision_base_url(self) -> str:
        return (self.VISION_BASE_URL or self.LLM_BASE_URL).strip()

    @property
    def effective_vision_model(self) -> str:
        return (self.VISION_MODEL or self.LLM_MODEL).strip()

    @property
    def has_llm(self) -> bool:
        return bool(self.LLM_API_KEY.strip() and self.LLM_MODEL.strip())

    @property
    def has_vision(self) -> bool:
        return bool(
            self.ENABLE_VISION
            and self.effective_vision_api_key
            and self.effective_vision_model
        )

    @property
    def allowed_user_id_set(self) -> Set[int]:
        raw = self.ALLOWED_USER_IDS.strip()
        if not raw:
            return set()
        result: Set[int] = set()
        for chunk in raw.split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            try:
                result.add(int(chunk))
            except ValueError:
                continue
        return result

    def is_user_allowed(self, user_id: int) -> bool:
        allowed = self.allowed_user_id_set
        return not allowed or user_id in allowed

    def safe_summary(self) -> str:
        return (
            f"llm_enabled={self.has_llm} llm_model={self.LLM_MODEL or 'none'} "
            f"vision_enabled={self.has_vision} vision_model={self.effective_vision_model or 'none'} "
            f"auto_menu={self.AUTO_SET_TELEGRAM_MENU} "
            f"opendota_sync={self.ENABLE_OPENDOTA_SYNC} "
            f"popularity={self.ENABLE_OPENDOTA_POPULARITY} "
            f"matchups={self.ENABLE_OPENDOTA_MATCHUPS} "
            f"allowed_users={len(self.allowed_user_id_set) or 'all'}"
        )


def load_settings() -> Settings:
    return Settings()
