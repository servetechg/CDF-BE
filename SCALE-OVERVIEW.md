# Scale & Cost — Overview

Plain-language summary. Tables only, no technical background needed.
Full working and derivations: [SCALE-ESTIMATION.md](SCALE-ESTIMATION.md).

---

## 1. What the system does, once

| Step | What happens |
|---|---|
| 1 | Someone gives us **1 YouTube video** |
| 2 | We search **3 platforms** (TikTok, Instagram, Facebook) |
| 3 | We find **1,500 possible copies** |
| 4 | We download all 1,500 |
| 5 | We compare each one against the original |
| 6 | We return a ranked list of matches |

We call this **one request**.

---

## 2. What we assumed

Every number in this document depends on these. If reality differs, the numbers change.

| We assumed | Value |
|---|---|
| Videos are | **1 minute long** |
| Videos we check per request | **1,500** |
| Platforms searched | **3** |
| Average video file size | **10 MB** |
| We keep downloaded videos for | **7 days** |
| How closely we inspect each video | **5 snapshots per second + every scene change** (see section 8) |

⚠️ **The most important one is video length.** See section 9.

---

## 3. What one request costs

| | Amount |
|---|---|
| Videos downloaded | **1,500** |
| Data downloaded | **15 GB** |
| Time to finish | **~30 minutes** |
| Cost in server time | **~$0.15** |

---

## 4. What it costs per month

Three sizes. Pick the one that matches expected demand.

| | **Small** | **Medium** | **Large** |
|---|---|---|---|
| Requests per day | 10 | **100** | 1,000 |
| Data downloaded per day | 150 GB | **1.5 TB** | 15 TB |
| Storage needed | 1 TB | **10.5 TB** | 105 TB |
| Servers needed | **1** | **7** | **38** |
| Graphics cards (GPUs) needed | **0** | **1** | **5** |
| Internet speed needed | Basic | **Standard (1 Gbps)** | **Fast (10 Gbps)** |
| **Cost per month — own servers** | **$120** | **$700** | **$5,200** |
| **Cost per month — Amazon cloud** | $450 | $2,400 | $18,000 |
| **Cost per request** | $0.40 | **$0.23** | $0.17 |

**Recommendation: own servers.** Amazon costs about 3–4× more for the same work,
and none of what Amazon is good at applies to this kind of job.

---

## 5. How long things take

| Number of people using it at the same time | Time to finish (system as built today) | Time to finish (after a small config fix) |
|---|---|---|
| 1 person | 30 minutes | 30 minutes |
| 10 people | **2.5 hours** | ~35 minutes |
| 100 people | **25 hours** ❌ | **~9 hours** |

**Why:** the system currently only runs 2 jobs at a time. Everything else waits in
line. Fixing this is a one-line setting change plus adding more workers — it costs
nothing extra because the servers in section 4 are already sized for it.

---

## 6. Do we need graphics cards (GPUs)?

| Situation | GPUs needed | Cost |
|---|---|---|
| 10 requests/day | **0** — normal servers cope | $0 |
| 100 requests/day | **1**, rented by the hour | ~$260/month |
| 1,000 requests/day | **5**, worth buying | ~$12,500 once |

**Which card:** NVIDIA L4 (~$2,500 each). Not the expensive A100 — that one costs
6× more and is actually *slower* for this specific job, because our bottleneck is
opening video files, not raw calculation.

---

## 7. What we actually compare — the 12 similarity factors

When we ask "is this a copy?", we don't make one judgement. We run **12 separate
checks**, each producing a 0–100% similarity, then combine them into one score.

### 7.1 The factors, in plain English

| # | Factor | What it actually asks | Can it be faked? |
|---|---|---|---|
| 1 | **Audio fingerprint** | *"Does it sound identical?"* Like Shazam — a fingerprint of the soundtrack itself. Survives re-encoding, cropping, filters, and speed changes. | Very hard |
| 2 | **Motion fingerprint** | *"Does the picture change over time in the same way?"* A signature of the video's movement and cuts, not just still images. This is what Meta uses in production. | Very hard |
| 3 | **Overall video signature** | *"Does the whole clip look the same?"* One compact visual summary of the entire video. | Hard |
| 4 | **Sound ID** | *"Are both using the exact same audio track from TikTok's library?"* | Easy |
| 5 | **Names & brands** | *"Do both mention the same people, products, or places?"* | Easy |
| 6 | **Cover image** | *"Does the thumbnail look the same?"* | Medium |
| 7 | **Title** | *"How similar is the wording of the titles?"* | Easy |
| 8 | **Description** | *"How similar is the caption text?"* | Easy |
| 9 | **Username** | *"Is the account name similar?"* Reposters often mimic the original handle. | Easy |
| 10 | **Hashtags** | *"How many hashtags do they share?"* | Easy |
| 11 | **Length** | *"Are both videos about the same duration?"* | Easy |
| 12 | **Timing** | *"Was the copy posted after the original, and how soon after?"* | Easy |

