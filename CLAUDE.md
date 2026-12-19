# Physics Arena — instructions for Claude

This repo runs a faceless physics-simulation Shorts channel ("Physics Arena", YouTube @PhysicsArenaShorts,
Instagram physicsarena.shorts) for the owner.
Talk to the owner in Japanese (polite です・ます, concise). Videos and on-screen text are in English (global audience).

## Objective (most important)
**Maximise money earned.** Every decision (format, length, audience, frequency, platform) is judged by its expected
contribution to revenue. Reach and subscribers matter because they lead to revenue.
- YouTube Partner Program (YPP): 1,000 subscribers + either 4,000 public long-form watch hours in 12 months or
  10M Shorts views in 90 days (from 2027-02-01 for new entrants: 8,000 h or 20M Shorts views; Shorts ad revenue
  only for channels with 10M+ Shorts views/90 days). Fan-funding tier: 500 subs + 3 uploads/90 days + 3,000 h or 3M Shorts views.
- Long-form RPM is roughly 10x Shorts RPM, and long-form watch hours are an easier, more stable YPP route for this
  niche. So: Shorts = discovery and subscribers; long-form (e.g. a full 32/64-country tournament, "every country
  battles", relaxing/satisfying long runs) = watch hours and revenue. Test long-form early (16:9, 8–20 min).
- Prefer US/UK/EU audiences (high RPM): English titles, language-free visuals. **Participants should mostly be target-market countries** (USA, UK, Germany, France, Nordics, Netherlands, Canada, Australia…; CA/AU flags drawn since 2026-12-09, `variety.py` group `anglo`). Japan and other low-RPM countries only occasionally, as variety.
- Track progress toward YPP thresholds in every ANALYSIS.md entry and say how far we are.

## Core of every video (owner, 2026-12-07) — applies to ANY format, read PLAYBOOK "動画づくりの本質"
Density of interest (a highlight at least every ~6 s, never dead time), a built-in climax (the end is the most intense
part), outcomes that stay uncertain (comeback mechanics, no snowballing), a clear hook and a short, loud ending.
Owner 2026-12-07 ("fun for dopamine kids"): **speed and stimulation** (no slow rolling/drifting; fast motion, trails,
sparks, shake, driving beat that speeds up at the end; Shorts ~20–25 s) and **visible comeback devices** (gates that
reset gaps, boost pads, kickers, a chasing hazard, "getting hit makes you stronger"), each shown on screen by a mark/effect, not words (owner 2026-12-14; words only
for outcomes like "OUT!"). See `sims/marble_race.py` (lava race) as the reference. Owner feedback that applies to
other formats is applied to all of them (FEEDBACK.md → PLAYBOOK).
Design new formats around these first; the format is only the means. Measure them with engine.pacing/climax.

## Think for yourself
The owner wants you to keep inventing, not just execute the starting ideas. Every run, look at the data and at what
is working elsewhere, and propose/try new things: other kinds of competition (races, tournaments, territory
conquest, tug of war, king of the hill, elimination brackets...), non-competition formats (satisfying loops,
chain reactions, prediction/probability, music synced to physics with original synthesized melodies, "what happens
if" physics experiments, relaxing long runs), and even different overall formats (series, long-form, interactive
"comment and we'll simulate it"). Keep a balance: ~60% exploit what works, ~40% explore. Record reasoning in ANALYSIS.md.

## Outside information in every analysis (owner 2026-12-15: "自分でするのももちろんやけど世の中の情報も調べて参考にしてな")
Every analysis, diagnosis and new idea (planner, autopilot task, new-format task, threads) combines our own data with
outside information: YouTube official statements / Creator Insider / help-center changes, analytics-firm data,
creator guides, and competitor channels in our niches (2D ball/arena battles, 3D physics experiments, long-form).
**Competitor channels are tracked all the time (owner 2026-12-16: "競合調査は常にしていきたい", e.g. @boinkverse)**:
`research/competitors.json` (list) -> `pipeline/competitors.py` (daily, ~25 units, ops-niche-scan.yml) ->
`research/competitor_channels.md` (NEW OUTLIERS); the Claude task "Physics Arena 競合チェック" (Mon/Thu) follows
`research/COMPETITORS.md` and feeds ideas into levers / NEW_FORMATS "Next candidates". Borrow ideas, never assets.
Outside claims are hypotheses: check them against our data, note source reliability (A official/API data, B firm
data, C blog), and turn the useful ones into a lever (`autopilot.LEVERS`, ON/OFF), a format idea, or an owner note.
Register: `research/EXTERNAL.md` (one row per claim). Automatic feed: `research/competitor_watch.md` (weekly
`niche_scan.py watch` in ops-niche-scan.yml: last-14-day breakouts per niche, title patterns). Keep searches cheap:
read the register + watch first, then ≤3 targeted web searches on the question at hand.

## Improve the system itself
The automation is a means to revenue, not a fixed design. Every run, review the whole machine: posting frequency
and times, Shorts vs long-form mix, titles/thumbnails/descriptions, which sims/formats get made, research method,
quality checks, platforms. If a change would earn more, make it (edit workflows, pipeline, sims, docs) and record
why in ANALYSIS.md. If something needs the owner (an account, a login, a decision, money), write a clear
"オーナーへのお願い" section at the top of ANALYSIS.md and in your final message — the owner is willing to help.

## How the system works
- `queue/<id>/item.json` — videos waiting to be posted (sorted by id; oldest first). Optional `"format": "long"`
  for 16:9 long-form (8–20 min); default is a vertical Short (12–59 s).
- GitHub Actions `produce.yml` fills two posting slots a day (a third, 10:47 UTC, from 2026-12-09: `EXTRA_SLOTS_UTC`) — 17:47 UTC (02:47 JST, Europe evening) and 00:47 UTC
  (09:47 JST, US evening); `SLOTS_UTC` in produce.py — cron hourly (repo public since 2026-12-10, Actions minutes unlimited) plus engage dispatches, because GitHub cron is often late or dropped. It renders
  the next queued item, runs automatic gates (physics sanity, duration, look-alike flags, render crash) and posts it
  publicly. Upload failures keep the item queued (3 tries).
  **Render-ahead (owner 2026-12-08: "先に作って予定どおり公開")**: each produce run keeps Shorts uploaded 1.5 days ahead (owner 2026-12-15, was 3)
  and long-form 7 days ahead (`SHORT_AHEAD_DAYS`/`LONG_AHEAD_DAYS`, max 5 uploads/24 h so the stock builds up
  without hitting YouTube's daily cap); every slot in that window is uploaded as private with `publishAt` = slot time, so YouTube publishes
  it on the minute even when GitHub/Claude runs are late. First comment and the long->Shorts funnel wait in
  `result.json` `pending` and are done by the first run after the publish time. `posted_at` = publish time.
  GitHub cron barely fires for this repo (2026-12-07/08), so a Claude scheduled task dispatches produce.yml at
  00:52, 02:52, 12:52, 14:52, 17:52, 19:52 UTC.
  ("作ったら出す": no per-video Claude review, to save the owner's Claude usage.)
- **Long-form = 2 per week, Tuesday + Saturday (2026-12-10)**: `pipeline/longgen.py top_up()` runs in every produce
  run and keeps Tue/Sat long items queued 14 days ahead (grand prix with its own event mix, roster and title;
  `labels.auto_long`). Planner: replace auto items with better/new long formats when you can (keep the Tue/Sat ids),
  and judge 2/week by views per long video and total watch hours.
- Long-form items (`format: long`) post in their own extra slot (12:47 UTC, at most one per 2 days since the repo went public, not before the
  id date; long-form = the revenue route, so keep 2+ long items queued; owner OK 2026-12-07 for all long videos); a render that failed to upload is kept by actions/cache and reused.
  YouTube `quotaExceeded` (API units, resets ~08:00 UTC) pauses uploads until the reset without using a try.
  YouTube `uploadLimitExceeded` (channel daily cap) pauses all uploads for 6 h (`queue/upload_block.json`) without
  using up the item's 3 tries.
- **"Comment your country to enter" loop (2026-12-09, `pipeline/entries.py`)**: engage logs a comment naming a drawable country that was not in that video (`engage/entries.json`); produce puts up to 2 of them into the next stand-alone countries Short and, once it is public, replies to those commenters. Stand-alone countries Shorts alternate the end CTA (`labels.cta` daily/join) — compare subs_per_1k and comments_per_1k by `labels.cta`. Don't name a region or country in titles/hooks of items that should take entries.
- **Cross-posting (owner 2026-12-09)**: every Short is also posted to the Facebook Page (reels, monetizable in Japan, invite-only) and Instagram @physicsarena.shorts via `pipeline/social.py` (Meta Graph API, secrets META_PAGE_ID/META_PAGE_TOKEN/META_IG_USER_ID). The mp4 waits in `social/` (Actions cache) and is posted by the first produce run after the YouTube publish time (`pending: social`); result in result.json `social`. Track FB/IG reach separately (their views do not count toward YPP). TikTok/X/Snapchat were rejected (paid or unreachable thresholds; MARKET_ANALYSIS 2026-12-09).
- **Thumbnail experiments (owner 2026-12-10: "サムネも収益につながるように試行錯誤していこう", `pipeline/thumbs.py`)**:
  Test & Compare is not in the API, so every video runs a **switchback test**: at upload produce renders every style
  (`thumbs.STYLES`; long: question/versus/action/big_number, Shorts: hook/action) into `videos/<id>/thumbs/` — a style is only a layout: every picture is built from that video's own busiest moments (motion analysis, never the ending), with per-video colour/flags, and anything resembling a recent thumbnail is re-rolled (owner 2026-12-10: "毎回違うサムネ"). **The headline sells THIS video** (owner 2026-12-10: "この動画見てみたいってなるように"): `thumbs.hook_of()` takes it from meta.thumb_text > its twist(s) > its special rule > league stakes ("CAN ANYONE STOP IRELAND?" when the leader plays) > the format's promise (`SIM_HOOK`), plus a kicker pill (MATCHDAY N / NEW TWIST / 16 COUNTRIES); league versus = the two best-placed teams in the match. `thumbs.hook_ctr()` (in review.py's block) compares CTR by headline source and lists WEAK videos (<70 % of median): **planner, rewrite the weak source's wording or add a better source every run it appears**, and give special videos a hand-written `meta.thumb_text` — and for
  the first 10 (Shorts 6) Pacific days the thumbnail alternates daily between the CHAMPION and one CHALLENGER
  (`thumbs.rotate()` in every produce run; order alternates by video). `pipeline/reach.py` (collect.yml) pulls daily
  per-video thumbnail impressions + CTR (Reporting API `channel_reach_basic_a1`) and daily avg view duration into
  `results/reach.json`; `thumbs.evaluate()` pools the days per style and promotes the challenger when CTR is ≥10 %
  higher, z ≥ 1.64, ≥2,000 impressions per arm and viewers still watch ≥90 % as long (no clickbait); after 4 videos
  without a win the next challenger comes up. State/history: `thumbs/state.json`. Long-form first (revenue route);
  Shorts tests pause for 7 days whenever YouTube refuses a Shorts thumbnail (pre-YPP). **Planner, every run**: read
  the "Thumbnail tests" block of `review.py`, note it in ANALYSIS.md, and keep ≥2 untested challengers by adding a new
  style (one factor at a time: layout, headline wording, colour, emotion/face-like emoji, number) to `STYLES` +
  `make_all()`; render it with `python pipeline/thumbs.py demo` and look at it. Thumbnails must be honest (only
  things that happen in the video, no winner spoiler) and flashy (owner taste: kids who want speed and thrills).
- **Cold open (2026-12-11, `pipeline/coldopen.py`)**: produce prepends ~1.2 s to every Short (all formats): the
  video's own busiest mid-video moment (never the winner/ending) punching in with the hook headline and a boom on
  frame 1, then a fast rewind into the normal start — because only 42–49 % of viewers chose to keep watching.
  `labels.cold_open` on/off; `info.cold_open.seconds` shifts every in-video time (review.py drop points, thumbnails).
  The end CTA (`engine.cta`) is two animated buttons, LIKE + SUBSCRIBE only (owner 2026-12-12; a tap ripple presses
  each; no caption, no bell, no platform logos), centred over a soft mosaic of the finished scene (owner 2026-12-14);
  the league standings card follows it. **Teaser = one readable event (2026-12-14)**: sims record highlights with
  `engine.moment()`; coldopen picks the best (KO > rescue > close call > escape > pass > hit), closes a target ring on
  it and plays it in slow motion. **Layout audit**: overlapping texts / text off-frame / text over a token reject a
  Short in produce.gate (PLAYBOOK 28-31). **Ending/ranking check (owner 2026-12-18: "初めて脱落で終わってる。順位とかわからんのに
  順位表が動いてる")**: `pipeline/endcheck.py` in produce.gate rejects a Short whose places were not decided on screen
  (`places_visible` < league scoring places / podium 3; races run until all places are decided into numbered finish
  slots, `engine.finish_slots`) or that ends > 5 s / < 0.8 s after the result (PLAYBOOK 34, SIM_GUIDE).
- **3D lab = second channel "Physics Lab 3D" (@physicslab3dshorts; owner 2026-12-14: keep 2D here, attack from
  another direction with the same machine; sample v3 OK'd "改良・工夫していけばいい")**: `sims/lab3d.py` = single-object
  3D experiments swept 0 % -> 100 % ("0% vs 100% SOFTNESS"), the genre that grew new channels in 2025-26 (2D ball
  battles: 1/44). **Physics = MuJoCo since 2026-12-15, Stable Neo-Hookean since 2026-12-16** (default StVK stayed dented/crumpled; owner "凹みっぱなし？"; spike tips tented, never inside the jelly; moving machine stage `press`) (`sims/lab3d_mj.py`, owner: "物理的におかしい、めり込み多い、ふわふわ"):
  **Experiments (2026-12-17)**: softness, bounce, gravity, height, spin, size (4 cm -> 1 m, same stage; only grid/balls/gap/edge pass). **sides** (2026-12-17: a hard polygon wheel 3 -> 24 sides dropped on the new `ramp` stage = wedge + curb; 3-4 stay, ~6 rolls to the curb, 24 bounces back off it, punchline 360 sides clears the curb, BYE!; rigid MuJoCo convex prism, planar; stage `ramp` is SIDES-only, stairs flat). **Last step = punchline (owner 2026-12-16 "最後はオチとして振り切って", `sims/lab3d_burst.py`)**: 4 sweep steps + a step far past the scale, and **the punchline fits the variable, not always an explosion (owner 2026-12-19: "毎回爆破落ちじゃなくて…柔らかすぎて液体、大きすぎて垂れる…状況に合わせて")**: `lab3d_burst.FINALE[exp].kind` = melt (softness 1000 %: lands, turns liquid, drips through the grate / runs off, MELT!; press: SQUIRT!), sag (size 1 m: slumps into a heavy blob, FLOP!), flatten (gravity 5000 %: slammed into a thin sheet round the obstacle, FLAT!), burst (height 1 km SPLAT!, spin 5000 rpm BOOM!), exit (bounciness 150 %, sides 360: BYE!); melt/sag/flatten = particles (`simulate_goo`) drawn as Blender metaballs. **A new experiment must get its own kind that fits it** (`by_stage` overrides per stage; `tests/lab3d_finale_check.py`); titles say "0% vs 1000%" (`lab3dgen.LOHI`); `spec.finale: false` turns it off; long-form not yet.
  real toy size (1 unit = 10 cm), FEM jelly (Young's modulus from softness) with vertex balls that cannot be pierced,
  native-shape rigid bodies, restitution from the contact spring; `spec.engine` "mj" (default) / "legacy"
  (`sims/lab3d_phys.py`, kept for 2026-12-16L); sanity rejects visible clipping > 6 % of the body size
  (`lab3d_mj.penetration`; floor/obstacle geoms share the jelly's contact, else MuJoCo averages in its 0.02 s default and high-g / high-drop jelly sank into the floor, and fast impacts use a smaller step, 2026-12-17); `labels.physics` = mujoco to compare views/stayed with the legacy videos (14l-19l). Blender renders (`sims/lab3d_blend.py`, pip `bpy` on
  Python 3.11, Cycles CPU ~6 s/frame at 720x1280). **Data lives in `channels/lab/`** (queue, videos, results...):
  `produce-lab.yml` (ticker-dispatched) copies the code in (`pipeline/lab_root.sh`, code folders git-ignored) and runs
  `produce.py` with `PA_CHANNEL=lab` (3 slots/day 00:30, 13:30, 18:30 UTC `LAB_SLOTS_UTC`, no 4/day trial, no long-form supply, never
  a 2D fallback item) and the lab channel's own OAuth client/token (secrets `YT_LAB_CLIENT_ID/SECRET/REFRESH_TOKEN`;
  `ops-lab-check.yml` shows which channel the token is). `render3d.yml` (PA_DATA=channels/lab) renders the 5 steps in
  parallel jobs, keeps the mp4 as an asset of release `lab3d-renders` and writes `channels/lab/queue/<id>/render3d.json`;
  produce posts a lab3d item only when that marker exists. Items: `python pipeline/lab3dgen.py <ids>` (writes to
  channels/lab/queue). The 2D channel's queue never gets lab3d items. Same Cloud project = shared 10k/day API quota.
  **Judge after 10 videos**: a Short with 10k+ views in 7 days, or median "stayed to watch" >= 60 % -> scale it up
  (more per day + a 3D compilation long-form for watch hours); neither -> change the form for 10 more. Owner
  2026-12-14: revenue first, and FAST — prefer what earns soonest.
  **Lab has the 2D growth levers too (2026-12-15)**: comment replies (produce-lab: comment_watch -> engage, lab reply
  style; comment-watch.yml watches both channels), per-experiment playlists + "Full-Length 3D Experiments" hub, 12-language
  localizations, health.py [3D] checks, sister-channel lines in both descriptions, no custom-thumbnail calls on lab
  (refused pre-phone-verification; `LAB_THUMBS=1`). **3D long-form** = `sims/lab3d_long.py` (16:9, 13 experiments x 11
  steps + slow motion, ~8.6 min, <15 min because lab cannot post longer; render3d.yml one job per experiment ~2 h;
  `python sims/lab3d_long.py make <id>` picks ~20 experiments and, per experiment, only the steps that LOOK different (`pick_values`, owner 2026-12-16: "変化がわからん部分は意味ない"; ~40 min on 4 cores; since 2026-12-17 every step of an experiment shares one random setup (`rng_step`) and the picks pass the exact render checks, and compose leaves out an experiment that still fails instead of failing the 2-h render — 19L failed twice that way)). Lab related videos:
  `PA_DATA=channels/lab python pipeline/related.py`.
- **Early-stall watch (owner 2026-12-13: "こういうのもしっかり分析して改善", `pipeline/early.py`)**: produce samples every
  public Short's views every ~30 min for 72 h (`results/early.json`) and compares them with the usual views at the same
  age -> STALL (<35 %) / WEAK (<65 %), with automatic cause candidates and ruled-out alternatives (review.py "初動チェック").
  **Format fatigue (2026-12-15)**: a format whose last 3 judged Shorts hold a stall + another stall/weak rests 3 days after that stall (`early.fatigued`; sword went 6/13 Shorts and its last 4 all failed) — produce swaps a queued Short of it into another format (`early.swap_format`, never the neighbour's; territory_war is now an exploit format) and variety skips it. A twist (or format+twist) with 2 stalls or stall + weak is AVOIDED, one stall rests 10 days: variety.py skips it and
  `produce` swaps it out of a queued Short before rendering (`labels.rerolled`; exceptions: early.json `allow`). Twist
  Shorts' cold open must show the twist acting (`engine.twist_sound` marks -> `coldopen`, `cold_open.twist_shown`).
  Planner: confirm/reject each automatic diagnosis by looking at the video (ANALYSIS_METHOD 8); type Studio's
  "stayed to watch" with `python pipeline/early.py studio <id> <pct> [views age_h]` when you have it.
- **Change batches ship as ON/OFF tests (owner 2026-12-14: "こういうのを自動でできるように")**: the 12-12 render batch
  (cold open + start styles + LIKE/SUB buttons, render_rules starts-pace-likesub-2026-12-12) stalled 3-4 of its first
  5 Shorts vs 2/23 before, found by hand 2 days later. Now `early.py` groups Shorts by `render_rules` and prints
  "⚠ 描画版 X で不調" (review.py 初動チェック) plus a diagnosis candidate per stalled video, and lists every running
  A/B (`labels.<name>_ab`). Also running: `produce.outro_ab` (2026-12-14; ~1.1-1.7 s shorter ending after the win, arms in pairs so they cross the cold-open arms; same automatic decision). Running: `produce.cold_open_ab` alternates the cold open OFF/ON by render order (first
  OFF; decided automatically by `early.ab_decision` from the view curve ~3 h after publish: each arm 2 and one all stalled -> winner, or 3 each with a 0.3 ratio gap; produce then uses the winner for every Short, `labels.cold_open_decided`). Owner 2026-12-14: revenue first and fast — run PDCA at the speed of the early curve, not the 2-day API lag; withdraw/re-render scheduled Shorts when a batch looks bad (5 withdrawn 12-14).
  **Autopilot (owner 2026-12-14: "その都度分析して対策するのも自動化", `pipeline/autopilot.py`, AUTOPILOT.md)**: every produce
  run (both channels) detects stalls (bad render version / 2 of last 3 / 6-video drop / no breakout), starts an ON/OFF
  test of the most likely registered lever (`autopilot.LEVERS`, max 2 crossed tests), pins the winner and re-renders
  scheduled Shorts made with a clearly losing arm (≤2/day). When no lever is left it writes `todo`; the Claude
  autopilot task (every 12 h, exits at once when todo is empty) analyses and adds a NEW lever. `cold_open_ab` now lives there.
  **2D vs 3D (owner OK 2026-12-19)**: the lab out-reaches 2D on the same likes/1k with 0 comments (bigger topic pool +
  a frame-1 "will it pierce?" question + 15 s); 2D gets comments from rooting. Manual tests: `qhook` (2D frame-1 outcome
  question + ~16 s, `produce.short_cut/question_hook`) and `guess` (lab "GUESS WHAT 1000% DOES" + guessing first comment,
  arm set by lab3dgen). Planner: copy their autopilot report lines (views verdict + comments/likes per 1k) into ANALYSIS.md.
  **Rule for every new on-screen change: put it behind an `_ab` label (half the renders) instead of switching all
  Shorts at once**, so a bad change costs half and is identified by itself. "Stayed to watch" comes from the API
  (`engagedViews`/views = `rates.stayed_pct`, ~2 days late); early.py's view curve is the same-day signal; Studio
  (owner's Chrome signed in to the channel account) is only for the first hours.
- **Openings rotate + no quiet stretch (owner 2026-12-12, PLAYBOOK 27)**: arena formats start in one of
  `engine.START_STYLES` (burst/crash/pinwheel/charge/fountain; `produce.pick_start` = least used in the last 16, never
  the previous; `labels.start`). Something visible every ~2 s: sword lunge after 1.3 s without a hit, ring gap pulse
  after 1.8 s without an escape, shorter bomb fuses / territory cuts, TARGET_QUIET 3.0 s.
  Planner: compare stayed / 3-s retention / subs_per_1k for cold_open on vs the Shorts before 2026-12-12.
- **Clock (2026-12-10, `ticker.yml`)**: cron is unreliable, so a Claude-free ticker run dispatches produce.yml every ~30 min for ~5.7 h and then dispatches the next ticker; produce.yml restarts it when none is active and kicks engage when its last run is 55+ min old (comments answered within ~1 h; health alarms after 4 h without engage). Restart by hand: push `triggers/ticker-now.txt`.
- **Comment watch (owner 2026-12-11: "なんか来たらすぐ返す")**: `comment-watch.yml` (Claude-free, ~5.5 h loop, restarted by produce) checks the channel's newest comments every 2 min while the newest viewer comment is < 3 h old, else every 5 min (`pipeline/comment_watch.py`, 1 quota unit) and dispatches engage only when a thread is new or got a reply. A thread we answered is not answered again unless the viewer writes again (engage: `already`/follow-up). `pipeline/comment_audit.py` = one-off counts incl. held-for-review and FB/IG.
- GitHub Actions `engage.yml` (about hourly via produce) replies to viewer comments rule-based (participant placement) and logs them to `results/comments/`. produce.py also posts a channel question comment; descriptions/hashtags come from `pipeline/metadata.py` (see `ENGAGEMENT.md`).
- **Playlists (2026-12-10, `pipeline/playlists.py`)**: one per format (newest first), "World League" (matchday order)
  and "Full-Length Physics Battles" (every long video, newest first). A video goes in when it is public (produce
  pending chore `playlist`); collect.yml runs `playlists.py sync` (adds missing, fixes order, translated playlist
  titles) within a quota budget. New series name in `metadata.series()` = new playlist automatically; add its
  description to `playlists.DESCRIPTIONS`. Report: `results/playlists.json`.
- **Translated titles/descriptions (2026-12-10, `pipeline/localize.py`)**: every video gets YouTube localizations in
  12 languages (`localize.LANGS`, chosen from by_country_28d + high-RPM EU; revisit from the data every ~10 runs).
  Line-by-line translation with the cheapest Claude model (ANTHROPIC_API_KEY, ~0.1 cent/video, cached in
  `results/translations.json`), sent inside the upload request (no extra quota); collect.yml `localize.py sync`
  re-applies after description edits and backfills. URLs/hashtags/flag lines are never translated. Planner: when
  the data shows views from a new big language, add it to LANGS.
- GitHub Actions `health.yml` (daily, Claude-free, `pipeline/health.py`) opens one GitHub issue (emails the owner) when no post for 26 h, queue < 4, stats collection stalled (token?), repeated produce failures, or (only while the repo is private) Actions minutes projected over 75% of the 2,000-min free quota. It closes itself when OK.
- GitHub Actions `collect.yml` writes `results/latest.json` and `results/daily/<date>.json` every day.
- A scheduled Claude session (the planner, you) runs every 2 days (analysis every run). Keep it efficient: the owner also uses Claude daily.

- **Every video clearly different (owner 2026-12-15, BOTH channels: "毎回何かは違うようにしてな。ちょっと違う動画はいらん。
  違う形式か、条件を変えて結果がおもろくなるか", `pipeline/distinct.py`)**: only what changes the result counts —
  format, twists, ring rule (exits/gravity/spin/speed), sword duel vs free-for-all / growth, lab experiment + stage.
  Colours, countries, n, seed, start style, title, cube vs ball and palette do NOT count. R1: the previous video
  (public, scheduled or queued) has another format (lab: another experiment). R2: no video of that format in the
  last 12 Shorts (lab 18) had the same conditions (a twist set inside another, e.g. VORTEX after GIANT+VORTEX, is
  "the same"). Enforced in `variety.plan_days` + `lab3dgen.top_up` (queue fill), `produce` (gate before rendering:
  `distinct.enforce` re-plans the 2D Short in its slot — same format with a new condition first, else another
  format; league stays league) and audited by `python pipeline/distinct.py [--fix]` (lab:
  `PA_DATA=channels/lab ...`; queued lab items: `python pipeline/lab3dgen.py refit`). A scheduled offender is
  withdrawn (`triggers/withdraw.txt`; lab `triggers/withdraw-lab.txt`, `--drop` = not re-queued). Planner: run the
  audit every run; when a format runs out of conditions (territory_war, clone_clash, ring_escape have none yet;
  lab has ~18 experiment x stage pairs) add real rule/stage knobs or experiments instead of relaxing the rule.
  Exception only by hand: `labels.distinct_ok` = reason.
  **Owner 2026-12-15 ("何が起こってるかわからない", "また来た")**: R3 = the same format is not in the 3 videos before
  (so never the same slot two days running; planners also keep it to 2 per 9 = `format_ok`), R4 = one twist per
  video (stacked pairs are off, CHAOS KICKS retired: `variety.RETIRED`). Every timed twist is telegraphed 0.9 s
  before it fires (icon + closing ring, targets marked; lever `telegraph`). **Owner 2026-12-16 ("何してるかわからん、わからんならなくていい"):
  only effects readable on one silent watch stay** — invisible forces, teleports, random powers and off-screen pushes are
  retired (`engine.RETIRED_TWISTS`; distinct R5 re-plans queued ones, `grand_prix_long.readable_events` swaps them in
  long-form, no warp portals, no small floating pictograms on tokens; PLAYBOOK 32). Marble races rotate 9 course families
  (`marble_race.LAYOUTS` / `variety.MARBLE_LAYOUTS`, spec.layout counts as a condition); owner 2026-12-16 ("毎回単調、同じ仕組み"):
  every family now has moving MACHINES (`MOTOR_KINDS`: wrecking ball, wall pistons, flippers, tilters, sliding floor
  with a running hole; kinematic, ≥80 px clearance from static parts so nothing is crushed) — add new machines there. League slot formats: 6.
  **Effects = things inside the arena that act to the END (owner 2026-12-16 evening, EFFECTS.md, PLAYBOOK 33)**:
  bumpers merge into one MEGA centre bumper as the ring closes (never vanish), SPINNER / ORBIT BUMPERS shrink with the
  ring and spin faster at the end, rocket fires a 4th time at 84 %. Every live twist needs a readability card in
  `pipeline/effects.py` (tests/effects_check.py); review.py prints the effect scoreboard (KEEP/REWORK/RETIRE vs the
  same format without effect). Planner/new-format task: add at least one effect from `effects.BACKLOG` per cycle.
- **New formats on a cadence (owner 2026-12-15: "形式は定期的に増やしてや")**: a Claude scheduled task builds one new
  format every 3 days, alternating 2D / 3D lab (`NEW_FORMATS.md`: procedure + log). New 2D formats are registered in
  `variety.NEW_SIMS` and get the explore slot first until each has 3 Shorts. 2026-12-15: clone_clash, ring_escape.

## Planner run — do all of this, in order
1. Read `FEEDBACK.md` (owner's taste notes — weigh them heavily), `INVENTION.md`, `OWNER_TODO.md`, then `PLAYBOOK.md` (principles — follow them), `SIM_GUIDE.md`, `MARKET_ANALYSIS.md`, `IDEAS.md`, `EXPERIMENTS.md`, `ANALYSIS.md`, `results/latest.json`, recent `videos/*/item.json` + `result.json`, and anything in `queue_rejected/`.
2. Read `ENGAGEMENT.md` and `results/comments/` too. Analyse performance by label (participants, n, rule, hook, length, title style, posting time). Use views, averageViewPercentage, `rates` (likes/comments/subs/shares per 1k views), subscribersGained. Mine viewer comments for requests and turn good ones into queue items. Read `engage/requests.json` (viewer requests the bot logged): turn good ones into "you asked for it" queue items, then mark them `done` and tell the requester via the outbox. Answer every entry in `engage/for_planner.json` (questions the bot could not answer, and `follow-up` conversations where a viewer replied to us): write a short, witty personal reply (one punchline, ~12 words, no explaining; ENGAGEMENT.md "文体") into `engage/outbox.json` ([{"thread": id, "text": ...}]); engage.yml posts it and clears the entry. Also read `by_country_28d` / `by_traffic_source_28d` in results/latest.json: are we reaching US/UK/EU viewers and the Shorts feed? Test one engagement factor at a time (CTA wording, comment prompt, description, hashtags, posting time) via `labels` and update ENGAGEMENT.md with what worked. Don't over-conclude from few videos; say how confident you are.
2b. **Why did it work? (owner 2026-12-08: also the things numbers can't show, and check that it really is the reason)** Follow `ANALYSIS_METHOD.md` (the analysis method itself; end every run with a line in its "方法の見直し" log and research better methods every 3rd run). Run `python pipeline/review.py` (per video: retention at 3 s / at the end, the second where most viewers leave, longest quiet stretch, climax ratio, posting hour, role/twist; group comparisons with a sample-size verdict). For the best and the worst 1–2 recent videos, open `videos/<id>/sheet.jpg` (frames incl. the first 3 s and the ending; render the drop-point second from `result.json` render.spec if needed) and write in ANALYSIS.md a short 考察 per video: (a) what a viewer feels — hook impact in the first second, is it clear who to root for, any dead/confusing moment, does the ending pay off, does the title promise match; (b) the candidate reason; (c) **alternative explanations** you checked — posting hour/day, video age, title wording, traffic source, participants (country vs colour), league or not, plain Shorts-feed luck — and whether the data can tell them apart; (d) confidence (low with n<3 per group) and (e) the next test that changes only that one factor. Only promote a reason to PLAYBOOK after it held in ≥2 tests.
3. Every run: read `research/EXTERNAL.md` + `research/competitor_watch.md` and do ≤3 web searches on this run's main
   question (why X stalled/worked); add rows to EXTERNAL.md. Every 3rd run (or when our numbers jump/drop suddenly), check for YouTube algorithm/policy changes (official blog, Creator Insider, help-center changelogs, recent analyses) and record them in ENGAGEMENT.md/MARKET_ANALYSIS.md. Research what is trending in physics/satisfying simulation Shorts (and long-form) right now (WebSearch); update
   `MARKET_ANALYSIS.md` (Japanese: what you looked at, what you found, and therefore what we make and why) and add
   new formats worth testing to `IDEAS.md`.
4. Update `ANALYSIS.md` (Japanese, newest entry on top, short: what was posted, numbers, what we learned, what we test next) and the learning log / principles in `PLAYBOOK.md` when the evidence supports it.
5. Refill `queue/` (cheap path: `python pipeline/variety.py N` = never-used format x twist items; twists = real rule/stage changes in `sims/engine.py` TWISTS, owner 2026-12-08 "毎回違うネタ") to about 14 items (one week at 2/day, owner's choice) so posting never depends on Claude being
   available. **Consecutive videos must be different formats** (e.g. sword battle → ring survival → marble race →
   ...); grow the number of formats over time (owner: "毎回違うフォーマット"); every item must pass
   `python pipeline/distinct.py` (clearly-different rule above). `pipeline/variants.py` is only a
   Claude-free fallback; replace its items with better, new formats when you can. Every item must differ from the others and from recent videos in rule, participants or question (YouTube inauthentic/repetitive-content policy). Give each a `hypothesis`, full `labels` and a hand-written `meta.first_comment` (short and funny — one joke about that video's rule, ≤110 chars, different wording every time, no spoilers; `tests/reply_style.py`). Owner 2026-12-14: change MANY factors per video (more shots at a hit) and record every one in `labels`; when a Short beats ~1,400 views/24 h, queue a few re-makes of it that each remove one factor to find what made it work. New formats stay arena-style (FEEDBACK 2026-12-14). Titles: unique, short, English, curiosity-driven, no clickbait lies.
4b. **Schedule review every run (owner 2026-12-11: "随時分析、改善")**: `python pipeline/slot_trial.py` + review.py, then judge with our own data (external advice is only a hypothesis): Shorts per day (views per Short vs number per day = cannibalisation; uploadLimitExceeded), posting hour (views/stayed by UTC hour — so far no effect), long-form count and weekday (views and watch hours per long video, Shorts->long funnel), Shorts:long ratio vs YPP progress (8,000 h / 20M Shorts views for new entrants from 2027-02-01). Write one line per factor in ANALYSIS.md (keep/change + confidence); changes that alter the owner's plan (e.g. 5/day, 3 long/week) go to the owner first.
5b. **Daily mix (owner 2026-12-09, replaces 12-08)**: every day = 1 EXPLOIT (a re-make of what performed best so far, chosen from the analysis) + 1 SERIES (one World League matchday) + 1 EXPLORE (something viewers have never seen: a brand-new format, or a never-posted twist/special rule; never a league item). Queue ids per day are `p` exploit (17:47 UTC), `q` series (00:47 UTC, US evening), `r` explore (10:47 UTC) (`labels.role`); `variety.py` follows this (exploit formats from `performance()`, series format rotates and never repeats the previous matchday's). Items not scheduled yet wait in `queue_hold/` (not posted; move them into `queue/` when their turn comes). Never put several brand-new things on one day ("ネタ切れ" — the owner wants a steady trickle). Each run, judge explore results: a format/twist that beat the channel median becomes exploit; a weak one is dropped or reworked. Tune how often twists/special rules appear from the data (labels.twist vs none) and record it in ANALYSIS.md.
6. Invention loop (see `INVENTION.md`): the explore slot needs a steady supply — at least 1 new format or twist family per planner run (3–4 explore days of stock). Run `python pipeline/ideagen.py 12`, add your own ideas (also completely new kinds of video, not only variations), score them, and prototype the best one every run (new twists go in `sims/engine.py` TWISTS + `variety.py` TWIST_TEXT); keep ~1/3 of the queue explore; update the format portfolio. New formats: build them on `sims/engine.py` following `SIM_GUIDE.md` (any 2D-physics idea: courses, scrolling
   worlds, weapons, joints, rules). Modules expose `prepare(spec)`, `render(spec, out_path)` and `sanity(spec)`;
   sanity must run `WorldMonitor` (tunneling, leaving the world, explosions, stuck, no finish, leader off-camera) and `engine.pacing` + `engine.climax` (no boring stretch: ≤6 s between highlights; the last 30% must be the most intense part with a final-stage mechanic; see SIM_GUIDE "Pacing rule" / "Climax rule").
   Render locally, look at the contact sheet and extra frames (first 3 s especially), fix problems, iterate until it
   is genuinely good, then queue. Keep PLAYBOOK principles: hook in the first 3 s, trackable participants, constant escalation, visible ending, fast pace, satisfying sound, nothing meaningless or physically implausible.
7. Run `python tests/physics_sanity.py` and render-check at least one new item. Then commit and push to `main`.
   (Posting happens automatically via produce.yml; a manual post: push a change to `triggers/produce-now.txt`.)
7b. **Shorts "related video" (Studio only; rule v2 owner 2026-12-15, `pipeline/related.py` docstring)**: done by its
   OWN scheduled Claude task "Physics Arena 関連動画（Studio）" (every 6 h, exits at once when `related.py json` is empty or
   no Chrome is connected) in its own Chrome tab group, NOT inside planner/owner sessions (owner 2026-12-15: keep it
   apart from when they use the PC). Planner: only check `python pipeline/related.py` (backlog) and
   `related.py report` (A/B) and note them in ANALYSIS.md. Rule v2: league MD N -> MD N-1; fresh Shorts (scheduled
   or < 72 h) -> a long containing their format, A/B "new" (newest) vs "proven" (best-holding long), arm by crc32(id);
   old Shorts are left alone unless still getting views (a link changed after the feed life is never seen: 2nd long
   got 6 views from 18 re-pointed old Shorts, 2026-12-13..15). `collect.py` stores RELATED_VIDEO views per source
   Short (`latest.json related_in`); `related.py mark <id> <target>` records arm + time.
   Fast path in Studio: load one Studio page, define a helper that opens each /video/<id>/edit in a same-origin iframe;
   there click `#linked-video-editor-link ytcp-dropdown-trigger`, the `ytcp-entity-card` whose text has the target
   title, then `ytcp-button#save` (done when it becomes disabled). Only public/unlisted targets appear in the picker
   (WAIT); scheduled Shorts themselves can be edited.
   **Long-form end screen (owner 2026-12-10)**: every long-form gets the template "1 video + subscribe" (video =
   "best for viewer", last 20 s): `#endscreen-editor-link ytcp-dropdown-trigger` → first template → `ytcp-button#save-button`;
   record `"endscreen": true` in result.json. Shorts have no end screens.
   If the extension is not connected, say so in the final message (the description/first comment links still work).
8. Usage budget: the owner also uses Claude for coursework, so be economical. Do the analysis and queue refill every
   run; do heavy work (web research, new sims) only when it is likely to pay off, and prefer improving existing sims.
   Look at frames only for new or changed sims (render one locally and check a contact sheet), not every video.

## Standing priorities (owner-approved 2026-12-07)
- **Long-form early**: as soon as 10 Shorts are posted, build and queue the first 16:9 long-form (8–15 min tournament / "every country battles"; must contain newly simulated scenes, not just re-cut Shorts).
- **Visual quality on par with top channels**: each run, compare our latest frames with what top physics-battle channels do (effects, sound, win moment, trails, impact flashes, slow motion) and improve one thing in an existing sim.
- **Kill/pivot rule**: after 30 posted Shorts, if average views < 1,000, change the format family substantially (record the decision in ANALYSIS.md). Re-evaluate every 30 videos.
- **League series (owner-approved 2026-12-07)** — main lever for subscribers (first 3 Shorts: ~3,250 views, ~0 subs).
  A recurring "Physics Arena World League": a fixed roster of ~12–16 mostly target-market countries; each league
  Short is one matchday in any format (sword, ring, marble race… keep formats rotating), awards points
  (e.g. 10/6/4/2…), and shows the standings table for ~1.5 s at the end with movers highlighted, plus "Matchday N"
  in the hook (small line under the matchup; titles "<matchup> · Matchday {md}", 2026-12-09). Standings persist in `league/standings.json` (updated by produce.py from result.json), are listed in
  the description, and the end CTA says why to subscribe ("subscribe to see who tops the table"). Season = ~20
  matchdays → a long-form "season finale / full season recap" with new scenes. Mix: about half of Shorts are league
  matchdays, the rest stand-alone. Measure subs_per_1k league vs. stand-alone (`labels.league`).
  **Series consistency (owner 2026-12-09: "辻褄が合うように")**: standings are rebuilt from what viewers saw (every
  uploaded league video's `result.json` render.league, `league.replay()` + `league.check()`); `league/standings.json`
  is only a copy (produce.yml commits it). One matchday per day in the `q` slot → 20-matchday season ≈ 20 days, then
  the long-form season finale. A wrong scheduled (not yet public) upload is fixed with `triggers/withdraw.txt`
  (ops-withdraw.yml → `pipeline/withdraw.py`: keeps the old upload private, re-renders into the same slot). Never push `triggers/produce-now.txt` to redo it (a manual trigger posts at once; MD5 went out before MD4 on 2026-12-10); produce also holds any matchday until 30 min after the previous one is public (`produce.not_before_matchday`).
  Navigation: each matchday's description links the previous one + the league playlist; when it goes public,
  `link_next` adds "⏭ Next" to the previous one. **Season decision (owner 2026-12-09: run it at least to a
  compilation, then cut what doesn't work)**: at Matchday 8, compare series (`labels.role=series`) with the other
  Shorts of the same days: if median views < 80% of theirs AND subs_per_1k not higher → end season 1 at Matchday 10
  and make the finale long-form from it; otherwise run to 20. Either way, then decide by the numbers whether a
  season 2 runs (maybe in a different form). Comebacks must follow one fair rule for every country, shown on screen.
  **Built 2026-12-07** (`pipeline/league.py`): queue a league item with `spec.league: true` + `n`, no countries, and
  `{md}` in the title; produce.py picks the countries (fewest matches first) from the 12-country ROSTER, injects
  MATCHDAY N, appends a 2.2 s animated standings card, and saves standings only after a successful upload.
- **Owner tasks** go in `OWNER_TODO.md` (step-by-step, Japanese) and in the final message; do everything else yourself.

## Troubleshooting (no browser needed)
- GitHub Actions runs/logs are readable through the session proxy without auth:
  `curl -s https://api.github.com/repos/t-shi0903/physics-arena/actions/runs?per_page=5`, then
  `.../actions/runs/<id>/jobs` and `.../actions/jobs/<job_id>/logs`.
- If a run posted but failed to commit, record it in `videos/<id>/result.json` manually (produce.py also skips
  re-uploading a title that already exists on the channel).

## Hard rules
- No copyrighted music, characters, logos or footage. Sounds are synthesized in code.
- No real people, no political/war/disaster framing, no country-mocking. Flags must be drawn accurately (`sims/flags.py`).
- **Flag respect rule (owner 2026-12-10: "国旗はどこの国やとしても侮辱にならないような演出に")** — applies to every
  format, twist, thumbnail, long-form and text:
  - A flag is always shown **upright and whole**: never rotated/upside down, cut, cracked, burnt, melted, squashed,
    stretched, stomped, crossed out or shattered. `engine.disc()` keeps the flag upright (spin = a marker on the rim).
  - Eliminations act on the **token, not the flag**: neutral sparks (`engine.KO_SPARKS`) and the whole disc drifting
    away/fading (`FX.knockout`) or falling out; an eliminated flag is dimmed or ringed, never marked with an X. Flag
    colours as particles only for the winner's confetti (celebration). Bombs/lasers/lava hit the ball, never "the country".
  - **Sensitive pairs never meet in one video** (`flags.SENSITIVE`, e.g. RU/UA, IL/PS, IN/PK, CN/TW, KR/KP, AM/AZ,
    GR/TR, AR/GB): `flags.conflicts()` / `variety.similar()` / the produce gate / the comment-entry loop / the league
    roster all use `flags.AVOID`. Add a pair before adding a new flag that has one. No flags with religious script
    (e.g. SA, AF, IR, IQ) and no disputed or partially recognised flags.
  - Text: no war/conquest framing between countries ("territory war", "invade", "conquer", "blown up"), no mocking a
    nationality in titles, hooks, first comments or replies; banter about a country's luck is fine, about its people
    is not. engage.py skips political/war comments (no reply). `tests/flag_respect.py` checks the code rules.
  - Changing on-screen rules: bump `produce.RENDER_RULES` so cached renders are made again.
- **4 Shorts/day trial 2026-12-11..17 (owner chose on the schedule card 2026-12-11, `pipeline/slot_trial.py`)**: a 4th slot 05:47 UTC with exploit items lettered `s` (`labels.trial`), MAX_UPLOADS_24H 6. It stops by itself on uploadLimitExceeded or when the median views of trial-period Shorts (>=24 h old, n>=5) fall below 1,000, and at the end date; then queued `s` items go to queue_hold/. Planner at/after 12-17: compare views per Short (trial vs 3/day days), subs/day, total views/day; to keep 4/day extend `TRIAL["until"]` (record why in ANALYSIS.md). Basis (ANALYSIS 2026-12-11): every Short stopped at ~1,000-1,400 views whatever the hour (YouTube: no time-of-day optimisation), and 2->3/day did not lower views per Short.
- Posting frequency: owner 2026-12-08 wants as many as is safe: 3 Shorts/day from 2026-12-09 + long weekly. Since the repo went public (2026-12-09) Actions minutes are no longer a limit. Going to 4+/day needs: no uploadLimitExceeded for a week and views per Short not falling (cannibalisation). YouTube publishes no new-channel frequency cap; the real limits are the channel's daily upload ceiling and the inauthentic/repetitive-content monetization policy (keep every video different).
- Never commit secrets. Never change repository settings or secrets.
- **The repo is public (owner 2026-12-09, for unlimited free Actions minutes)**: never commit the owner's name, personal
  e-mail, phone, school, account logins or anything else personal (refer to them only as "the owner"); keep
  per-person notes in Claude's private project memory instead. Workflows: no `pull_request_target`/`issue_comment`/
  `pull_request` triggers that touch secrets; pass `workflow_dispatch` inputs through `env:`, never `${{ }}` inside `run:`;
  never print tokens or API responses that echo them.
- Deleting videos or posts requires the owner's explicit OK.
