# Special effects (twists) — how we invent, test and judge them

Owner 2026-12-16: "障害物が中にあるのは分かりやすいし、それだけで差別化。その良さを他の効果でも … 基本的には最後まで通して
同じような特殊効果がある方がいい … 新しいのをどんどん考えながら試しながら、いい特殊効果を作れるように".

## What a good effect is (PLAYBOOK 32 + 33)
1. **A thing on screen** (an obstacle, a different ball) or cause and effect on ONE token (the last marble catches fire
   and shoots). Invisible forces, teleports, random powers, pushes from off-screen are retired (engine.RETIRED_TWISTS).
2. **Readable muted, first watch**: a first-time viewer can say in one line what is different. No words or small
   floating icons needed (the start banner pictogram is enough).
3. **Acts to the end**: it never just vanishes when the arena closes; ideally it gets stronger in the last 30 %
   (bumpers merge into a MEGA bumper, spinner/orbit spin faster as the ring closes, a final rocket at 84 %).
4. One effect per video (distinct R4); the effect is a condition that changes the result (distinct R2).

## Loop (every new-format task / planner run that adds an effect)
1. Pick from `pipeline/effects.py BACKLOG` (or a new idea; check research/competitor_watch.md for what pulls now —
   2026-12-15: breaking things, striking containers). Write its CARD in `effects.CARDS` first: seen / says / end.
   If you cannot write `says` in a few plain words, do not build it.
2. Build it in `sims/engine.py` TWISTS + `apply_twists` (physics must be real: pymunk static/kinematic shapes; follow
   the closing ring in `_stage_follow_ring`), a pictogram in `draw_icon`, drawing in `draw_twists`. Register it in
   `pipeline/variety.py` FORMATS + TWIST_TEXT (and long-form stage lists in longgen.py / grand_prix_long.SAFE_STAGES).
3. Check: sanity over ~6 seeds for each format it joins, render one Short per format, look at a contact sheet
   (start, middle, the closing ring, the last frames). Put the sample in /mnt/project-files/previews/<date>/.
4. Ship: variety gives never-seen twists, then twists with < 3 Shorts (`effects.fresh()`), the explore slot first.
5. Judge (review.py prints `effects.report()`): after 3 Shorts >= 24 h old, vs no-twist Shorts of the same format
   in the same weeks: KEEP (views >= 90 % or stayed not lower and views >= 70 %), REWORK (change ONE thing, set
   `since` to today: older stalls stop counting in early.py), RETIRE (2 reworks failed, or early.py avoids it).
6. Log below.

## Log
| date | effect | formats | what changed | first queued |
|---|---|---|---|---|
| 2026-12-16 | bumpers v2 | bomb_tag, sword_battle | 46 px, no flash; outer four merge into a MEGA centre bumper when the ring closes, stays to the last ball | 12-21p/q (queued) |
| 2026-12-16 | spinner (new) | bomb_tag, sword_battle, long-form | striped bar turning round the centre; shortens with the ring, up to ~2x speed at the end | explore slot (variety) |
| 2026-12-16 | orbit (new) | bomb_tag, sword_battle, long-form | two hexagon bumpers circling; the orbit tightens with the ring into one double bumper | explore slot (variety) |
| 2026-12-16 | rocket | marble_race | 4th FINAL ROCKET at 84 % so the comeback works to the end | - |
