"""Evidence pack for the planner's analysis (CLAUDE.md step 2b). Claude-free, prints a compact table.

Numbers alone do not explain WHY a video did well. This puts, per posted video, the numbers next to the things
that are hard to quantify but can be looked at:
  - retention at 3 s (did the hook hold?), where the biggest drop happens (in seconds -> look at that frame),
    how many watched to the end;
  - the sim's own pacing measures (longest quiet stretch, climax ratio);
  - posting hour, age, title, role/twist (the alternative explanations to rule out);
  - videos/<id>/sheet.jpg = frames to look at (first 3 s, the drop point, the ending).
Then it compares groups (format, role, twist, participants, posting hour) and says when a difference is too small
or the sample too thin to mean anything.

    python pipeline/review.py            # all posted videos
"""
import datetime as dt
import json
import os
import statistics as stt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JST = dt.timezone(dt.timedelta(hours=9))


def ret_at(curve, ratio):
    if not curve:
        return None
    return min(curve, key=lambda p: abs(p[0] - ratio))[1]


def rel_at(curve, ratio):
    """relativeRetentionPerformance near `ratio` (0..1, 0.5 = like similar-length videos on YouTube)."""
    if not curve or len(curve[0]) < 3:
        return None
    return min(curve, key=lambda p: abs(p[0] - ratio))[2]


def biggest_drop(curve, dur):
    """(second, size) of the steepest fall between neighbouring points after the first 5 %."""
    best = None
    for p0, p1 in zip(curve, curve[1:]):
        (x0, y0), (x1, y1) = p0[:2], p1[:2]
        if x0 < 0.05:
            continue
        d = y0 - y1
        if best is None or d > best[1]:
            best = (round(x1 * dur, 1), round(d, 3))
    return best


def views_at(vid, hours=24, tol=12):
    """Views at about `hours` after posting, from the daily snapshots (compare videos at the SAME age)."""
    import glob
    best = None
    for f in glob.glob(os.path.join(ROOT, "results", "daily", "*.json")):
        try:
            for v in json.load(open(f)).get("videos", []):
                if v["id"] == vid and abs((v.get("age_hours") or 0) - hours) <= tol:
                    d = abs(v["age_hours"] - hours)
                    if best is None or d < best[0]:
                        best = (d, int(v.get("stats", {}).get("viewCount", 0) or 0))
        except Exception:
            pass
    return best[1] if best else None


def rows():
    L = json.load(open(os.path.join(ROOT, "results", "latest.json")))
    out = []
    for v in L.get("videos", []):
        f = os.path.join(ROOT, "videos", v["id"], "item.json")
        it = json.load(open(f)) if os.path.exists(f) else {}
        lab = it.get("labels", v.get("labels", {}))
        dur = v.get("duration") or 20
        curve = v.get("retention") if isinstance(v.get("retention"), list) else None
        views = int(v.get("stats", {}).get("viewCount", 0) or 0)
        out.append({
            "id": v["id"], "sim": it.get("sim", lab.get("rule")), "role": lab.get("role", "-"),
            "twist": lab.get("twist") or "-", "parts": f"{lab.get('participants', '?')}{lab.get('n', '')}",
            "league": bool(lab.get("league")), "cta": lab.get("cta") or "-",
            "cold_open": lab.get("cold_open") or "off",   # 2026-12-11: teaser + rewind before the start (coldopen.py)
            "co_ab": lab.get("cold_open_ab") or "-",   # 2026-12-14: cold open ON/OFF A/B (produce.cold_open_ab)
            "start": lab.get("start") or "-",   # 2026-12-12: opening style (engine.START_STYLES, produce.pick_start)
            "comments_1k": (v.get("rates") or {}).get("comments_per_1k"),
            "hour_jst": dt.datetime.fromisoformat(v["posted_at"]).astimezone(JST).hour,
            "age_h": v.get("age_hours"), "views": views, "v24h": views_at(v["id"]),
            "avp": (v.get("analytics") or {}).get("averageViewPercentage"),
            "subs_1k": (v.get("rates") or {}).get("subs_per_1k"),
            "likes_1k": (v.get("rates") or {}).get("likes_per_1k"),
            "stayed": (v.get("rates") or {}).get("stayed_pct"),
            "ret3s": ret_at(curve, 3 / dur), "ret_end": ret_at(curve, 0.95),
            "rel3s": rel_at(curve, 3 / dur),
            "drop": biggest_drop(curve, dur) if curve else None,
            "quiet": (v.get("quality") or {}).get("max_quiet"), "climax": (v.get("quality") or {}).get("climax_ratio"),
            "sheet": os.path.exists(os.path.join(ROOT, "videos", v["id"], "sheet.jpg")),
            "title": v.get("title", "")[:48],
        })
    return out


