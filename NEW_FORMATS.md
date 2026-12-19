# New formats — cadence, procedure, log

Owner 2026-12-15: "最近新しい形式出て無くない？" / "形式は定期的に増やしてや". Twists alone were not enough: the feed's
test audience swipes a look it has just seen (format fatigue, early.py 2026-12-15). So the machine must keep adding
whole new formats, on both channels.

## Cadence
- A Claude scheduled task "Physics Arena 新形式づくり（3日ごと）" builds ONE new format every 3 days and alternates
  channels: 2D (this channel, `sims/<name>.py`) -> 3D lab (`channels/lab`, a new experiment/obstacle/shape family in
  `sims/lab3d*.py` + `pipeline/lab3dgen.py`) -> 2D -> ... Look at the last line of the log below to see whose turn it is.
- The planner run (every 2 days) still owes "1 new format or twist family"; the scheduled task is the floor, not the cap.
- `pipeline/variety.py` NEW_SIMS gives every new 2D format the explore slot (`r`) first until it has NEW_TRIES (3)
  Shorts; then `performance()` decides whether it becomes an exploit format. Register a new 2D format there.

## Next candidates (from competitor research, research/COMPETITORS.md — take the top one that fits the channel)
-1. ~~2D **material dig war "PICK A BLOCK"**~~ -> built 2026-12-19 as `block_war`. Was: (seen 2026-12-19: CornerClub, owner pick "このチャンネルいいかんじ"; their
   pixel-material reels 7.5k / 11k = 2-4x their other formats): 4 teams = materials (GOLD / STONE / WOOD / IRON …,
   our own pixel tiles, no Minecraft look or assets), each owns a quadrant of a breakable tile grid; each team's token
   swings a tool and breaks enemy tiles, which become its own (territory_war-style live %); damage numbers pop on hits;
   comeback = the smallest team's tool grows (visible size), last 30 % the grid shrinks / tools speed up. Frame 1:
   "PICK A BLOCK" + the 4 materials = a prediction and a comment reason (qhook-compatible). Knobs for distinct.py:
   material set, tool (pickaxe / hammer / drill), grid shape. Can also run with country teams for the league.
5. 2D **weapon quadrants "WHO SURVIVES?"** (CornerClub 2.8-3.6k): 4 fighters with different weapons (range / sweep /
   heavy / fast), HP bars + damage numbers, each fighter's background quadrant scales with its HP. Try first as a
   sword_battle knob (mixed weapons) before a new module.
1. ~~2D **rule duel**~~ -> built 2026-12-16 as `law_duel` (GROW / SPLIT / BUILD). Was: (seen: Boinkverse "Grow vs Split", 2026-12-16): each team follows a different growth law
   (grows on wall hit / splits in two / speeds up / eats / magnet), race to fill X % of the circle; the slow-starting
   exponential law overtakes late = built-in reversal. Live % bar per team with a goal tick. Knobs for distinct.py:
   which pair of laws, goal %, arena shape. Our own look and rules, not their video.
0. ~~2D **floor dive**~~ -> built 2026-12-17 as `floor_dive`. Was: (seen 2026-12-17: Ball Battle "1 Ball Falls Through 100 Glass Floors, Power ×2" = 113x its
   median, 774k views/day; same channel's x10 version 28x): one shared shaft of stacked glass floors, 4-6 country
   balls; breaking a floor doubles THAT ball's power (one big number on each ball), deeper floors are thicker
   (HP x2 too) so everyone stalls on the last ones; a ball that falls through someone else's hole gets no bonus
   (= the breaker leads, followers catch up only by breaking the next one first). First to the bottom wins.
   Knobs for distinct.py: multiplier (x2 / x10), floor count, floor material (glass / ice / brick). Breaking glass =
   the "something breaks" pull (EXTERNAL 2026-12-16b), number on screen = readable silently. Our look and rules.
2. 2D **twin course duel** (seen: First Ball Out "Straight vs Zigzag Funnel: Which Empties First?"): two marble
   courses side by side, same balls, which empties/finishes first; knobs = the two course families + machines.
4. 3D **side-count sweep** (seen 2026-12-17: StoryOfLegends "Can a spinning square cut through tungsten?" 46x,
   "When does a hexagon become a saw?" 4.7x; SimOrbit "When Does a Triangle Become a Wheel? 3 to 360 Sides" 6x,
   "Cube … Wheel" 10x): the variable is the number of sides (3 -> 360) instead of %, e.g. a spinning polygon
   pressed into a jelly block / rolled down the ramp; punchline step = a 3-sided "saw" that shreds. Title
   "When does a triangle become a wheel?". Must pass lab3d MIN_DEFORM contrast (tumbles vs rolls vs cuts).
3. 3D **doubling** experiment (seen: Bounce Arena / Ball Battle): every bounce/hit doubles (or x10) a number shown
   big on screen; "guess the last one".

## Procedure for one new 2D format (keep it to one session)
1. Read FEEDBACK.md, PLAYBOOK "動画づくりの本質", research/2026-12-14_shorts_success_patterns.md and the log below
   (never repeat a mechanic). **Outside info (owner 2026-12-15)**: read research/EXTERNAL.md and
   research/competitor_watch.md + research/competitor_channels.md (what breaks out in our niches in the last 14 days) and do ≤3 web searches for
   current hits of that channel's genre; build on a proven pull (e.g. 1v1 + escalating number, scale/count, a
   striking container) with our own original mechanic, never a copy. Add a row to EXTERNAL.md. Prefer: one question answerable in one line, a number/state that visibly moves on every
   collision, 1v1 or a small field, built-in comeback shown by a mark (not words), a final-stage squeeze. Original
   mechanics only (no recreation of an existing game), flag respect rule.
