# Plan 01 — Scraping module on Crawlee

**Status:** 🟢 Done · **Belongs to:** Phase 3 · Scope agreed with owner.

## Completion notes

Implemented as specced below, plus one fix discovered during verification:

- **Cross-call `RequestQueue` collision (real bug, not a test artifact).**
  crawlee's default (unnamed) request queue is cached process-globally by
  `StorageInstanceManager`, keyed by the storage client's *class*, not the
  instance — so two separate `MemoryStorageClient()` objects still collide on
  the same cached "default" queue. Symptom: the *second* `fetch()`/
  `fetch_many()` call in the same process silently processed nothing (the
  queue already thought the URL was handled from the first call). Fix:
  `scraper.py` now opens a uniquely-named `RequestQueue` per call
  (`scrape-{uuid4().hex}`) and passes it to the crawler as `request_manager=`,
  dropping it in a `finally`. This matters a lot for the worker process, which
  will call `fetch()`/`fetch_many()` repeatedly over its lifetime — without
  the fix, only the first scrape per process would ever work.
- `engine.py`'s `build_http_crawler()` / `build_browser_crawler()` both take
  an optional `request_manager` kwarg to support this.
- **Second bug found while verifying the fix above:** the scoped
  `RequestQueue.open()` call must pass `storage_client=MemoryStorageClient()`
  explicitly. Omitting it silently falls back to crawlee's process-global
  default storage client, which is filesystem-backed — every scrape was
  writing real files under `./storage/` on disk, contradicting the
  "ephemeral, in-memory, per-crawl isolation" design this module is supposed
  to have. Caught by checking `git status` after a verification run and
  noticing an untracked `storage/` directory; fixed in `_open_scoped_queue()`.
- Verified end to end with real infrastructure: HTTP engine and browser
  engine (Playwright + Chromium) both scraped `https://example.com` for real
  in the same process; the flag gate was confirmed to hold
  (`ENABLE_BROWSER_SCRAPING=false` → `ScrapeFailed`, no network call);
  `download_to_storage` was run against a live MinIO container — confirmed a
  real file lands under `tmp/` with the correct byte count, confirmed the
  size-cap aborts mid-download with no partial object and no leftover temp
  file. `ruff check`, `mypy app/scraping`, and the full `pytest` suite
  (network tests deselected by default, then run explicitly) all pass.

