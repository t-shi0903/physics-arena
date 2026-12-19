# Outside information register (owner 2026-12-15: "自分でするのももちろんやけど世の中の情報も調べて参考にしてな")

Every analysis/diagnosis uses our own data AND outside information (YouTube official statements, creator/analytics
guides, competitor channels). Outside claims are **hypotheses**: each row says how reliable the source is, whether
our data agrees, and what we did with it (a lever = an ON/OFF test in `pipeline/autopilot.py LEVERS`, a new format,
or a note for the owner). Newest round on top. Sources ranked: A = YouTube official / our API data on competitors,
B = analytics firms with stated data, C = creator blogs (no data shown, often marketing).

Automatic input: `research/competitor_watch.md` (weekly, `niche_scan.py watch`: what breaks out in the last 14 days
in 2D ball battles and 3D physics experiments). Readers: planner (step 3), autopilot Claude task, new-format task.

## Round 2026-12-19 (thread 2Dと3Dの伸び方の違いを分析; owner OK to act)
| # | Claim / observation | Source (reliability) | Our data | What we did |
|---|---|---|---|---|
| 1 | Shorts are widened by "viewed vs swiped away", watch and satisfaction; likes/comments are minor signals. | YouTube via TechCrunch 2023-08, help center "How YouTube recommendations work" (A) | lab: same likes/1k as 2D (3-8 vs 2-10), 0 viewer comments, yet 24 h ~1,300 vs ~900 and 2/10 got a 2nd push to ~3,000; first hour ~200 vs ~20 views = bigger seed pool for the "0% vs 100%" topic | 2D lever `qhook` (frame-1 outcome question + ~16 s), lab lever `guess` (prediction prompt for comments) |
| 2 | Our own: the 2 lab breakouts were "jelly on nails / on a blade" = a will-it-pierce question readable in frame 1; 2D comments (8) are all rooting ("Sweden always wins"). | own API data (A), n small | — | same two levers; autopilot judges views, report shows comments/likes per arm |

## Round 2026-12-18 (thread sanbonmatsulabの2D動画を参考にする; owner pick)
| # | outside claim | source (rel.) | our data | action |
|---|---|---|---|---|
| 1 | sanbonmatsu lab (created 2026-11-14, 22 subs, 56 uploads, 2/day at 01:07 + 03:37 UTC, fully automated look) moved its 03:37 slot from 3D myth tests to 2D colour races on 12-12: "Escape League race 1/2 Pick your color" (1,032 / 1,004), "Battle Royale #1 Is your country in it?" (1,015), then "Which color escapes first?" 5 days running with the SAME title: 1,045 / 1,066 / 1,028 / 776 / 250 (young). 24 of 25 recent uploads sit at 900-1,100 = the same new-channel floor as ours; only outlier = 3D "How to build a parachute that won't kill you" 1,834. ~0 comments despite "comment a myth" CTA. | API data (A) | our Shorts median ~900-1,200 = same floor; ring_escape/league/country loop already ours | no copy needed: their 2D does not break the floor. Confirms (a) identical repeats decay (1,066 -> 776, our distinct rule), (b) "Pick your color" title = our `pick_title` lever. Watch daily via competitors.json |
| 2 | Their 3D "How to build X that won't kill/sink you" (dummy test + verdict) is their best line (919-1,834) | API data (A), n small | lab has no "useful object" framing yet | lab idea in COMPETITORS backlog (low priority) |

## Round 2026-12-16b (thread 特殊効果を最後まで効かせて増やす)