2. Build `sims/<name>.py` on engine.py (prepare/sanity/render; WorldMonitor + engine.pacing + engine.climax;
   engine.moment() highlights for the cold open; E.cta at the end; `ranking` + `places_visible`/`decided_t`:
   every place decided on screen, a race runs until all places are decided — SIM_GUIDE "Ranking + ending rule",
   checked by pipeline/endcheck.py). Copy the structure of sims/clone_clash.py or sims/ring_escape.py.
3. Tune with simulate() over ~12 seeds (pacing_ok in most, lead changes >= 2, 12-17 s battle). Render one, look at
   the contact sheet and 6+ extracted frames (start, middle, end). Fix what looks odd. Run the produce gate + cold
   open on it (see the 2026-12-15 thread: prepare -> render -> produce.gate -> coldopen.apply).
4. Register: variety.NEW_SIMS (titles, jokes, tags), metadata.FORMAT (+ playlists.DESCRIPTIONS for its series),
   thumbs.SIM_HOOK. Queue 1-2 items into explore slots that are not uploaded yet (move the replaced item to
   queue_hold/<id>-<sim>). Copy the sample to /mnt/project-files/previews/<date>/ when running in the project.
5. Log it below, commit, pull --rebase, push to main.

## Procedure for one new 3D lab format
Same idea on the lab channel: a new experiment (parameter swept 0 % -> 100 %), a new obstacle or a new body shape in
`sims/lab3d_phys.py` / `sims/lab3d_blend.py` / `pipeline/lab3dgen.py` (EXPS / OBST / SHAPE + auto_entry). Render a
short local test (low spp is fine), look at frames, then let lab3dgen top_up queue it. Log it below.
**Punchline (owner 2026-12-19)**: give the new experiment its own last-step outcome in `sims/lab3d_burst.FINALE` that
fits what THIS variable does when pushed too far (melt / sag / flatten / burst / exit, or a new kind), with a stage
override (`by_stage`) where the stage makes another outcome natural. Not an explosion by default. `tests/lab3d_finale_check.py`.
Then run `python pipeline/lab3dgen.py screen <exp> <obstacle>` and add every FLAT combo to `BAD` (owner 2026-12-15:
every step must look clearly different; top_up also skips flat combos, but screening keeps produce-lab fast).