def compare(rs, key, metric="views"):
    groups = {}
    for r in rs:
        if r[metric] is not None and (metric != "views" or (r["age_h"] or 0) >= 24):
            groups.setdefault(r[key], []).append(r[metric])
    if len(groups) < 2:
        return f"- {key}: 比較できるグループが1つ以下"
    allv = [x for g in groups.values() for x in g]
    spread = stt.pstdev(allv) if len(allv) > 1 else 0
    parts = []
    for g, vs in sorted(groups.items(), key=lambda kv: -stt.mean(kv[1])):
        parts.append(f"{g}={stt.mean(vs):.0f}(n={len(vs)})")
    best, worst = max(groups.values(), key=stt.mean), min(groups.values(), key=stt.mean)
    gap = stt.mean(best) - stt.mean(worst)
    if min(len(best), len(worst)) < 3:
        verdict = "n<3：判断しない（仮説どまり）"
    elif gap < spread:
        verdict = "差は動画ごとのばらつき以下：偶然の可能性が高い"
    else:
        verdict = "差はばらつきより大きい：他の要因（時間帯・経過時間・タイトル）が同じか確認してから採用"
    return f"- {key}（{metric}）: " + ", ".join(parts) + f" → {verdict}"


def longform():
    """Long-form (16:9) check, per chapter (CLAUDE.md 2b / ANALYSIS_METHOD.md 6):
    - hold at 30 s (YouTube calls an intro good when >= 50 % are still watching at 30 s);
    - retention at each chapter start and loss per minute inside it -> WHICH match/game/stage lost people;
    - screen time per participant (owner 2026-12-08: "my country barely appears" -> a reason not to watch):
      the median participant's share of the video is the number to raise."""
    L = json.load(open(os.path.join(ROOT, "results", "latest.json")))
    for v in L.get("videos", []):
        f = os.path.join(ROOT, "videos", v["id"], "result.json")
        rend = (json.load(open(f)).get("render") or {}) if os.path.exists(f) else {}
        ch = v.get("chapters") or rend.get("chapters")
        if not ch or len(ch) < 3:
            continue
        dur = v.get("duration") or rend.get("duration") or 600
        curve = v.get("retention") if isinstance(v.get("retention"), list) else None
        print(f"\n## 長尺 {v['id']}（{dur / 60:.1f}分, views={v.get('stats', {}).get('viewCount')}, "
              f"avp={(v.get('analytics') or {}).get('averageViewPercentage')}）")
        if curve:
            r30 = ret_at(curve, 30 / dur)
            print(f"- 30秒時点の維持 {r30}（0.5以上なら良い導入）")
        bounds = [c[0] for c in ch[1:]] + [dur]
        rows_ = []
        for (t0, name), t1 in zip(ch, bounds):
            if curve:
                a, b = ret_at(curve, t0 / dur), ret_at(curve, t1 / dur)
                loss = (a - b) / max((t1 - t0) / 60, 0.1) if a is not None and b is not None else None
            else:
                a = loss = None
            rows_.append((t0, t1, name, a, loss))
        for t0, t1, name, a, loss in rows_:
            print(f"  {int(t0 // 60)}:{int(t0 % 60):02d} {name[:44]:44s} start={a} loss/min="
                  f"{'-' if loss is None else round(loss, 3)}")
        worst = sorted([r for r in rows_ if r[4] is not None], key=lambda r: -r[4])[:3]
        if worst:
            print("- 離脱が大きい章（その章の sheet/再描画を見る）: " + ", ".join(f"{r[2]}({r[4]:.3f}/分)" for r in worst))
        else:
            print("- 視聴維持がまだ無い：章ごとの離脱は次回")
        names = rend.get("participants") or []
        if names:
            screen = {n: 0.0 for n in names}
            for t0, t1, name, _, _ in rows_:
                for n in names:
                    if n.upper() in name.upper():
                        screen[n] += t1 - t0
            shares = sorted(x / dur for x in screen.values())
            med = shares[len(shares) // 2]
            print(f"- 参加者ごとの出番（動画に占める割合）：中央値 {med:.0%}、最小 {shares[0]:.0%}、最大 {shares[-1]:.0%}"
                  "（推しの出番。上げたい数字）")


def main():
    rs = rows()
    cols = ["id", "sim", "role", "twist", "parts", "hour_jst", "age_h", "views", "v24h", "stayed", "avp", "ret3s", "rel3s",
            "ret_end", "drop",
            "quiet", "climax", "subs_1k", "sheet", "title"]
    print("\t".join(cols))
    for r in sorted(rs, key=lambda r: -r["views"]):
        print("\t".join(str(r[c]) for c in cols))
    print()
    metric = "v24h" if sum(r["v24h"] is not None for r in rs) >= 4 else "views"   # same-age comparison when possible
    for key in ("sim", "role", "twist", "parts", "league", "hour_jst", "cold_open"):
        print(compare(rs, key, metric))
    for m in ("stayed", "rel3s", "subs_1k"):   # what the cold open (and the button CTA that came with it) should move
        print(compare(rs, "cold_open", m))
    ab = [r for r in rs if r["co_ab"] != "-"]   # owner 12-14: the clean ON/OFF test (same days, same render rules)
    for m in (metric, "stayed", "rel3s", "subs_1k"):
        print(compare(ab, "co_ab", m))
    for m in ("stayed", "rel3s"):   # opening styles (owner 12-12): which one keeps viewers past the first seconds
        print(compare([r for r in rs if r["start"] != "-"], "start", m))
    # end-CTA A/B (pipeline/entries.py): the metrics it is meant to move
    sub = [r for r in rs if r["cta"] != "-" and r["subs_1k"] is not None]
    for m in ("subs_1k", "comments_1k"):
        print(compare(sub, "cta", m))
    if not any(r["ret3s"] for r in rs):
        print("- 視聴維持の曲線がまだ無い（Analytics は1〜2日遅れ）。冒頭・離脱点の考察は sheet.jpg と体感で仮説に留める")
    try:   # early-stall watch (pipeline/early.py): views vs usual at the same age, automatic causes, avoided twists
        import early
        print()
        print(early.report())
        import autopilot
        print("\n".join(autopilot.report_lines()))
    except Exception as e:  # noqa: BLE001
        print("early report failed:", e)
    longform()
    try:   # special effects: readability cards + scoreboard vs same-format baseline (pipeline/effects.py, 12-16)
        import effects
        print()
        print(effects.report())
    except Exception as e:  # noqa: BLE001
        print("effects report failed:", e)
    try:   # thumbnail switchback tests (pipeline/thumbs.py): champion vs challenger, CTR from results/reach.json
        import thumbs
        print()
        print(thumbs.report())
        st = (json.load(open(thumbs.REACH)).get("status") if os.path.exists(thumbs.REACH) else "no results/reach.json yet")
        print("- reach data:", st)
    except Exception as e:  # noqa: BLE001
        print("thumbnail report failed:", e)


if __name__ == "__main__":
    main()
