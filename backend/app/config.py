"""Centralised configuration loaded from environment / .env."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    env: Literal["development", "staging", "production"] = "development"
    secret_key: str = "change-me"
    api_base_url: str = "http://localhost:8000"
    web_base_url: str = "http://localhost:3000"

    # LLM (OpenAI-compatible)
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_embedding_model: str = "text-embedding-3-small"
    llm_embedding_dim: int = 1536

    # Databases
    database_url: str = "postgresql+asyncpg://outrun:outrun@postgres:5432/outrun"
    database_url_sync: str = "postgresql+psycopg://outrun:outrun@postgres:5432/outrun"

    # Redis / Celery
    redis_url: str = "redis://redis:6379/0"
    celery_broker_url: str = "redis://redis:6379/0"
    celery_result_backend: str = "redis://redis:6379/1"

    # Gmail
    gmail_client_id: str = ""
    gmail_client_secret: str = ""
    gmail_redirect_uri: str = "http://localhost:8000/api/oauth/gmail/callback"
    gmail_topic: str = ""
    gmail_poll_interval_s: int = 60

    # X / Twitter
    x_client_id: str = ""
    x_client_secret: str = ""
    x_redirect_uri: str = "http://localhost:8000/api/oauth/x/callback"
    x_scopes: str = "tweet.read tweet.write users.read dm.read dm.write offline.access"

    # YouTube
    youtube_client_id: str = ""
    youtube_client_secret: str = ""
    youtube_redirect_uri: str = "http://localhost:8000/api/oauth/youtube/callback"

    # Instagram
    instagram_client_id: str = ""
    instagram_client_secret: str = ""
    instagram_redirect_uri: str = "http://localhost:8000/api/oauth/instagram/callback"
    instagram_business_account_id: str = ""

    # Media pipeline
    ffmpeg_path: str = "ffmpeg"
    chromium_path: str = "/usr/bin/chromium"
    remotion_entry: str = "src/Root.tsx"
    tts_provider: str = "openai"
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    openai_tts_voice: str = "alloy"
    whisper_model: str = "small"

    # Notifications
    founder_webhook_url: str = ""
    notify_email: str = ""

    # Rate limits / cadence
    email_per_hour: int = 12
    email_per_domain_per_day: int = 3
    x_posts_per_day: int = 20
    domain_warmup_days: int = 14
    retention_pull_hours: str = "24,72,168"
    follow_up_days: str = "3,7,14"

    @property
    def follow_up_days_list(self) -> list[int]:
        return [int(x) for x in self.follow_up_days.split(",") if x]

    @property
    def retention_pull_hours_list(self) -> list[int]:
        return [int(x) for x in self.retention_pull_hours.split(",") if x]


@lru_cache
def get_settings() -> Settings:
    return Settings()