## Log (newest last)
| date | channel | format | idea in one line | first queued |
|---|---|---|---|---|
| 2026-12-07..10 | 2D | sword_battle, shrinking_arena, marble_race, territory_war, bomb_tag | starting set | - |
| 2026-12-14 | 3D | lab3d softness/bounce/gravity | 0 % vs 100 % sweeps | lab queue |
| 2026-12-15 | 2D | clone_clash | 1v1: every wall bounce clones, enemies pop 1-for-1, underdog clones x2, squeeze | 2026-12-19r |
| 2026-12-15 | 2D | ring_escape | 4-6 balls break numbered bricks of 3 spinning rings; behind = faster; first out wins | 2026-12-18r |
| 2026-12-15 | 3D | lab3d stages blade / gap / balls + exp height | knife edge, tiny gap, steel-ball carpet, drop height (14 of 30 new combos pass the contrast screen) | lab queue (top_up, new stages first) |
| 2026-12-16 | 2D | law_duel | 2 teams, 2 different growth laws (GROW bigger / SPLIT new ball / BUILD brick that stays) per bounce, first to fill 28 % of the arena; behind = BOOST (law x3, chevron mark), TURBO at 60 %; knobs = law pair (3), goal | 2026-12-21r (marble tiny -> queue_hold) |
| 2026-12-17 | 3D | lab3d exp spin + stages edge / posts / cup | spin (0 -> 5000 RPM, a spinning jelly flattens, wobbles and lands skidding; finale flies apart), table edge (drapes / slides off, end wall keeps it in shot), four posts, tiny cup; dropped nearly flat (tilt x0.15) and dead centre on posts/cup. 9 of 46 new combos pass (8 distinct exp x stage pairs); a press-force sweep was tried and dropped (2 kg vs 300 kg too alike) | lab queue (top_up) |
| 2026-12-17 | 3D | lab3d exp **size** (4 cm -> 40 cm, punchline 1 m) | same jelly, same stage, only the size changes: seen in the first frame (owner's 12-17 benchmark: start condition readable at a glance); on stages with holes the outcome changes in kind (4 cm drops through the grate / the gap, 7-15 cm wedges, 28-40 cm sits and sags = square-cube law), 1 m giant cannot hold its own weight -> SPLAT (camera + floor + lights scale up with the body, `lab3d.scene_json` zoom). Passes: grid, balls, gap, edge (full sanity OK); spikes/pins/blade/pole (small cube bounces off the set) and cup/posts (big one tips off) -> BAD. New: `lab3d.size_of`, `value_text` ("1 m"), `outcome_differs` (SIZE: MIN_DEFORM passes when first/last end at different heights), tune_values fix (3rd middle could equal the max -> two identical last steps) | lab 2026-12-19l07..l13 (size / gravity alternating) |
| 2026-12-17 | 3D | lab3d exp **sides** + stage **ramp** | "when does a triangle become a wheel?" (competitor pattern): the same hard polygon prism wheel (12 cm, flat face down) dropped onto the top of a 12° wedge ramp with a curb on the floor. Real rigid physics (a polygon tips only past 180/N degrees, every corner hit costs energy): 3-4 sides stay at the top, 6 rolls down and stops at the curb, 24 bangs into the curb and bounces back, punchline 360 sides (no corner hits) clears the curb and leaves the shot (BYE!). Shape readable in the first frame. New: `lab3d_phys.prism_mesh`, tilted boxes (`ry`, MuJoCo/SDF/Blender), sharp-body render (no smoothing, bevel), matte material for big furniture, `exit_info(axis=0)`. stairs: flat (0.46) -> BAD. Next: more SIDES stages (bumpy ramp, a gap to jump) so it can recur within the 18-video window | lab 2026-12-19l09 (l09-l16 moved to l10-l17) |
| 2026-12-17 | 2D | floor_dive | glass tower of 6-10 floors split into numbered panes; every hit takes the ball's POWER off its pane, the ball that breaks a pane gets power x2 (or x10, number on a pill above it) and drops, others on it drop without bonus; deep glass HP grows like power so the pack catches the stalled leader and the LAST hit steals the doubling; gold bottom floor, first out wins. Knobs (distinct): mult 2/10 x floors 6/8/10 (`variety.FLOOR_CONDS`); league-ready (LEAGUE_EXTRA). Rejected first try: HP x2.7 per floor = 30+ s stalls | 2026-12-22r (bomb_tag giant -> queue_hold) |
| 2026-12-19 | 2D | block_war "PICK A BLOCK" | 4 material teams (GOLD/DIAMOND/WOOD/STONE…, own pixel tiles) own the 4 quarters of a block grid; each cube swings a pickaxe, 2 hits break an enemy block and it becomes yours (a broken block lets the cube dig on = tunnels); damage numbers pop; LAST place gets a gold pick (x2 = one-hit, gold rim + ring when it changes hands); finale at 66 %: MEGA PICK (all x1.5, last x3) or QUAKE (outer rings crumble to bedrock); most blocks at the buzzer wins. Knobs (distinct): final mega/quake x grid 20/14 (`variety.BLOCK_CONDS`). From CornerClub (owner pick) | 2026-12-23r (law_duel -> queue_hold) |
