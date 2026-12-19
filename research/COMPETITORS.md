# Competitor research — always on (owner 2026-12-16)

Owner 2026-12-16: "@boinkverse このチャンネル同じようなことしようとしてるから定期的にチェックしていいとこパクっていったらいいかも。
他にも競合調査は常にしていきたい". Borrow IDEAS (mechanic, question, title shape, pacing, HUD), never assets, music,
characters or a 1:1 copy of one of their videos. Everything we take must still pass our own rules (readable at a
glance, words only for outcomes, one twist, every video clearly different, flag respect, fast with comebacks).

## The machine
| what | how often | output |
|---|---|---|
| tracked channels (research/competitors.json, ~18) | daily, 07 UTC quota window, ~25 units (`pipeline/competitors.py run`, ops-niche-scan.yml) | `research/competitor_channels.md` (NEW OUTLIERS = ≥3x the channel's own median) |
| search breakouts per niche (6 queries) | weekly, ~620 units (`niche_scan.py watch`) | `research/competitor_watch.md` |
| Claude task "Physics Arena 競合チェック" | twice a week (Mon + Thu) | rows in research/EXTERNAL.md, entries in the backlog below, levers/format ideas; new channels added to competitors.json |

## Procedure for the Claude task (keep it ≤ ~30 min)
1. `git pull`; read this file, research/competitor_channels.md (NEW OUTLIERS first), research/competitor_watch.md,
   the last ~15 rows of research/EXTERNAL.md and FEEDBACK.md (owner taste wins over competitor practice).
2. Watch the top 3-5 outliers (built-in browser if connected: youtube.com/shorts/<id>; else read titles/lengths only).
   For each: hook in 1 s, the ONE mechanic/question, what makes the reversal, HUD (bars/numbers), length, ending, title
   shape, description CTA. Then ask: why did THIS one beat their median (vs their other uploads)?
3. Check new channels: any channel that shows up twice in competitor_watch.md or is linked from an outlier and does
   2D arena battles / 3D experiments -> add to competitors.json (id + why). Drop dead channels (no upload 30 days).
4. Turn findings into action, ≤3 per run: (a) a backlog line below with status, (b) a lever in `autopilot.LEVERS`
   (on-screen changes only behind an `_ab` label), (c) a format idea at the top of NEW_FORMATS.md "Next candidates"
   (the 3-day new-format tasks build from there), (d) a 3D lab experiment idea. Check against our own data first.
5. One EXTERNAL.md row per claim (source reliability: A = API data). Log one line below. Commit, pull --rebase, push main.

## Backlog of borrowed ideas (newest first)
| date | from | idea (our version) | channel | status |
|---|---|---|---|---|
| 2026-12-19 | CornerClub (owner pick; IG reels: "PICK A BLOCK" pixel material teams 7.5k/11k = their best, "WHO SURVIVES?" 2.8-3.6k, neon maze 2.4-3.6k) | **Material dig war**: 4 material teams (gold/stone/wood/iron… our own pixel look) each own a quadrant of breakable tiles and dig into the others with a tool; tiles change owner, damage numbers; frame-1 "PICK A BLOCK" = prediction + comment | 2D | built 2026-12-19 `block_war`, first Short 2026-12-23r |
| 2026-12-19 | CornerClub "WHO SURVIVES?" | **Weapon quadrants**: 4 fighters, each a different weapon (bow = range, sword, scythe = sweep, axe = heavy), HP bars + floating damage numbers, the background quadrant of each fighter grows/shrinks with its HP | 2D | NEW_FORMATS next candidate #5 (sword_battle knob first) |
| 2026-12-19 | CornerClub | **Neon key/gate maze race**: 4 cubes race a neon maze, a colour gate opens only for its colour / after its key, crown at the goal | 2D marble | idea (marble_race LAYOUTS family) |
| 2026-12-19 | CornerClub | **24/7 live stream** of the fights linked from bio/Shorts (watch hours + live tab). Note: streams > 12 h are not archived, and only public archived VOD watch time counts for YPP -> our version = rendered loops streamed in ≤ 11 h blocks | channel | owner decision (needs an always-on machine) |
| 2026-12-18 | sanbonmatsu lab "Which color escapes first?" x5 (same title daily; 1,066 -> 776) | nothing new to copy for 2D (escape race / league / country battle royale = ours); lesson = same title + same format daily decays -> keeps our distinct rule | 2D | noted, no change |
| 2026-12-18 | sanbonmatsu lab "How to build a parachute that won't kill you" (1,834, their best of 25) | **"build it so it survives"** framing for lab: sweep a design variable (canopy size, boat width, padding) until the payload survives, verdict at the end | 3D lab | idea, low priority (their n=1) |
| 2026-12-17 | Ball Battle "100 Glass Floors, Power ×2" (113x median) | **Floor dive**: shared shaft of glass floors, breaking one doubles that ball's power (big number per ball), deeper floors thicker; first to the bottom | 2D | NEW_FORMATS next candidate #0 |
| 2026-12-17 | StoryOfLegends / SimOrbit 3D ("spinning square vs tungsten" 46x, "triangle -> wheel, 3 to 360 sides" 6x) | **Side-count sweep** 3 -> 360 sides as the variable, "When does a triangle become a wheel/saw?" | 3D lab | NEW_FORMATS next candidate #4 |
| 2026-12-17 | Simmerium "Arctic Marble Race... Pick One!" (74x) | title ends with "Pick One!" (a prediction = reason to watch to the end + comment) | 2D titles | lever `pick_title` (title only, `pick_title_ab`, starts when autopilot needs a lever) |
| 2026-12-16 | Boinkverse "Grow vs Split" | **Rule duel**: two teams, two different growth laws (linear "grows on wall hit" vs exponential "splits in two") race to fill X % of the arena; the exponential side looks hopeless then overtakes = a reversal guaranteed by math, readable without words. Ours: 2-4 laws (grow, split, speed-up, magnet, eat), a live % bar per team with a goal tick, the leader's bar glows | 2D | NEW_FORMATS next candidate #1 |
| 2026-12-16 | Boinkverse | **Live race-to-threshold HUD**: % bars with the goal line on top of the arena, so the state is readable at any second | 2D (territory_war, clone_clash, ring_escape) | idea — check which formats lack a live meter |
| 2026-12-16 | Boinkverse | description "Pick your team in the comments before the end 👇" + end "Did you pick right?" | 2D | we already have "Pick yours before the start!" (metadata v2); end text stays LIKE+SUB only (owner 12-12) — no change |
| 2026-12-16 | First Ball Out / LastBallLeft | **Twin course duel**: two courses side by side, same balls, "Which empties first?" (90k views/day from a 227-sub channel; already copied by another channel) | 2D marble | NEW_FORMATS next candidate #2 |
| 2026-12-16 | Ball Battle / Bounce Arena | **x2 / x10 per event** escalation with one number on screen ("every bounce cuts twice as many strings, guess how many the last one cuts" 1M) | 2D + 3D | candidate: lab experiment "doubling" + 2D clone_clash knob |
| 2026-12-16 | StoryOfLegends / SimOrbit 3D | **"When does X become Y?"** threshold titles (10M / 0.5M) | 3D lab titles | idea — lab_title third arm |
| 2026-12-16 | Bouncelegant | 0% vs 100% **Shape x Shape** (body shape x container) pairs, 142k subs in 9 months | 3D lab | lab already sweeps exp x stage; add body-shape variety |

## Notes per channel
- **Boinkverse** (UCR-ljvpI4V8OqJ2qksGOe3Q, "Things bounce, race & collide 🌀 / made with code + AI"): first upload
  2026-12-16 15:24 UTC "Grow vs Split" (26 s, dark navy flat 2D, one circle arena, two colours, title "GROW vs SPLIT"
  + "First to fill 40% of the circle wins" + two live % bars + one line of live commentary; orange leads 33 % vs 10 %,
  blue's splitting explodes and wins 45 % vs 33 %; end "BLUE WINS! Did you pick right? Comment your team").
  Weak points we already do better: quiet first second (one small ball), no sound design check, no cold open.
  2026-12-17: still 1 upload, 1,137 views at 0.7 d (our 24 h median is ~900-1,200 = same level).
  Worth watching: they will iterate fast in exactly our niche; compare their views per Short with ours weekly.

## Log
| date | what was checked | actions |
|---|---|---|
| 2026-12-16 | Boinkverse (1 video), competitor_watch 12-15, 18 channels listed | tracker built (pipeline/competitors.py), task scheduled, 7 backlog ideas, 2 NEW_FORMATS candidates |
| 2026-12-17 | competitor_channels 12-17 (20 outliers), watch 12-15; no browser (titles/numbers only); 1 web search (thin) | 3 backlog rows: floor dive (2D candidate), side-count sweep (3D candidate), lever pick_title; no channel added/dropped (all 18 uploaded within 4 days; LastBallLeft / 3Ds Marble Show seen once only) |
| 2026-12-19 | CornerClub (owner pick, IG screenshot only: youtube.com blocked in cloud, device offline; API data from the next daily run) | 4 backlog rows, NEW_FORMATS candidate #0 material dig war, added to competitors.json |
| 2026-12-18 | sanbonmatsu lab (owner pick; added to competitors.json, 25 uploads via API, no browser) | 2 backlog rows, EXTERNAL round 2026-12-18 |
