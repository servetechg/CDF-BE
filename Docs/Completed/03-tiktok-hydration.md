# 03 — TikTok URL hydration

**Completed:** 2026-07-18 · **Related plan:** [Docs/Plans/02-tiktok-hydration.md](../Plans/02-tiktok-hydration.md)

## What this is

The first feature you can actually run and watch work: paste a real TikTok
video link into a terminal command, and the system fetches real facts about
that video — its caption, the creator's handle, a thumbnail, view/like
counts, and (when possible) a direct link to the video file itself — and
prints them out. This is the first genuine, working slice of the product,
built on top of the scraping foundation from the previous milestone.

## Why it was built

Everything built so far was either scaffolding (empty rooms, no furniture) or
a general-purpose tool (the scraper) proven only against a harmless test
page. The next real step for the product is "can we actually go get
information about a video on a real platform?" — and TikTok was chosen to
answer that question first because it's the easiest of the three target
platforms to work with (it publishes a free, official mini-info endpoint that
Facebook and Instagram don't).

## How it works

Getting solid information off a real TikTok page is unreliable if you only
have one method — pages get blocked, layouts change, automated visitors get
challenged. So this uses **two independent sources and combines them**:

1. **TikTok's official "info card" service (oEmbed).** This is not scraping
   at all — it's a service TikTok itself publishes for anyone to use (the
   same thing that powers "embed this video" buttons on other websites). It
   reliably returns the caption, creator name, and thumbnail. It's never
   blocked and needs no special setup, so it acts as a **guaranteed
   baseline** — we always get *something* real back.
2. **The Crawlee scraper (built last time).** This visits the actual TikTok
   page and reads a much richer chunk of data TikTok embeds in the page for
   its own use — full caption, view/like/comment counts, exact video length,
   and critically, **the direct link to the video file**, which the free
   info-card service can't provide. This is the one that can eventually
   download the video for comparison against a source YouTube video.

The system tries the scraper first (it gets the richer data), and if that's
unavailable for any reason, it still has the guaranteed baseline from the
official info service. Whatever combination of data comes back gets merged
into one clean result, along with a small "trace" noting exactly which
source provided which piece — so it's always clear what's real data vs. a
gap.

If a URL isn't from a supported platform, or somehow nothing at all could be
learned about it, the system says so plainly rather than guessing or
crashing.

## What's included

- A runnable terminal command: paste any TikTok video URL, get back structured facts about it.
- The "always get something" official-info-service path.
- The "get the rich data + video link" scraper path, layered on top.
- An optional flag to actually download the video file into storage, when a video link was found.
- Clear, typed error messages for unsupported links instead of crashes.
- Automated tests proving the data-extraction logic works correctly, without needing the internet.

## What's NOT included yet

- Instagram and Facebook — same idea, not built yet (tracked as the next plan).
- Nothing is saved to a database yet — this is a standalone terminal tool, not wired into the website or the background job system.
- No handling yet for when TikTok actively blocks automated visitors for a while (it does this if hit too many times too quickly) — the official-info-service path keeps working regardless, but the richer scraper path can go quiet until the block clears. Working around that with rotating exit points is planned as later work, not this pass.
- Shortened TikTok links (the kind you get from the share button) aren't resolved yet — this expects the full, direct video link.

## Where to look in the code

- `scripts/hydrate_url.py` — the runnable command-line tool.
- `app/platforms/tiktok.py` — combines the two data sources into one result.
- `app/platforms/hydration/oembed.py` — the official "always works" info service.
- `app/platforms/hydration/html_fetch.py` — the real scraper, reading TikTok's own embedded data.
- `app/platforms/detect.py` — figures out which platform a pasted URL belongs to.

## How it was verified

- Ran the tool against a real, live TikTok video and got back genuine data —
  the actual video caption, the actual creator's username, and a real
  thumbnail image link — not placeholder or fake data.
- Confirmed the richer scraper path can, when not blocked, pull the complete
  picture: full caption, exact video length, view/like/comment counts, and a
  direct video file link — verified once at full strength before TikTok's
  automated-traffic protection kicked in from repeated testing in a short
  window (expected behavior for any bot-detection system, not a flaw in the
  tool).
- Confirmed the "always works" baseline never failed once, across every test
  run — including the ones where the richer path was actively being blocked
  — proving the two-source design does what it's meant to do.
- Confirmed a bug where the richer path was checking the page too early
  (before TikTok finished loading its own data) — fixed by having it wait
  briefly for that data to appear before giving up.
- Confirmed clean, sensible error messages for an unsupported website and for
  a supported-but-not-yet-built platform (Instagram), instead of the tool
  crashing.
- All automated checks (tests, code style, type-safety) pass clean.