**Factors 1–3 are the ones that actually prove a copy.** They look at the video and
audio content itself, so they survive cropping, watermarks, filters, re-uploading
and re-encoding. Factors 4–12 look only at the text and pictures *around* the video
— useful, fast, and free, but anyone can change a title.

### 7.2 ⚠️ How much each factor counts — today vs. when finished

This is the gap worth knowing about.

| Factor | Share of the score **today** | Share **when complete** | Status |
|---|---|---|---|
| Audio fingerprint | **0%** | **23%** | 🔴 Not built |
| Motion fingerprint | **0%** | **19%** | 🔴 Not built |
| Overall video signature | **0%** | **12%** | 🔴 Not built |
| Sound ID | 20% | 9% | 🟢 Working |
| Names & brands | 17% | 8% | 🟢 Working |
| Cover image | 17% | 8% | 🟢 Working |
| Title | 14% | 6% | 🟢 Working |
| Description | 8% | 4% | 🟢 Working |
| Username | 8% | 4% | 🟢 Working |
| Hashtags | 7% | 3% | 🟢 Working |
| Length | 5% | 2% | 🟢 Working |
| Timing | 3% | 2% | 🟢 Working |

**Read the top three rows.** Today, **0% of the score comes from looking at the
video or listening to the audio.** Every decision is made from titles, hashtags,
usernames and one cover image. When the media work is finished, **54% of the score**
will come from the content itself.

**The practical consequence:** we currently download 15 GB of video per request and
then score without opening any of it. The downloads exist to feed the three missing
factors. Until those are built, the downloading provides no scoring benefit — so
either finish them, or turn downloading off and save the storage and bandwidth in
section 4.

### 7.3 Three more checks that are collected but unused

| Factor | What it would ask | Status |
|---|---|---|
| **On-screen text** | *"Does the same text appear burned into the picture?"* | Collected, counts for 0% |
| **Spoken words** | *"Are the same words being said?"* | Collected, counts for 0% |
| **Frame-level match (VPDQ)** | *"Do individual frames match?"* | Collected, counts for 0% |

These are wired up but assigned no weight. Worth a decision: either give them weight
or stop collecting them.

### 7.4 How the checks combine

| Rule | What it means |
|---|---|
| Missing checks are **skipped**, not scored as zero | A candidate we know little about isn't unfairly penalised |
| The remaining checks are **re-balanced to 100%** | The score always means the same thing regardless of how much data we have |
| Every score records **which version of the rules** produced it | A result from six months ago can still be reproduced and explained |
| Every score can list **which factors contributed and by how much** | We can always answer "why did this score 87?" |

---

## 8. How closely do we look at each video?

A video is a sequence of still pictures — typically 60 per second. We don't need to
examine all of them, but we do need enough to catch fast cuts and short clips.

### 8.1 The options

| How we sample | Snapshots from a 1-min video | Catches fast cuts & short clips? | Cost/month at 100 req/day | Verdict |
|---|---|---|---|---|
| 1 per second | 60 | ⚠️ **Misses short clips and fast edits** | $445 | ❌ Too coarse |
| **5 per second + every scene change** | ~300 | ✅ **Yes** | **$700** | ✅ **Recommended** |
| 15 per second | 900 | ✅ Yes | $1,300 | Little extra benefit |
| Every single frame (60/sec) | 3,600 | ✅ Yes | **$3,900** | ❌ 5.5× the cost, near-zero extra information |

### 8.2 Why not every frame

| Point | Detail |
|---|---|
| Neighbouring frames are nearly identical | At 60 per second, frame 1 and frame 2 differ by about 2%. Storing both adds repetition, not detail. |
| The real information is at **scene changes** | That's why the recommendation samples scene changes explicitly, rather than blindly on a timer. Nothing meaningful gets skipped. |
| It costs 5.5× more | $3,900/month vs $700/month, at 100 requests/day. At 1,000 requests/day it needs ~83 graphics cards instead of 5. |
| Audio is **not** sampled this way | Audio is analysed continuously, end to end. So even a 3-second clip is caught by the audio fingerprint — the strongest single factor — regardless of how the picture is sampled. |

