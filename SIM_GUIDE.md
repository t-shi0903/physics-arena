# How to build any physics video idea (for the planner)

Goal: any idea that can be expressed as 2D physics can be built quickly and safely with `sims/engine.py`
(pymunk rigid-body physics + camera + drawing + audio + automatic world checks).

## Building blocks (sims/engine.py)
| Need | Use |
|---|---|
| Participants (colors / accurate country flags) | `participants(spec, rng)`, `World.add_ball(...)`, `disc(...)` to draw |
| Walls, ramps, tracks, funnels | `World.add_segment(a, b, radius)` (static, checked for tunneling) |
| Pins, bumpers | `World.add_peg(center, r, elasticity)` |
| Any shape (boxes, stairs, rotating platforms) | `World.add_poly(verts, pos, dynamic=...)` |
| Moving obstacles | `World.add_spinner(center, length, omega)`, kinematic bodies, `World.motor(...)` |
| Weapons / tools held by participants (sword, spike, shield) | `World.attach(ball, lambda body: pymunk.Segment(body, a, b, r))` |
| Hinges, chains, pendulums, ropes | `World.pivot(...)`, `World.pin(...)` |
| Rules (damage, scoring, elimination, checkpoints, paint territory) | `World.on_contact(type_a, type_b, fn)`, `World.remove_ball(ball)`, your own state |
| World bigger than the screen, courses, scrolling | `Camera.follow(y, dt)`, `Camera.apply(ctx)`; keep the action and the leader visible |
| HUD (roster, minimap, health bars, score, timer) | draw after `ctx.restore()` in screen coordinates; put a dark panel behind text |
| Sound | `Audio.add(t, tone(...))`, `midi(n)`; synthesize only (no copyrighted music) |
| Video | `VideoWriter(path)` (`.write(snapshot_key=t)` to keep frames for review), `.finish(wav)` |
| Quality gate | `WorldMonitor.check(world, camera, leader)` every frame -> `report()` |
| Visual review | `contact_sheet(vw.snapshots, path)` — always look at it before queueing |

Horizontal long-form: create `VideoWriter(path, w=1920, h=1080)` and lay out for 16:9.

## Module contract (what pipeline/produce.py needs)
Each `sims/<name>.py` must expose:
- `prepare(spec) -> spec` — make it deterministic (fix seed and tuned values; store tuning info in `_tuned`).
- `sanity(spec) -> {"ok": bool, ...}` — run the world without rendering through `WorldMonitor`; must fail on tunneling,
  leaving the world, explosions, stuck states, no finish, leader off-camera.
- `render(spec, out_path) -> dict` — must include `duration`; should include `world_check` and `contact_sheet`.

## Quality checklist before queueing (PLAYBOOK principles)
1. First frame already moving; something happens by second 3; a clear question on screen.
2. Every participant trackable (≤ 8–12 visible at once, roster/minimap/labels, distinct colors).
3. Escalation every few seconds (shrinking, speeding, new obstacle, stage change, lead changes).
4. Viewers can tell the end is near (remaining count, finish line visible, final duel).
5. Physically plausible: no teleports, nothing pulled back, no rule that looks like a cheat.
6. Nothing meaningless on screen; text never covered by moving objects; Shorts UI-safe areas (avoid bottom 20%, right 10%).
7. Ending: clear winner + question/comment prompt.
8. Look at the contact sheet AND a few extracted frames (ffmpeg -ss T) at the start, middle and end.

## Ideas this engine can already do
Marble races on scrolling courses · weapon ball battles (sword/spear/shield, health bars) · king of the hill ·
tug of war with chains · territory painting · Plinko/Galton board · pendulum waves and chaos ·
domino chain reactions · tournaments (bracket of 1v1 duels, long-form) · planets/gravity (custom gravity per step) ·
"what if gravity was ..." experiments · satisfying music sync (original melodies from collisions).

