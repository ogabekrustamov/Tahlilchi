"""Settings loaded from environment variables / .env (see .env.example)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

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
    # How the fiscal check reads soliq.uz (F6). The portal is a JavaScript app, so:
    # "browser": open the page in headless Chromium after the card is sent and update the card;
    # "html": plain HTTP fetch (only useful if the portal serves HTML again); "off": no check.
    # In every mode the card also has "total matches / doesn't match" buttons as a fallback.
    fiscal_check: Literal["browser", "html", "off"] = "browser"

    # Public dashboard base URL (web/ on Vercel); /dashboard sends {dashboard_url}/me?t=<token>.
    dashboard_url: str = ""

    log_level: str = "INFO"

    @property
    def use_supabase(self) -> bool:
        return bool(self.supabase_url and self.supabase_service_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
