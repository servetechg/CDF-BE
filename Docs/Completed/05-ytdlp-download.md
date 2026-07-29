# 05 — Video download via yt-dlp

**Completed:** 2026-07-20 · **Related plan:** [Docs/Plans/04-ytdlp-download.md](../Plans/04-ytdlp-download.md)

## What this is

The ability to actually download the real video file from a TikTok (and,
architecturally, Instagram/Facebook) link — not just read details about it.
This closes the gap found at the end of the last milestone, where trying to
download a video's file ourselves got rejected by TikTok's servers.

## Why it was built

Two milestones ago, the system learned to find and describe TikTok videos.
But to actually compare a suspected repost against the original YouTube
video, the system eventually needs the real video file, not just a
description of it. The previous attempt to grab that file directly failed —
TikTok's servers returned a "you're not allowed to do that" error instead of
the video. This milestone brings in a specialized, widely-trusted open-source
tool (`yt-dlp`) that already knows how to get past that specific problem for
thousands of sites, TikTok/Instagram/Facebook among them.

## How it works

Downloading a video from a site like TikTok isn't as simple as fetching a
link — the real video file is protected: the site checks you're actually
coming from its own video page, checks what "browser" is asking, and
sometimes checks you're logged in. `yt-dlp` already knows how to satisfy all
of that correctly for the sites it supports, so rather than reinvent it, this
system now calls out to `yt-dlp` to do the actual downloading, then takes the
finished file and stores it in the project's file storage (MinIO).

Because sites like TikTok change their pages often (breaking tools that try
to download from them), this also includes a self-repair mechanism:

- **On the spot:** if a download fails, the system automatically fetches the
  newest version of the download tool and immediately tries again once.
- **Every day:** a scheduled check pulls the newest version regardless, so
  the tool doesn't go stale even without a failure to trigger a fix.

This whole feature has a single on/off switch, defaulted to **on**, so
someone can turn it off in one step if ever needed (for example, if a
platform starts blocking the server's internet address).

## What's included

- Downloading a real, working video file from a TikTok link into storage.
- Reading a video's details (title, uploader, view count, likes, etc.) without downloading the whole file, when only the details are needed.
- A safety cap on file size, so nothing enormous or unexpected fills up storage.
- Automatic self-repair: retry-after-update on failure, plus a daily check regardless.
- A one-switch kill-switch to fully disable this feature if needed.

## What's NOT included yet

- Instagram and Facebook downloads specifically need an extra ingredient (a saved login, and video-editing software installed on the server) that hasn't been set up yet — the mechanism is ready for them, just not tested against them.
- Making the self-repair "stick" permanently inside a deployed server container — right now it works well on this dev machine and would work on a regular server, but a fully containerized production deployment needs one more small piece of setup to make updates persist across restarts (already written down as a known follow-up).
- Automatically downloading every video found by the search feature in bulk — today it's one video download at a time, on request.

## Where to look in the code

- `scripts/download_video.py` — the runnable command: give it a link, get a downloaded file (or just its details with `--info-only`).
- `app/platforms/ytdlp.py` — the core wrapper around the download tool, including the self-repair logic.
- `scripts/update_ytdlp.py` — manually trigger the self-repair check.

## How it was verified

- Downloaded a real, live TikTok video and confirmed it landed in storage as
  a genuine ~1.9MB video file — checked its very first bytes by hand and
  confirmed they match the standard signature every real video file starts
  with, not an error page pretending to be one.
- Confirmed `--info-only` returns real, accurate details for that same video
  (title, millions of real view counts, real like counts) without downloading
  the file.
- Found and fixed a real, significant bug while testing the self-repair
  feature: it silently failed every single time, because the specific update
  command it used doesn't actually exist in how this project is set up (both
  on this development machine and, it turned out, in how the project would
  actually be deployed for real use). Fixed it to use the correct command for
  this project's setup, with a safe fallback for other setups — then proved
  the fix by running the self-repair for real and watching it successfully
  fetch and switch to a newer version.
- All automated checks (tests, code style, type-safety) pass clean.