## Visual effects (engine.FX) — use in every sim (2026-12-07)
- `fx = E.FX(seed)`; per frame: spawn effects from new physics events → `fx.update(1/FPS)` → `ctx.translate(*fx.offset())` → draw world → `fx.draw(ctx)`.
- Hits: small `burst` + `ring` + light `shake`. Eliminations/KOs: big `burst` in `E.flag_colors(part)`, `ring`, `shake`, `popup("KO!")`. Winner: `confetti` + gold `ring`.
- Slow motion on the decisive moment: keep the physics step size fixed and run fewer steps per video frame (find the moment with a pre-pass), add `E.vignette`. Map event times sim→video for audio.
- Pacing: tune so the first elimination comes ~35% into the battle (not all at the end). Cap growing things (swords) so they never exceed the arena.
- Colour lineups that a title names ("RED vs BLUE") must be set explicitly with `spec.colors`.

## Pacing rule — no boring stretches (mandatory, 2026-12-07 owner)
- `sanity()` must return `engine.pacing(elimination_times, end_t, hit_times)`: `max_quiet` ≤ `E.MAX_QUIET` (6 s between
  eliminations, also hook→first and last→winner) and, for battle formats, `max_no_hit` ≤ `E.MAX_NO_HIT` (2.5 s).
  Failing pacing = `ok: False`. produce.py's gate rejects any sim whose sanity has no `pacing_ok` at all.
- `prepare()` must search seeds/parameters for a variant that passes (and shorten the battle if none does).
  Battle length scales with participants (~5 s per elimination), not a fixed target.
- Formats without eliminations (races, loops, experiments) define their own "events" (overtakes, lead changes,
  milestones) and pass them to `pacing()` the same way.

## No-stall rule (mandatory, 2026-12-10 owner: "詰まって動きない時間が多い")
- No participant may sit still. World-based sims set `w.unjam = E.Unjam("arena", arena=(cx, cy, R))` (ticked in
  `World.step`); sims with their own substep call `unjam.tick(w, alive, exempt=...)` (see marble_race: exempt only
  balls a gate is holding on purpose). Show `(t, "unjam", idx, label)` events with `E.unjam_fx` + `E.unjam_sound` (deliberately low-key).
- Gravity courses: measure `max_slow` (longest stretch with median speed < 200 px/s, must be ≤ 1.2 s) and penalise
  unjams in `prepare()` so the chosen course flows by itself; avoid wedge shapes (gaps < 3 ball diameters).

## Framing rule (mandatory, 2026-12-10 owner: league MD1 "真ん中ズレて全体が見えへん")
- Every `ctx.save()` has its `ctx.restore()` in the same frame; camera `apply()` functions never save themselves
  (the caller wraps them). `VideoWriter.write()` counts frames that end with a leftover transform
  (`engine.LAST_FRAMING_ERRORS`, reset to identity so it cannot drift) and `produce.gate()` rejects such a render.
  Cause found: marble_race's Cam.apply saved a 2nd time, so every frame kept its shake offset -> sideways drift.

## Stage design rule (2026-12-10 owner: "ステージ自体に工夫", "ステージ毎回違う・新しいシステム")
- Stalls are prevented by the shape first, Unjam is only the safety net: fillet every ramp/wall corner
  (`marble_race.corner_fillet`), throats wider than 2 balls (gate 4.6 r), prefer surfaces that move (belts).
- Courses are drawn per race from `STAGE_POOL` (pins, ramps, spinners, belts, portals, springs; spec `stages` to
  force a list) with at least one of the new systems, and a colour theme (`THEMES`, spec `theme`). The render
  result records `sections` and `theme` so the planner can compare them.

## Twist legibility rule (2026-12-10 owner: "ギミックが一回見ただけじゃわからん")
- Every twist needs, WITHOUT words (owner: global audience, "文字じゃなく視覚的に"): a pictogram in
  `E.draw_icon` (shown big as the banner via `twist_fx`, and as the "active twist" badge), a drawing of the force
  while it acts (field lines, streaks, rings), and its own sound. Add all of them when adding a twist.

## Climax rule — the ending must be the highlight (mandatory, 2026-12-07 owner)
- The last 30% of every battle must be at least `E.CLIMAX_RATIO` (1.2x) as eventful as the rest, measured with
  `engine.climax(event_times, end_t, weights=1/alive)` inside `sanity()` (part of `pacing_ok`).