## Context
The scraping seams (`app/platforms/hydration/*`, `app/discovery/serp/*`) are
`NotImplementedError` stubs. We build the foundation on
[Crawlee for Python](https://crawlee.dev) (`crawlee` 1.8.3, Apache-2.0) — it
ships browser automation, fingerprinting, TLS/JA3-impersonating HTTP clients,
proxy tiering, and session/cookie management: everything needed to eventually
search and download from JS-heavy, login-gated Facebook / Instagram / TikTok.

A full copy is cloned at `Docs/Resources/crawlee-python/` **for reference only** —
gitignored, never imported or copied from.

**Deliverable:** a reusable, engine-agnostic `app/scraping/` module wrapping
crawlee behind a clean interface, supporting a cheap HTTP-impersonation engine
and a real browser engine, plus a smoke test scraping one public page
end-to-end. **No platform-specific (FB/IG/TikTok) logic this pass** — that's a
future step that calls into this module.

## Decisions locked with the owner
1. **Install, don't vendor.** Add crawlee to `pyproject.toml`; keep the clone as read-only reference.
2. **Build both engines; gate the HIGH-risk tier behind a flag.** Browser + proxy + sessions ship, default **OFF** behind `ENABLE_BROWSER_SCRAPING` (mirrors `ENABLE_YTDLP` / `ENABLE_HTML_FETCH`). HTTP-impersonation is the default engine.
3. **First deliverable = foundation module + smoke test.**

## Compliance note (must be honored)
Crawlee's browser stack is exactly the tier §9 labels **HIGH risk — "Not built.
Future option only."** Adopting it is a deliberate policy shift. Contain the risk
by (a) defaulting the browser/proxy tier OFF behind a flag, and (b) keeping all
crawlee usage in one module. The §3 rule — *"Nothing outside `platforms/` and
`discovery/serp/` may open a socket to the outside world"* — must be updated to
add `app/scraping/` as a third sanctioned network-egress location.

## Step 1 — Add the dependency
New optional extra in `pyproject.toml` (keep out of base deps so the lean `api`
image isn't bloated with browser binaries):
```toml
[project.optional-dependencies]
scraping = [
    "crawlee[parsel,curl-impersonate,playwright]>=1.8,<2",
]
```
- `parsel` → `ParselCrawler` + `context.selector` (xpath/css).
- `curl-impersonate` → `CurlImpersonateHttpClient` (Chrome TLS/JA3) — the MEDIUM-tier HTTP engine.
- `playwright` → `PlaywrightCrawler` + fingerprinting — the HIGH-tier browser engine.

```bash
uv sync --extra scraping
uv run playwright install chromium   # browser binary is separate from the pip package
```
**Docker follow-up (not blocking):** the `worker` shares the lean `runtime`
target; to run browser scraping in a container it will later need `--extra
scraping`, `playwright install chromium`, and system libs (`libgl1`,
`libglib2.0-0`, …). Recommend splitting `worker` into its own build target then.

## Step 2 — New module `app/scraping/`
Wrap crawlee in one place (like `infra/http.py` wraps httpx); nothing else imports `crawlee`.
```
app/scraping/
├── __init__.py    # exports Scraper, ScrapeResult, Engine, errors
├── engine.py      # crawler factory: builds HTTP or browser crawler from config
├── scraper.py     # public Scraper.fetch() / fetch_many() one-shot API
├── download.py    # stream a media URL to object storage (size-capped)
├── models.py      # ScrapeResult dataclass + Engine type + Extractor type
└── errors.py      # ScrapeBlocked, ScrapeTimeout, ScrapeFailed (typed)
```

**`engine.py`** — reads `app.config.settings`, builds a configured crawler
(confirmed crawlee API):
```python
from crawlee import ConcurrencySettings
from crawlee.crawlers import ParselCrawler, PlaywrightCrawler
from crawlee.http_clients import CurlImpersonateHttpClient
from crawlee.proxy_configuration import ProxyConfiguration
from crawlee.storage_clients import MemoryStorageClient

def build_http_crawler() -> ParselCrawler:
    return ParselCrawler(
        http_client=CurlImpersonateHttpClient(),   # Chrome TLS/JA3 impersonation
        storage_client=MemoryStorageClient(),       # ephemeral, per-crawl isolation
        concurrency_settings=_concurrency(),
        proxy_configuration=_proxy(),
        request_handler_timeout=timedelta(seconds=settings.scraping_timeout_seconds),
    )

def build_browser_crawler() -> PlaywrightCrawler:
    if not settings.enable_browser_scraping:
        raise ScrapeFailed("browser scraping disabled (ENABLE_BROWSER_SCRAPING=false)")
    return PlaywrightCrawler(
        headless=settings.scraping_browser_headless,
        browser_type="chromium",
        storage_client=MemoryStorageClient(),
        concurrency_settings=_concurrency(),
        proxy_configuration=_proxy(),
        # fingerprinting + retry_on_blocked + SessionPool are ON by default
    )
```
Implementer notes: give each crawl its own `MemoryStorageClient()` (crawlee
caches storages by name globally); do **not** set a global storage client via
`service_locator` — per-crawler is conflict-free and matches per-job isolation.

**`scraper.py`** — crawlee handlers don't return values, so capture via a closure;
one-shot crawl per call (a long-lived shared crawler in the arq worker
`on_startup` is a later optimization):
```python
async def fetch(url: str, extractor: Extractor, *, engine: Engine | None = None) -> ScrapeResult:
    engine = engine or settings.scraping_default_engine
    crawler = build_http_crawler() if engine == "http" else build_browser_crawler()
    holder: dict = {}

    @crawler.router.default_handler
    async def _handler(context) -> None:
        holder.update(await extractor(context))

    try:
        await crawler.run([url])
    except Exception as exc:
        return ScrapeResult(url=url, ok=False, data={}, engine=engine, error=str(exc))
    return ScrapeResult(url=url, ok=bool(holder), data=holder, engine=engine)
```
Add `fetch_many(urls, extractor, engine)` seeding `crawler.run(urls)` → a
`list[ScrapeResult]` — the shape candidate-hydration batches will use later.

**`download.py`** — stream (not buffer) large video, honoring
`MEDIA_MAX_UPLOAD_BYTES`
(`crawlee/http_clients/_base.py:159` → `stream()` / `read_stream()`):
```python
async with client.stream(url) as response:
    async for chunk in response.read_stream():
        total += len(chunk)
        if total > settings.media_max_upload_bytes:
            raise ScrapeFailed("download exceeded size cap")
        ...  # write chunk via boto3 -> object_storage_bucket, tmp/ prefix
```
Reuse the `boto3` client already in base deps; write under `tmp/` so
`media/retention.py` cleanup applies.

**`errors.py`** — `ScrapeBlocked` (maps crawlee's `SessionError`),
`ScrapeTimeout`, `ScrapeFailed` — typed failures, consistent with
`platforms/base.py`.

## Step 3 — Config (`app/config.py` + `.env.example`)
```python
enable_browser_scraping: bool = False        # the HIGH-tier gate
scraping_default_engine: str = "http"        # http | browser
scraping_browser_headless: bool = True
scraping_proxy_urls: list[str] = []          # empty = no proxy
scraping_desired_concurrency: int = 4
scraping_max_concurrency: int = 10
scraping_max_tasks_per_minute: float = 60.0  # politeness throttle
scraping_max_retries: int = 3
scraping_timeout_seconds: int = 30
```
Mirror in `.env.example` (note `ENABLE_BROWSER_SCRAPING=true` requires
`playwright install chromium`).

## Step 4 — Smoke test / proof (network, not in default unit run)
- `scripts/scrape_smoke.py` — `uv run python scripts/scrape_smoke.py https://example.com --engine http`; extractor pulls `<title>` via `context.selector.xpath('//title/text()').get()` (HTTP) or `await context.page.title()` (browser).
- `tests/test_scraping_smoke.py` — `@pytest.mark.network` (register the marker and deselect by default via `addopts = "... -m 'not network'"`). HTTP-engine test asserts `ok=True` + non-empty title; browser test `skipif` when the flag is off / Chromium missing.

## Step 5 — Docs
Update the "three structural rules" note in `README.md` (ref §3/§9) to record
`app/scraping/` as a sanctioned egress module and the flag-gated HIGH-risk tier.

## Out of scope (future plans that consume this module)
Wiring `platforms/hydration/html_fetch.py` to `scraping.fetch()` + a browser
rung · YouTube source extraction/download · cross-platform browser search in
`discovery/` · per-platform FB/IG/TikTok extractors · long-lived shared crawler
in the worker · proxy tiering + `SessionPool` login cookies + Camoufox/CloakBrowser
escalation · Dockerfile split for Chromium.

## Implementation order
1. `pyproject.toml` extra + `uv sync --extra scraping` + `playwright install chromium`.
2. `app/config.py` + `.env.example` settings.
3. `app/scraping/`: `errors.py` → `models.py` → `engine.py` → `scraper.py` → `download.py` → `__init__.py`.
4. `scripts/scrape_smoke.py`.
5. `tests/test_scraping_smoke.py` + marker wiring.
6. `README.md` structural-rule update.
7. `ruff check` + `mypy` clean.

## Verification
- `uv run ruff check app scripts tests` and `uv run mypy app` pass; `uv run pytest` (network deselected) stays green.
- **HTTP engine (default):** `scrape_smoke.py … --engine http` prints `ok=True` + title. Same via `uv run pytest -m network`.
- **Browser engine (flag-gated):** with `ENABLE_BROWSER_SCRAPING=true` + Chromium, `--engine browser` prints `ok=True` + title.
- **Gate holds:** with the flag off, requesting the browser engine raises `ScrapeFailed`.
- **Download:** stream a small public file → byte count returns, object lands under `tmp/` in MinIO.
