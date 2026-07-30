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
    object_storage_bucket: str = "cdf-media"

    # --- YouTube -----------------------------------------------------------
    youtube_api_key: str = ""
    youtube_daily_unit_cap: int = 10_000

    # --- Search chain --------------------------------------------------------
    serper_api_key: str = ""
    brave_api_key: str = ""
    searxng_url: str = "http://localhost:8888"
    serp_budget_per_job: int = 18

    # --- Discovery volume — Docs/Plans/09 -------------------------------------
    # Target hits per individual query. SearXNG has no per-request size knob;
    # we page with `pageno` until we hit this or run out of pages.
    serp_results_per_query: int = 100
    serp_max_pages: int = 10
    serp_page_delay_seconds: float = 0.4  # politeness between pages
    serp_stop_after_empty_pages: int = 2  # consecutive all-duplicate pages -> stop
    # Platforms the orchestrator actually searches. TikTok-only today; the code
    # is platform-generic so this is the only place to change.
    discovery_platforms: list[str] = ["tiktok"]

    # --- Pipeline throughput — Docs/Plans/09 ----------------------------------
    candidate_hydrate_concurrency: int = 10  # yt-dlp/scraper/oEmbed fan-out
    candidate_download_concurrency: int = 3  # yt-dlp download subprocesses
    candidate_score_concurrency: int = 8  # thumbnail fetch fan-out
    candidate_batch_size: int = 25  # rows written + committed per batch
    candidate_max_retries: int = 2

    # --- Meta oEmbed --------------------------------------------------------
    meta_app_id: str = ""
    meta_client_token: str = ""

    # --- Compliance toggles --------------------------------------------------
    # CHANGED default False->True: kill-switch, defaults on (owner decision,
    # a deliberate §9 escalation from "metadata-only" to "real downloads" —
    # see Docs/Plans/04-ytdlp-download.md).
    enable_ytdlp: bool = True
    enable_html_fetch: bool = True
    enable_instagrapi: bool = False  # hard-wired false; a test asserts this
    # Downloading shortlisted TikTok candidate videos (not just metadata) — a
    # ToS-breach tier per §9, separate switch from ENABLE_YTDLP so metadata-only
    # hydration can stay on even if bulk candidate downloading is turned off.
    # See Docs/Plans/06-tiktok-download-and-ranking.md.
    enable_candidate_download: bool = True
    candidate_download_max: int = 500  # hard cap regardless of --limit

    # --- Persistence / analysis pipeline — Docs/Plans/07-db-persistence-and-scoring.md ---
    # Progressive (pre-muxed) format — no ffmpeg merge needed on the lean
    # api/worker image (see Docs/Plans/06-tiktok-download-and-ranking.md).
    candidate_download_format: str = "best[ext=mp4]/best"
    # Durable MinIO prefix root for the persisted analysis corpus (NOT under
    # tmp/ — those objects are tracked in media_assets and are not swept by
    # the tmp/ retention cleanup). Full key: "{prefix}/{job_id.hex}/...".
    candidate_storage_prefix: str = "candidates"

    # --- Scraping (crawlee) — Docs/Plans/01-scraping-crawlee.md ---------------
    # The HIGH-risk tier per §9: real browser + fingerprinting + proxies. Off
    # by default, same posture as ENABLE_YTDLP. HTTP-impersonation (MEDIUM
    # tier) is always available and is the default engine.
    enable_browser_scraping: bool = False
    scraping_default_engine: str = "http"  # http | browser
    scraping_browser_headless: bool = True
    # Chromium's own sandbox. Default False because Ubuntu 23.10+ and most
    # container runtimes block the unprivileged user namespaces it needs, so
    # leaving it on makes every browser launch fail outright ("No usable
    # sandbox!") rather than degrade. Set true only where the host is known
    # to support it (see Docs/Plans/09 verification notes).
    scraping_browser_sandbox: bool = False
    scraping_proxy_urls: list[str] = []  # empty = no proxy
    scraping_desired_concurrency: int = 4
    scraping_max_concurrency: int = 10
    scraping_max_tasks_per_minute: float = 60.0  # politeness throttle
    scraping_max_retries: int = 3
    scraping_timeout_seconds: int = 30

    # --- Gemini (LLM query generation) — Docs/Plans/08 -----------------------
    # Free-tier Google AI Studio key. Query generation ONLY — never in the
    # scoring path (owner decision: matching stays deterministic).
    gemini_api_key: str = ""
    # CHANGED from gemini-2.5-flash-lite: that model was retired ("no longer
    # available to new users") and every call 404'd, silently degrading the
    # pipeline to rule-based queries. `generate_json` now logs a distinct
    # `llm.request.misconfigured` ERROR for 401/403/404 so a stale pin can't
    # hide like that again.
    #
    # Measured on the real query-generation prompt: 3.1-flash-lite ~1.6s,
    # 3.5-flash-lite ~17-33s (it's a *thinking* model — same 5 queries out,
    # 10-20x the latency and it blew the old 20s timeout). Query quality is
    # indistinguishable for this task, so the cheap fast one wins.
    gemini_model: str = "gemini-3.1-flash-lite"
    # 20s was too tight — one slow call silently cost the whole run its LLM
    # queries. This is a once-per-platform, 24h-cached call inside a
    # 30-90 minute pipeline; a generous timeout costs nothing.
    gemini_timeout_seconds: float = 45.0
    # Kill-switch. Off, OR a missing key, OR any API failure => the rule-based
    # query builder is used instead. Gemini is never load-bearing.
    enable_llm_queries: bool = True
    llm_queries_per_platform: int = 5
    # Cache generated queries per source video so re-running the same video
    # costs zero Gemini quota.
    llm_query_cache_ttl_seconds: int = 86_400

    # --- Scoring -----------------------------------------------------------
    score_version: str = "v3.0"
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

    # --- yt-dlp — Docs/Plans/04-ytdlp-download.md -----------------------------
    ytdlp_impersonate_target: str = "chrome"  # curl_cffi target; --impersonate
    ytdlp_cookiefile: str = ""  # Netscape cookie file path (needed for IG/FB, not TikTok)
    ytdlp_format: str = "bv*+ba/b"  # picks the single progressive MP4 for TikTok
    ytdlp_auto_update: bool = True  # update-on-failure + scheduled self-heal
    ytdlp_timeout_seconds: int = 300
    ffmpeg_location: str = ""  # empty = find on PATH; only needed for IG/FB HLS/DASH

    # --- Logging / observability — Docs/Plans/05-observability-logging.md ----
    log_level: str = "INFO"  # DEBUG|INFO|WARNING|ERROR
    log_format: str = "console"  # console (pretty, for terminal) | json
    log_to_file: bool = True
    log_dir: str = "logs"
    log_file_max_bytes: int = 10 * 1024 * 1024  # 10 MB per file
    log_file_backups: int = 5  # keep 5 rotations
    log_third_party_level: str = "WARNING"  # crawlee/httpx/boto3/yt_dlp floor unless DEBUG


settings = Settings()