- Build an explicit final-stage mechanic into every format, e.g. the arena wall closes in (real collision geometry),
  survivors speed up/grow, exits spin faster — plus a visible/audible signal ("SUDDEN DEATH!", pulsing red rim,
  heartbeat). Never let the end be "two small dots drifting in a big empty space".
- After the winner: celebration + CTA, hold ~2 s, then end (no long static tail).

## Ranking + ending rule (mandatory, owner 2026-12-18: "初めて脱落で終わってる。順位とかわからんのに順位表が動いてる")
- Every place the video ranks must be decided ON SCREEN: an elimination, a finish/escape into a numbered slot
  (`engine.finish_slots`, see floor_dive / ring_escape), or a live order with numbers (territory %, marble roster).
  Never rank by an invisible value (depth, distance, hidden HP) at the moment the video stops.
- "First one out wins" races go on after the winner: a final-stage device (floor_dive: the tower collapses; ring_escape:
  the rings crumble) brings the others out one by one within ~2-4 s; the video ends when all but one are out.
- `render()` returns `places_visible` (places from 1st down a viewer saw decided; the one left inside = LAST counts),
  `decided_t` (the moment the last place was decided) and `place_times`. `pipeline/endcheck.py` (in produce.gate)
  rejects: places_visible < scoring league places (stand-alone: < 3), a sim that reports nothing, > 5 s of video
  after decided_t or < 0.8 s (cut off). Audit posted videos: `python pipeline/endcheck.py`.

## League-ready output (2026-12-07)
- `render()` should return `ranking` (all participant names, 1st first) so produce.py/league code can award points,
  and accept `spec["matchday"]` (shows "MATCHDAY N" in the hook and the league CTA). territory_war and bomb_tag do.
- Pitfall: moving pymunk static segments (`unsafe_set_endpoints` + `reindex_static`) can keep stale contacts and let
  balls slip through. For a shrinking round wall, enforce the circle yourself every substep (see `bomb_tag.wall`).
- Owner feedback (2026-12-07, marble race): too slow, no comebacks, boring → default to fast speeds, a built-in
  comeback mechanic, and loud moments (ESCAPES!, CLOSE CALL!, NEW LEADER!) that never overlap on screen.
## Long-form (16:9) — `sims/tournament_long.py` (2026-12-07)
Queue item with `"format": "long"` and `"sim": "tournament_long"` (gate: 480–1500 s). A knockout bracket of
countries (`n` 16 → ~10 min; 8 → ~5 min, too short alone). Every match is **simulated fresh** by the existing game sims
(`games`: sword_battle / marble_race), rendered vertically, cropped (`CROP`) and placed between side panels
(round, series score pips, "STILL IN" flags). Animated cards: intro (flags fill the bracket = hook in 3 s), match card
(winner flies to the next slot), score card between games, champion card (confetti + comment question).
Every match is best-of-3 (`best_of`) so any match can turn around; a "COMEBACK!" card fires when the loser of game 1 levels it.
Tempo (owner 2026-12-07: "slow = boring"): games play at `SPEED` (sword 1.2x, race 1.6x, pitch-preserving), cards 1.2–1.8 s.
render() returns `chapters` (→ description timestamps via metadata.long_description) and `thumbnail` (→ produce.py
uploads it with youtube.set_thumbnail). Render time ≈ 3× video length (~35–40 min for 16 countries on 4 cores; produce.yml allows 150).
To add a game type: it must accept `countries:[a,b], n:2`, return `winner` (country name) and have `sanity()`;
add it to `GAME_NAME` (and `CROP` if only part of the vertical frame matters). A crashing game is replayed as a sword duel.
Next steps: more game types (tug of war, king of the hill), native 16:9 arenas, group stage, 32-country edition.

## Flag respect rule (owner 2026-12-10, CLAUDE.md Hard rules)
Draw participants with `engine.disc()` (flag always upright; spin shown by a rim marker). Eliminate with
`fx.knockout(part, x, y, r, vx, vy)` (neutral sparks + the whole disc drifting away and fading), dim or ring an
eliminated flag in rosters, never put an X, crack, burn or flag-coloured debris on it. Pick participants with
`flags.pick_distinct` / check `flags.conflicts` (look-alike + sensitive pairs). `python tests/flag_respect.py`.
