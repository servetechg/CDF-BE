"""Every env var and every feature flag, in one place. See §14 of the design doc.

Nothing outside this module should call `os.getenv` directly — if a setting is
missing here, it isn't configurable yet, and that's a bug in this file, not a
reason to reach for `os.environ` somewhere else.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Infra -----------------------------------------------------------
    database_url: str = "postgresql+psycopg://cdf:local_dev_password@localhost:5432/cdf"
    redis_url: str = "redis://localhost:6379/0"
    object_storage_endpoint: str = "http://localhost:9000"
    object_storage_access_key: str = "minioadmin"
    object_storage_secret_key: str = "minioadmin"
    object_storage_bucket: str = "cdf"

    # --- YouTube -----------------------------------------------------------
    youtube_api_key: str = ""
    youtube_daily_unit_cap: int = 10_000

    # --- Search chain --------------------------------------------------------
    serper_api_key: str = ""
    brave_api_key: str = ""
    searxng_url: str = "http://localhost:8888"
    serp_budget_per_job: int = 18

    # --- Meta oEmbed --------------------------------------------------------
    meta_app_id: str = ""
    meta_client_token: str = ""

    # --- Compliance toggles --------------------------------------------------
    enable_ytdlp: bool = False
    enable_html_fetch: bool = True
    enable_instagrapi: bool = False  # hard-wired false; a test asserts this

    # --- Scraping (crawlee) — Docs/Plans/01-scraping-crawlee.md ---------------
    # The HIGH-risk tier per §9: real browser + fingerprinting + proxies. Off
    # by default, same posture as ENABLE_YTDLP. HTTP-impersonation (MEDIUM
    # tier) is always available and is the default engine.
    enable_browser_scraping: bool = False
    scraping_default_engine: str = "http"  # http | browser
    scraping_browser_headless: bool = True
    scraping_proxy_urls: list[str] = []  # empty = no proxy
    scraping_desired_concurrency: int = 4
    scraping_max_concurrency: int = 10
    scraping_max_tasks_per_minute: float = 60.0  # politeness throttle
    scraping_max_retries: int = 3
    scraping_timeout_seconds: int = 30

    # --- Scoring -----------------------------------------------------------
    score_version: str = "v2.0"
    signal_cache_ttl_seconds: int = 86_400

    # --- Media pipeline --------------------------------------------------------
    media_max_upload_bytes: int = 500 * 1024 * 1024
    media_retention_days: int = 7
    media_worker_concurrency: int = 1

    # --- ML models -----------------------------------------------------------
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    whisper_model: str = "large-v3"
    whisper_compute_type: str = "int8"

    # --- Server --------------------------------------------------------------
    host: str = "0.0.0.0"
    port: int = 8000
    reload: bool = False


settings = Settings()
