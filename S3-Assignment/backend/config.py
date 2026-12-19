"""CWD-independent configuration loaded from backend/.env (fallback to root .env).

Supports canonical TMDB_* names as well as legacy TMBD_* typos via AliasChoices,
and treats .env.example placeholder strings as unset.
"""
from functools import lru_cache
from pathlib import Path
from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
LOGS_DIR = PROJECT_ROOT / "logs"

_ENV_FILE = BACKEND_DIR / ".env"
if not _ENV_FILE.exists():
    _ENV_FILE = PROJECT_ROOT / ".env"


def _clean_secret(value: str | None) -> str | None:
    if value is None:
        return None
    v = value.strip()
    if not v:
        return None
    lower = v.lower()
    if lower.startswith("your_") or lower.startswith("tvly-your_") or lower.endswith("_here"):
        return None
    return v


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # Google Gemini
    gemini_api_key: str | None = Field(default=None, alias="GEMINI_API_KEY")
    gemini_main_model: str = Field(
        default="gemini-2.5-flash",
        validation_alias=AliasChoices("GEMINI_MAIN_MODEL", "GEMINI_MODEL"),
    )
    gemini_fast_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_FAST_MODEL")

    # Telegram
    telegram_bot_name: str = Field(
        default="OTT Watchlist Agent",
        validation_alias=AliasChoices("TELEGRAM_BOT_NAME", "TELEGRAM_BIT_NAME"),
    )
    telegram_bot_username: str | None = Field(default=None, alias="TELEGRAM_BOT_USERNAME")
    telegram_bot_token: str | None = Field(default=None, alias="TELEGRAM_BOT_TOKEN")

    # TMDB (supports both TMDB_* and TMBD_* spellings)
    tmdb_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("TMDB_API_KEY", "TMBD_API_KEY"),
    )
    tmdb_read_access_token: str | None = Field(
        default=None,
        validation_alias=AliasChoices("TMDB_API_READ_ACCESS_TOKEN", "TMBD_API_READ_ACCESS_TOKEN"),
    )

    # Web search (Tavily primary -> DuckDuckGo ddgs fallback)
    tavily_api_key: str | None = Field(default=None, alias="TAVILY_API_KEY")

    # Agent settings
    agent_max_steps: int = Field(default=8, alias="AGENT_MAX_STEPS", ge=1, le=15)
    chat_memory_ttl_hours: float = Field(default=4.0, alias="CHAT_MEMORY_TTL_HOURS", gt=0)
    default_region: str = Field(default="IN", alias="DEFAULT_REGION")

    @field_validator(
        "gemini_api_key",
        "telegram_bot_token",
        "tmdb_api_key",
        "tmdb_read_access_token",
        "tavily_api_key",
        mode="before",
    )
    @classmethod
    def strip_placeholders(cls, v: str | None) -> str | None:
        return _clean_secret(v)

    @field_validator("gemini_main_model", mode="before")
    @classmethod
    def ensure_reliable_main_model(cls, v: str | None) -> str:
        val = (v or "").strip()
        # Note: if user explicitly set GEMINI_MODEL=gemini-2.5-flash-lite from S2, keep it
        # unless empty; .env.example recommends gemini-2.5-flash.
        return val or "gemini-2.5-flash"

    def secret_values(self) -> list[str]:
        """Return non-empty secret strings for mandatory log redaction."""
        candidates = [
            self.gemini_api_key,
            self.telegram_bot_token,
            self.tmdb_api_key,
            self.tmdb_read_access_token,
            self.tavily_api_key,
        ]
        return [s for s in candidates if s and len(s) >= 8]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