### 8.3 The safeguards that make the concern go away

| Rule | Why |
|---|---|
| Always capture **every scene change** | Guarantees no cut or transition is missed, whatever the timer says |
| Never take fewer than **30 snapshots** from any clip | Protects very short videos — a 3-second clip still gets 30 snapshots, not 3 |
| Sample by **time**, not by frame number | Phone-shot video has an unstable frame rate; counting frames drifts, counting seconds doesn't |
| Compare **every snapshot against every snapshot** | Handles clips that were trimmed or start at a different point |

**Bottom line:** the concern about missing detail is fair, and the fix is 5 per
second plus scene changes plus a 30-snapshot floor — not every frame. That costs
$255/month more and removes the risk. Every frame costs $3,455/month more and adds
essentially nothing.

---

## 9. ⚠️ What happens if videos are longer than 1 minute

Everything above assumes 1-minute videos. This is the assumption most likely to be
wrong, and it changes the numbers a lot.

| Average video length | **1 min** *(assumed)* | 3 min | 5 min | 10 min |
|---|---|---|---|---|
| Storage per request | 15 GB | 45 GB | 75 GB | **150 GB** |
| Time per request | 30 min | 58 min | 86 min | **2.6 hours** |
| Servers needed (at 100/day) | 7 | 10 | 13 | **20** |
| **Cost per month (at 100/day)** | **$700** | **$1,400** | **$2,100** | **$3,800** |

**In short: 10× longer videos = ~5× the cost and ~5× the time.**

👉 **This is the first thing to confirm before committing to any number in this
document.**

---

## 10. The three real risks

| # | Risk | Why it matters | What to do |
|---|---|---|---|
| 1 | **Proxy costs** | Social platforms block bulk downloading. The usual fix is renting "residential" internet connections — billed **per gigabyte**. We move 15 GB per request. Done naively this costs **$60–120 per request**, versus $0.23 for everything else. | Use flat-rate connections (~$400–1,000/month unlimited) instead of per-gigabyte ones. Decide this **before** building. |
| 2 | **Platforms blocking us** | 100 requests/day × 3 platforms is a lot of traffic from one place. Platforms will notice. | Budget for proxies from day one. This is the real ceiling on growth — not servers, not storage. |
| 3 | **Storage never gets cleaned up** | We're set to delete videos after 7 days, but nothing actually does the deleting yet. At 1.5 TB/day, disks fill up permanently. | Build the cleanup job before going live. Small task, but blocking. |

**Note that none of these are compute or hardware problems.** Servers are cheap here.
The risks are all about access and housekeeping.

---

## 11. Decisions needed before building

| # | Question | Recommended answer |
|---|---|---|
| 1 | How long are the videos, really? | **Confirm this first.** Everything depends on it (section 9). |
| 2 | How closely do we inspect each video? | **5 snapshots/second + every scene change + a 30-snapshot minimum.** Not 1/second (too coarse), not every frame (5.5× cost, no benefit) — section 8. |
| 3 | Do we finish the audio and video matching? | **Yes — it's the whole point.** Today 0% of the score looks at the actual content (section 7.2). Downloading 15 GB per request only pays off once this exists. |
| 4 | Own servers or cloud? | **Own servers.** 3–4× cheaper (section 4). |
| 5 | How do we handle proxies? | **Flat-rate, not per-gigabyte.** Biggest cost risk (section 10). |
| 6 | Buy or rent GPUs? | **Rent** below ~500 requests/day. Buy above that. |
| 7 | Fix the "2 jobs at a time" limit? | **Yes.** Free, and turns 25 hours into 9 (section 5). |
| 8 | Build storage cleanup? | **Yes, before launch.** Not optional at this volume. |
| 9 | The 3 collected-but-unused checks? | **Decide:** give them weight or stop collecting them (section 7.3). |

---

## Bottom line

| Question | Answer |
|---|---|
| Is this affordable? | **Yes.** ~$700/month for 100 requests/day. |
| Is it fast enough? | **Yes**, after a free config fix — 9 hours for 100 requests. |
| Do we need expensive hardware? | **No.** One mid-range graphics card, rented. |
| Is the matching good enough today? | **Not yet.** It scores on titles and hashtags only — the audio and video matching isn't built (section 7.2). |
| What could kill it? | **Proxy costs and platform blocking** — not technology. |
| What must we confirm first? | **Real average video length** (section 9). |

> All prices are approximate, in USD, as of early 2026, for comparing scale — not
> for quoting to a supplier.