| # | outside claim | source (rel.) | our data | action |
|---|---|---|---|---|
| 1 | In 2D ball Shorts the container/stage itself is the hook: "Who Will Survive the Hexagon String Battle?", "Ring Conquest", "One Ball, 10 Glass Floors" (264k views/day) — viewers see the setup in frame 1. | research/competitor_watch.md 2026-12-15 (A, API data) | owner: bumpers inside the arena read at once and differentiate (12-16) | stage-object effects first: SPINNER, ORBIT built; effects.BACKLOG |
| 2 | Breaking things is the strongest pull right now (glass floors, "snapped a million lines", shredding shapes). | same (A) + Ballistic Lab top titles | not tested by us | breakable_walls = next effect (effects.BACKLOG #1) |
| 3 | Weapon-ball genre (Earclacks) spread on one readable rule per video; app clones (Spin Striker, Weapon Ball Fight) show the arena-gimmick space is crowded. | knowyourmeme.com weapon-ball-battles-earclacks; App Store listings (C) | - | differentiate by stage objects + flags/league, not by weapons |

## Round 2026-12-16 (thread 2Dの特殊効果をシンプルにする)

| # | outside claim | source (rel.) | our data | action |
|---|---|---|---|---|
| 1 | Breakout 2D ball Shorts right now are ONE rule, stated in the title, visible from frame 1 ("One Ball, 10 Glass Floors: Power 1 → 10B", 9 s, ~264k views/day; "Will the ball escape?" meme genre). | research/competitor_watch.md 2026-12-15 (A, API data); knowyourmeme "Will the Ball Escape" (C) | agrees: twist Shorts median 856 views / 36 % stayed (n=7) vs no twist 1,200 / 48 % (n=24); confounded with the late-12-13 dip, so medium confidence | 10 unreadable twists retired (engine.RETIRED_TWISTS), kept ones enlarged; PLAYBOOK 32 |
| 2 | Creator guides: "too much on screen" raises swipe-away; one focal point per moment. | contentstudio / opus.pro Shorts retention guides (C, no data shown) | owner watched and could not tell which effect did what | small floating pictograms over tokens removed (TURBO/DANGER/spring) |
## Round 2026-12-16 (thread 3Dの違和感と長尺の退屈を直す)

| # | outside claim | source (rel.) | our data | action |
|---|---|---|---|---|
| 1 | MuJoCo's default 3D flex elasticity is Saint Venant-Kirchhoff "for large displacements and small strains"; StVK is known to soften under compression and to have a stable inverted state, so big squashes stay crumpled. MuJoCo 4.1 adds an experimental Stable Neo-Hookean (mjsFlex.elastic3d = 1, API only). | MuJoCo XMLreference + changelog in the pip package (A) | a 0.14 MPa ball stayed 23 % flat on a plain floor (physical 1.4 %); owner: "凹んで戻るのか凹みっぱなしかわからん" | lab3d_mj.ELASTIC3D = 1 (SNH): bodies squash and spring back (checked on renders) |
| 2 | The biggest 3D soft-body Shorts are "object x object / machine" interactions (Bouncelegant "0% vs 100% Sphere x Capsule" 1.5M, "Machine x Torus"; 2F2G "Jelly x Curved Marble Arms"), plus hydraulic-press style crush videos that have been a satisfying staple for years. | competitor_watch 3d_softbody (A), YouTube blog "hydraulic press" culture post (A) | ours = one object dropped on a static bed; owner: "見てて面白みがない" | new moving-machine stage "press" (force-limited plate: hard block stops it, jelly goes flat and pops back), queued first by lab3dgen; next: two soft bodies colliding, rotating arms |

## Round 2026-12-15 (thread 3Dの物理を正確な動きにする)

| # | outside claim | source (rel.) | our data | action |
|---|---|---|---|---|
| 1 | CG that falls at real gravity but has no size cue reads as "floaty / slow motion": viewers judge scale from speed; small things must fall fast (Blender physics ignores unit scale, so a 2 m cube in 9.81 m/s^2 looks like a giant). | Blender issue #61313, blenderartists, fxguide "Downsizing" (B) | agrees: our 2-unit cube took 0.85 s to fall 3.5 units; owner: "ふわふわ / 快適すぎる" | lab3d_mj.SCALE = 0.1 m/unit (20 cm toy, falls ~3x faster) |
| 2 | MuJoCo (DeepMind, free, CPU, pip) has FEM soft bodies (flexcomp, Young's modulus / Poisson) and multi-point rigid contacts; MuJoCo Warp adds GPU. | mujoco.readthedocs changelog 3.x (A) | tested 4.1: soft body OK, BUT flex-vs-geom contacts are per vertex (a spike tip passed through a 3D flex); stiff positive-solref contacts go unstable at e > 0.6 | used MuJoCo with vertex balls of radius ~ spacing (closed skin), restitution from a spring-damper solref; measured clipping 0.44 -> <=0.05 |
| 3 | Top "0% vs 100%" channels render in Blender/Houdini with real soft-body sims (no visible clipping), compilations 4K. | snapchat topic / pcper mirror of the channel descriptions (C) | our legacy solver clipped 10-44 % of the body size on spikes/pins | sanity now rejects clipping > 6 % of the body size (lab3d.sanity "clipping") |

## Round 2026-12-15 (thread 分析に世の中の情報も取り入れる)

| # | outside claim | source (rel.) | our data | action |
|---|---|---|---|---|
| 1 | Shorts are shown to a seed audience; its response (viewed vs swiped, watch) decides whether reach widens or tapers. No ideal length/time/daily quota. | Todd Sherman, Creator Insider 2023-08 via outlierkit (A) | agrees: every Short gets ~1,000 test views in 4-7 h, then stops unless stayed% is high; posting hour shows no effect | none new (basis of early.py) |
| 2 | "Viewed" (chose to view) ~70 %+ needed to be pushed; ~55 % caps at 500-1,200 views. | contentmatch.io (C, no source) | consistent: our stayed 42-53 % and ceiling ~1,000-1,400; stalls at 15-26 % | cold_open A/B (running); keep stayed% as the main metric |
| 3 | Seamless loop (end flows into the start) -> APV > 100 %, the most cited fix for 1-2k stalls. | contentmatch, newmoneymatrix, vidIQ 2026 (C) | agrees: only 7a (108 %) and 9q (129 %) looped and kept 82-89 % to the end; all others drop right after the win | **lever `loop_end`** (pipeline/loopend.py) — starts when a test slot frees |
| 4 | Fix one variable at a time over ~10 Shorts (hook -> pacing -> topic). | newmoneymatrix (C) | = our autopilot method | none |
| 5 | Since 2026-10-01 YouTube reduces reach of re-uploads / unoriginal content. | YouTube Help community via outlierkit (A) | long-form must keep new scenes; Shorts are all new renders | keep "new scenes only" for every long/compilation |
| 6 | Top recent 2D ball-battle hits are 1v1 characters with escalating numbers ("Fibonacci Ball VS EVERYONE", "100 Fibonacci VS Exponential") and short "X VS Y" titles; 1/44 new channels in our multi-flag style grew. | our niche_scan (A) | our multi-flag battles plateau at ~1k; clone_clash (1v1 + growing count) just built | new-format task: 1v1 / 1-vs-many growth mechanics; candidate lever `vs_title` (short "A VS B" titles) |
| 7 | 3D winners: "0% vs 100% softness" + an interesting container (spiral tube), scale/count ("10,000 Grass", "20,000 Cubes vs 1,000 kg Ball", "0 to 1 Billion"), question titles ("What happens at 100% softness?" 34.9M). Many copycat channels now (Softness Lab, BKS Simulation, oopsilab…). | our niche_scan + search (A) | lab early views 2-3x 2D (n=4) | lab_title (question vs pct) supported; new-format task (3D): a count/scale experiment and new containers; differentiate from copycats |
| 8 | Shorts:long mix 25-40 % Shorts by upload count does best for long-form growth; >55 % hurts; set Related Video on every Short. | AIR 18k channels (B, correlational, promotional) | we are ~90 % Shorts; related video already set; long views ~0 | owner decision only (posting plan) — noted, not acted |
| 9 | Shorts related video: YouTube only says "a video that complements the Short" (public/unlisted, own channel); creator guides suggest flood one long, rotate for launches, or A/B split targets for the stickiest long — no published click rates. | YouTube Help 14075157 (A); TubeBuddy blog (C) | 2nd long got 6 views in 68 h from 18 re-pointed OLD Shorts; 1st long got 139 while linked from fresh Shorts | related.py rule v2: link at publish time, league -> previous MD, A/B new vs proven long, old Shorts left alone; measured by collect related_in (2026-12-15) |

## Round 2026-12-16 (thread 競合チャンネルを定期的に調べて取り入れる)

| # | outside claim | source (rel.) | our data | action |
|---|---|---|---|---|
| 1 | A new channel in our exact niche (Boinkverse, code+AI, 2D bounce/race/collide) opened 12-16 with "Grow vs Split": two opposite growth laws (linear vs exponential) give a late reversal by construction; live % bars + goal line make it readable silently. | watched the video (A, n=1, no performance yet) | our comebacks come from twists/devices; clone_clash (1v1 + clones) is the nearest | NEW_FORMATS next candidate #1 "rule duel"; tracked daily |
| 2 | Side-by-side course comparisons ("Straight vs Zigzag Funnel: Which Empties First?") reach 20-90k views/day from channels with <300 subs and are already being copied. | competitor_watch 12-15 (A) | our marble races are one course, many balls | NEW_FORMATS candidate #2 "twin course duel" |
| 3 | One escalating number per event (x2 strings per bounce, power x10 per floor) + "guess" titles -> 0.3-1M views on brand-new channels. | competitor_watch 12-15 (A) | not tried | candidate #3 (3D doubling) + clone_clash knob idea |

| 4 | Web search 2026-12-16 for "grow vs split / linear vs exponential ball simulation" found no other channel doing growth-law duels yet (only maths explainers): the Boinkverse pattern is still fresh in our niche. | web search (C, thin) | none yet | built `law_duel` (3 laws, 3 pairs) and queued 2026-12-21r; judge on the early curve vs median |

## Round 2026-12-17 (competitor check task)

| # | outside claim | source (rel.) | our data | action |
|---|---|---|---|---|
| 1 | "One ball vs N glass floors, power x2 per floor" is the biggest 2D outlier of the week (113x the channel median, 1.26M views in ~1.6 days, 16 s) — the x10 variant from the same channel 28x. Escalating number + breaking material, one question. | competitor_channels 12-17 (A, API numbers; video not watched) | not tried; our 24 h median ~1k | NEW_FORMATS candidate #0 "floor dive" (multi-country race version) |
| 2 | "When does shape X become Y?" (sides 3 -> 360, spinning square vs tungsten) repeats as 3D outliers across 2 channels (4.7x-46x). | competitor_channels 12-17 (A) | lab sweeps only % variables | NEW_FORMATS candidate #4 (3D side-count sweep) |
| 3 | A themed marble race titled "... Pick One!" got 74x its channel median; prediction titles ("guess how many…") recur in outliers. | competitor_channels 12-17 (A, n=1 per channel; theme vs title not separable) | our titles are statements/questions; description already says "Pick yours" | lever `pick_title` (title-only A/B `pick_title_ab`) |
| 4 | Web search for the glass-floors pattern found no write-ups (only generator/tool pages): the trend is visible only in YouTube data so far. | web search (C, thin) | — | none |


## Round 2026-12-17b (planner)

| # | outside claim | source (rel.) | our data | action |
|---|---|---|---|---|
| 1 | Shorts guides (2026) favour 15-30 s; shorter = higher completion. Competitor outliers this week are 9-25 s. | piktochart / opus.pro / metricool guides (C); competitor_channels 12-17 (A) | 12/17r (18 s, KO at 2.9 s) = 3.97x at 2 h, our first >1.5x in 20 | remake 12/22r; record seconds in comparisons |

### Round 2026-12-19 (CornerClub, owner pick)
| # | outside claim | source (rel.) | our data | action |
|---|---|---|---|---|
| 1 | CornerClub reels: material teams "PICK A BLOCK" 7.5k/11k vs weapon fights 2.8-3.6k and maze 2.4-3.6k: themed teams the viewer can pick + a frame-1 pick prompt beat plain colour fights | owner's IG screenshot (B, n=6) | our countries/colours Shorts ~1k floor; qhook test running | NEW_FORMATS candidate -1 material dig war |
| 2 | Only public on-demand watch time counts for YPP; live streams that never become VODs give 0 h (streams > 12 h are not archived) | ppc.land on YouTube's YPP clarification (C, consistent with help center) | no live yet | 24/7 live idea -> stream in ≤ 11 h blocks; owner decision |
