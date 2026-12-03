"""Settings loaded from environment variables / .env (see .env.example)."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    anthropic_api_key: str = ""
    telegram_bot_token: str = ""

    supabase_url: str = ""
    supabase_service_key: str = ""
    supabase_bucket: str = "receipts"

    extract_model: str = "claude-sonnet-5-5"
    normalize_model: str = "claude-haiku-5-5"
    extract_effort: str = "low"
    enable_refusal_fallback: bool = True

    overcharge_threshold: float = 1.30
    overcharge_min_obs: int = 3
    # soliq.uz renders receipts with JavaScript and a signed private API, so the bot does not
    # fetch it; the user opens the link and answers "does the total match?". Kept for a future
    # official API.
    fiscal_fetch: bool = False

    # Public dashboard base URL (web/ on Vercel); /dashboard sends {dashboard_url}/me?t=<token>.
    dashboard_url: str = ""

    log_level: str = "INFO"

    @property
    def use_supabase(self) -> bool:
        return bool(self.supabase_url and self.supabase_service_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
