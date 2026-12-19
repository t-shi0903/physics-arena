"""Autopilot: when Shorts go wrong, find it, test a fix on half the renders, keep the winner -- without a human.

Owner 2026-12-14: "こういう問題があるときはその都度分析して対策するのも自動化したい". The 12-12 render batch stalled
3-4 of 5 Shorts and the fix (cold open ON/OFF) was set up by hand two days later. This closes the loop:

  1. detect()  (Claude-free, every produce run, both channels; no API units -- reads results/early.json)
       batch   : the newest render version does clearly worse than everything before it (early.batch_alarm)
       run     : 2 of the last 3 judged Shorts stalled/weak
       drop    : median early ratio of the last 6 judged Shorts < 0.6 (a sudden fall, any cause)
       plateau : 20+ Shorts and none ever reached 1.5x the usual views (no breakout -> needs new content ideas)
  2. respond() (Claude-free): each open incident gets an ON/OFF test of the most likely LEVER (a switch that the
       renderer / uploader already understands, e.g. cold open, opening style, end buttons, title pattern). The
       lever introduced by the suspect render version goes first. At most MAX_TESTS run at once, crossed
       (test 0 alternates every render, test 1 every 2 renders) so their effects can be told apart.
  3. decide (Claude-free): early.ab_decision() calls a winner from the view curves ~3 h after publishing (each arm
       2 and one all stalled, or 3 each with a 0.3 ratio gap); MAX_PER_ARM judged per arm without a winner = no
       difference -> the default arm. The winner is applied to every later render (labels.<lever>_decided).
       Scheduled (not yet public) Shorts rendered with a clearly losing arm are withdrawn and re-rendered
       (main channel, at most WITHDRAW_PER_DAY a day; the old upload stays private, never deleted).
  4. claude_todo: an incident with no untested lever left (or a plateau) is written to results/autopilot.json
       "todo". The Claude autopilot task (AUTOPILOT.md, every 12 h; exits at once when todo is empty) looks at the
       videos, writes a NEW lever behind a spec/meta switch, registers it in LEVERS, and the loop above tests it.

Never here (owner OK needed): deleting videos, changing a PUBLIC video, changing the posting plan.
State: results/autopilot.json (per channel: the lab channel runs from channels/lab, so it has its own file).
    python pipeline/autopilot.py           # report
    python pipeline/autopilot.py step      # detect + respond + decide (produce.py calls this)
    python pipeline/autopilot.py todo      # what needs Claude (empty -> nothing to do)
    python pipeline/autopilot.py withdraw  # scheduled Shorts to withdraw now (printed one per line)
"""
import datetime as dt
import glob
import json
import os
import statistics as stt
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "results", "autopilot.json")
LAB = os.environ.get("PA_CHANNEL", "main") == "lab"
CHANNEL = "lab" if LAB else "main"
MAX_TESTS = 2
MAX_PER_ARM = 6          # judged Shorts per arm without a clear winner -> "no difference", keep the default
MIN_POSTED = 5           # a channel needs this many public Shorts before anything is judged (lab starts at 0)
WITHDRAW_PER_DAY = 2     # re-renders cost uploads (YouTube daily cap): keep it small
START_SIMS = {"bomb_tag", "sword_battle", "shrinking_arena", "survival_ring", "territory_war"}

# A lever = one switch, two arms. "spec" overrides go into the render spec (2D: before rendering in produce; lab3d:
# at item creation, render3d renders them), "meta" names a function below that rewrites the title at upload.
# arms[0] is shown first. since = the render version that introduced the feature (a batch alarm on that version
# tests these first). New levers: add here + make the renderer honour the switch (AUTOPILOT.md).
LEVERS = {
    "cold_open": dict(label="cold_open_ab", arms=["off", "on"], default="on", channel="main",
                      spec={"off": {"cold_open": False}}, since="starts-pace-likesub-2026-12-12",
                      what="冒頭~1.2秒の見せ場ティーザー（pipeline/coldopen.py）"),
    "outro": dict(label="outro_ab", arms=["long", "short"], default="long", channel="main",
                  spec={"long": {"outro": "long"}, "short": {"outro": "short"}}, since=None,
                  what="決着後のアウトロ（WINS!→ボタン→順位表）を~1秒短くしてループさせる（engine.outro）"),
    "loop_end": dict(label="loop_ab", arms=["on", "off"], default="off", channel="main",
                     spec={"on": {"loop_end": True}}, since=None, source="research/EXTERNAL.md#loop",
                     what="最後の0.35秒を冒頭にクロスフェードして継ぎ目なくループ（pipeline/loopend.py、外部:APV>100%）"),
    "start_style": dict(label="start_ab", arms=["burst", "rotate"], default="rotate", channel="main",
                        sims=START_SIMS, spec={"burst": {"start": "burst"}}, since="starts-pace-likesub-2026-12-12",
                        what="開始演出のローテーション（engine.START_STYLES）vs 従来の中央バースト"),
    "end_cta": dict(label="end_cta_ab", arms=["off", "on"], default="on", channel="main",
                    spec={"off": {"end_cta": False}}, since="starts-pace-likesub-2026-12-12",
                    what="試合後のぼかし＋LIKE/SUBSCRIBEボタン（engine.cta）"),
    "telegraph": dict(label="telegraph_ab", arms=["off", "on"], default="on", channel="main",
                      sims={"bomb_tag", "sword_battle", "marble_race"}, spec={"off": {"telegraph": False}},
                      since="telegraph-layouts-2026-12-15",
                      what="ツイスト発動0.9秒前の予告（中央にマーク＋閉じる円、入れ替わる2つを点線、ロケットを受ける玉を光らせる）"),
    "pick_title": dict(label="pick_title_ab", arms=["pick", "plain"], default="plain", channel="main",
                       meta={"pick": "pick_title"}, source="research/EXTERNAL.md (competitors 2026-12-17)",
                       what="タイトル末尾に「Pick One!」（競合 Simmerium 'Arctic Marble Race... Pick One!' 中央値の74倍、画面は変えない）"),
    # owner OK 2026-12-19 (thread 2Dと3Dの伸び方の違いを分析): the 3D lab out-reaches 2D (24 h ~1,300 vs ~900; two
    # breakouts at ~3,000 = "will the nails/blade go through it?", 15 s). Borrow it for 2D: an outcome QUESTION as the
    # frame-1 headline + a ~16 s game (shorter sims / fewer players). Both changes in one lever = fastest verdict;
    # split them later if it wins. Started by hand (load(), slot 2 = groups of 4, crossed with slots 0/1).
    "qhook": dict(label="qhook_ab", arms=["q16", "plain"], default="plain", channel="main",
                  spec={"q16": {"hook_style": "question", "short_cut": True}}, since=None, manual=True,
                  what="1コマ目の見出しを『問い』に＋約16秒に短縮（3D の当たり2本の型を 2D に）"),
    # 3D lab borrows 2D's strength (comments come from having something to root for): a "GUESS WHAT 1000% DOES"
    # prompt on screen during the first step, the punchline card marked GUESS?, and a guessing first comment.
    # Rendered by render3d, so the arm is fixed when lab3dgen queues the item (at_queue): assign() never labels an
    # item rendered without it. Judged on views like every lever (must not cost reach); report adds comments/likes.
    "guess": dict(label="guess_ab", arms=["on", "off"], default="off", channel="lab", at_queue=True,
                  spec={"on": {"guess": True}}, since=None, manual=True,
                  what="3D：最初の段で『GUESS WHAT 1000% DOES』＋最後の?カードに GUESS?＋予想を促す最初のコメント"),
    "lab_title": dict(label="title_ab", arms=["question", "pct"], default="pct", channel="lab",
                      meta={"question": "question_title"},
                      what="タイトルの型：「0% vs 100% X」vs 問いかけ「What Happens …?」"),
}


def question_title(title):
    """'0% vs 100% Softness on a Bed of Spikes' -> 'What Happens at 0% vs 100% Softness on a Bed of Spikes?'"""
    t = title.strip().rstrip("?!.")
    if t.lower().startswith(("what ", "which ", "how ", "can ", "will ")):
        return t + "?"
    out = "What Happens at " + t + "?"
    return out if len(out) <= 100 else title


def pick_title(title):
    """'Lava race with tiny marbles (10 colors)' -> 'Lava race with tiny marbles (10 colors)... Pick One!'
    (competitor 2026-12-17: invites a prediction = a reason to watch to the end and to comment)."""
    t = title.strip()
    if "pick" in t.lower():
        return title
    out = (t if t.endswith(("?", "!")) else t.rstrip(".") + "...") + " Pick One!"
    return out if len(out) <= 100 else title


META_FN = {"question_title": question_title, "pick_title": pick_title}


# ------------------------------------------------------------------ state
def _now():
    return dt.datetime.now(dt.timezone.utc)


def load():
    try:
        s = json.load(open(STATE))
    except (OSError, ValueError):
        s = {}
    for k, v in (("incidents", {}), ("tests", {}), ("todo", []), ("withdraw", []), ("log", [])):
        s.setdefault(k, v)
    # the cold-open A/B was started by hand on 2026-12-14 (produce.cold_open_ab): adopt it as a running test
    if not LAB and "cold_open" not in s["tests"]:
        s["tests"]["cold_open"] = {"state": "running", "started": "2026-12-14T09:00:00+00:00", "slot": 0,
                                   "incident": "batch:starts-pace-likesub-2026-12-12"}
    # the outro-length A/B (thread 1,000回で止まる壁を破る, 2026-12-14) runs crossed with it (pairs = slot 1)
    if not LAB and "outro" not in s["tests"]:
        s["tests"]["outro"] = {"state": "running", "started": "2026-12-14T09:40:00+00:00", "slot": 1,
                               "incident": "plateau"}
    # owner-approved tests started by hand (2026-12-19): a 3rd crossed slot on main, slot 0 on lab
    for name, slot in (("qhook", 2), ("guess", 0)):
        if name not in s["tests"] and LEVERS[name]["channel"] == CHANNEL:
            s["tests"][name] = {"state": "running", "started": "2026-12-19T03:00:00+00:00", "slot": slot,
                                "incident": "owner-2026-12-19"}
    return s


def save(s):
    s["log"] = s["log"][-60:]
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)


def _log(s, msg):
    s["log"].append(f"{_now().isoformat(timespec='minutes')} {msg}")
    print("autopilot:", msg)


def _applies(lever, item):
    L = LEVERS[lever]
    if L.get("channel", "main") != CHANNEL or item.get("format") == "long":
        return False
    return not L.get("sims") or item.get("sim") in L["sims"]


# ------------------------------------------------------------------ 1. detect
def _judged(now=None):
    """[(id, state, ratio, render_rules)] of public Shorts in posting order, from early.py."""
    import early
    d = early._load()
    P = early.posted(now)
    cur = early.curves(d)
    fv = early._final_views()
    med = early._final_median(P, fv)
    out = []
    for vid in sorted(P, key=lambda k: P[k]["at"]):
        st, ratio = early.health(vid, P, cur, d, fv, med)
        rr = (P[vid]["result"].get("render") or {}).get("render_rules") or "-"
        out.append((vid, st, ratio, rr))
    return out, P


def detect(now=None):
    import early
    J, P = _judged(now)
    if len(P) < MIN_POSTED:
        return []
    inc = []
    B = early.batches(P)
    alarm = early.batch_alarm(B)
    if alarm:
        rr = alarm.split(" ")[1]
        inc.append({"key": f"batch:{rr}", "kind": "batch", "rr": rr, "evidence": alarm})
    j = [x for x in J if x[1] != "NO DATA"]
    last3 = j[-3:]
    bad = [x for x in last3 if x[1] in ("STALL", "WEAK")]
    if len(last3) == 3 and len(bad) >= 2 and not alarm:
        rrs = sorted({x[3] for x in bad})
        inc.append({"key": "run", "kind": "run", "rr": rrs[-1],
                    "evidence": "直近3本中 不調 " + ", ".join(f"{v} {st} {r}" for v, st, r, _ in bad)})
    rs = [x[2] for x in j[-6:] if x[2] is not None]
    if len(rs) >= 6 and stt.median(rs) < 0.6:
        inc.append({"key": "drop", "kind": "drop", "rr": j[-1][3],
                    "evidence": f"直近6本の比の中央値 {round(stt.median(rs), 2)}（普段=1.0）"})
    rs20 = [x[2] for x in j[-20:] if x[2] is not None]
    if len(rs20) >= 20 and max(rs20) < 1.5:
        inc.append({"key": "plateau", "kind": "plateau", "rr": None,
                    "evidence": f"直近20本で普段の1.5倍を超えた動画なし（最大 {round(max(rs20), 2)}）"})
    return inc


# ------------------------------------------------------------------ 2/3. respond + decide
def _arm_counts(label):
    """Judged Shorts per arm of a test (same rule as early.ab_decision)."""
    import early
    J, P = _judged()
    out = {}
    for vid, st, ratio, _ in J:
        arm = (P[vid]["item"].get("labels") or {}).get(label)
        if arm and st != "NO DATA":
            out.setdefault(arm, []).append((vid, st, ratio))
    return out


def _candidates(s, inc):
    done = set(s["tests"])
    ok = [n for n, L in LEVERS.items() if L.get("channel", "main") == CHANNEL and n not in done]
    return sorted(ok, key=lambda n: (LEVERS[n].get("since") != inc.get("rr"), list(LEVERS).index(n)))


def _scheduled_losers(lever, loser, now):
    """Uploaded-ahead Shorts (not public yet, > 2 h away) rendered with the losing arm."""
    L = LEVERS[lever]
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "videos", "*", "result.json"))):
        try:
            r = json.load(open(f))
            it = json.load(open(os.path.join(os.path.dirname(f), "item.json")))
            at = dt.datetime.fromisoformat(r["posted_at"])
        except (OSError, ValueError, KeyError):
            continue
        if (it.get("labels") or {}).get(L["label"]) == loser and at > now + dt.timedelta(hours=2) \
                and "youtube" in r and not (r.get("render") or {}).get("league"):
            out.append(it["id"])
    return out


def step(now=None):
    """detect + respond + decide; returns report lines. Called by every produce run (cheap, no API)."""
    import early
    now = now or _now()
    s = load()
    found = detect(now)
    keys = {i["key"] for i in found}
    for i in found:
        cur = s["incidents"].get(i["key"])
        if not cur:
            s["incidents"][i["key"]] = dict(i, state="open", first_seen=now.isoformat(), tests=[])
            _log(s, f"新しい不調 {i['key']}: {i['evidence']}")
        else:
            cur.update(evidence=i["evidence"], last_seen=now.isoformat())
            if cur["state"] == "resolved":
                cur["state"] = "open"
                _log(s, f"不調が再発 {i['key']}")
    # decide running tests
    for name, t in s["tests"].items():
        if t["state"] != "running" or name not in LEVERS:
            continue
        L = LEVERS[name]
        win = early.ab_decision(L["label"])
        arms = _arm_counts(L["label"])
        why = None
        if win:
            why = "初動で明確な差"
        elif len(arms) == 2 and min(len(v) for v in arms.values()) >= MAX_PER_ARM:
            win, why = L["default"], f"各{MAX_PER_ARM}本で差なし → 既定のまま"
        if win:
            t.update(state="decided", winner=win, decided=now.isoformat(), why=why,
                     arms={a: [f"{v}:{st}" for v, st, _ in vs] for a, vs in arms.items()})
            _log(s, f"A/B {name} 決着 → {win}（{why}）")
            loser = [a for a in L["arms"] if a != win][0]
            bad = sum(st in ("STALL", "WEAK") for _, st, _ in arms.get(loser, []))
            if not LAB and why == "初動で明確な差" and bad >= 2:
                ids = _scheduled_losers(name, loser, now)
                if ids:
                    s["withdraw"] = sorted(set(s["withdraw"]) | set(ids))
                    _log(s, f"負けた設定で予約済みの {len(ids)} 本を作り直し候補に: {', '.join(ids)}")
    # respond: one test per open incident
    running = [n for n, t in s["tests"].items() if t["state"] == "running" and not LEVERS.get(n, {}).get("manual")]
    order = {"batch": 0, "run": 1, "drop": 2, "plateau": 3}
    for key, inc in sorted(s["incidents"].items(), key=lambda kv: order.get(kv[1]["kind"], 9)):
        if inc["state"] != "open":
            continue
        if key not in keys and inc.get("last_seen", inc["first_seen"]) < (now - dt.timedelta(hours=48)).isoformat() \
                and not any(s["tests"].get(n, {}).get("state") == "running" for n in inc["tests"]):
            inc["state"] = "resolved"
            _log(s, f"解消 {key}（48時間検出されず）")
            continue
        cands = [] if inc["kind"] == "plateau" else _candidates(s, inc)
        if cands and len(running) < MAX_TESTS:
            n = cands[0]
            slot = 0 if not any(s["tests"][r].get("slot") == 0 for r in running) else 1
            s["tests"][n] = {"state": "running", "started": now.isoformat(), "slot": slot, "incident": key}
            inc["tests"].append(n)
            running.append(n)
            _log(s, f"{key} に対して A/B 開始: {n}（{LEVERS[n]['what']}）")
        elif not cands and not any(x["incident"] == key for x in s["todo"]) and \
                not any(t["state"] == "running" and t.get("incident") == key for t in s["tests"].values()):
            s["todo"].append({"incident": key, "kind": inc["kind"], "since": now.isoformat(),
                              "evidence": inc["evidence"], "tested": inc["tests"]})
            _log(s, f"{key}: 試せるスイッチが残っていない → Claude の分析待ち（AUTOPILOT.md）")
    save(s)
    return report_lines(s)


# ------------------------------------------------------------------ apply (produce.py)
def _count_labelled(label):
    n = 0
    for f in glob.glob(os.path.join(ROOT, "videos", "*", "item.json")):
        try:
            if (json.load(open(f)).get("labels") or {}).get(label):
                n += 1
        except (OSError, ValueError):
            pass
    return n


def assign(item, spec):
    """Put this render into an arm of every running test it belongs to, and apply decided winners. Called by
    produce right before rendering (2D) / for lab3d by produce before upload (meta levers only). Arms are kept in
    spec["_ab"] so a cached render restores its labels."""
    s = load()
    labels = item.setdefault("labels", {})
    ab = spec.setdefault("_ab", {})
    for name, t in s["tests"].items():
        L = LEVERS.get(name)
        if not L or not _applies(name, item):
            continue
        if t["state"] == "decided":
            arm = t["winner"]
            if L.get("at_queue") and not (ab.get(L["label"]) or labels.get(L["label"])):
                continue
            labels[name + "_decided"] = arm
        elif t["state"] == "running":
            arm = ab.get(L["label"]) or labels.get(L["label"])
            if not arm and L.get("at_queue"):   # rendered before the test / without the switch: leave it out
                continue
            if not arm:
                n = _count_labelled(L["label"])
                arm = L["arms"][(n // (2 ** t.get("slot", 0))) % 2]
            labels[L["label"]] = arm
            ab[L["label"]] = arm
        else:
            continue
        for k, v in (L.get("spec") or {}).get(arm, {}).items():
            spec[k] = v
    return item, spec


def restore_labels(item, spec):
    """Cached render: copy the arms it was rendered with back into the labels."""
    for k, v in (spec.get("_ab") or {}).items():
        item.setdefault("labels", {})[k] = v


def apply_meta(item, meta):
    """Title (etc.) rewrites of meta levers, at upload."""
    labels = item.get("labels") or {}
    for name, L in LEVERS.items():
        arm = labels.get(L["label"]) or labels.get(name + "_decided")
        fn = (L.get("meta") or {}).get(arm)
        if fn and meta.get("title"):
            new = META_FN[fn](meta["title"])
            if new != meta["title"]:
                meta["title"] = new
    return meta


def take_withdrawals(now=None):
    """Ids to withdraw now (max WITHDRAW_PER_DAY a day); removes them from the state."""
    now = now or _now()
    s = load()
    day = now.date().isoformat()
    done = s.setdefault("withdrawn_on", {}).get(day, 0)
    take = s["withdraw"][:max(0, WITHDRAW_PER_DAY - done)]
    if take:
        s["withdraw"] = [x for x in s["withdraw"] if x not in take]
        s["withdrawn_on"] = {day: done + len(take)}
        _log(s, "作り直しに回す: " + ", ".join(take))
        save(s)
    return take


# ------------------------------------------------------------------ report
def engagement(label):
    """{arm: (videos, views, viewer comments per 1k, likes per 1k)} from results/latest.json (2 days late). Viewer
    comments = commentCount - 1 (our own first comment). For levers meant to raise comments (guess) and to see that
    a reach lever does not cost likes/comments."""
    try:
        vids = json.load(open(os.path.join(ROOT, "results", "latest.json"))).get("videos") or []
    except (OSError, ValueError):
        return {}
    acc = {}
    for v in vids:
        arm = (v.get("labels") or {}).get(label)
        st = v.get("stats") or {}
        if not arm or v.get("long"):
            continue
        a = acc.setdefault(arm, [0, 0, 0, 0])
        a[0] += 1
        a[1] += int(st.get("viewCount") or 0)
        a[2] += max(0, int(st.get("commentCount") or 0) - 1)
        a[3] += int(st.get("likeCount") or 0)
    return {k: (n, vw, round(1000 * c / vw, 2) if vw else 0, round(1000 * lk / vw, 1) if vw else 0)
            for k, (n, vw, c, lk) in acc.items()}


def report_lines(s=None):
    s = s or load()
    lines = [f"## 自動対策（autopilot.py, {CHANNEL}）"]
    for k, i in s["incidents"].items():
        if i["state"] == "open":
            lines.append(f"- 不調 {k}: {i['evidence']} → テスト: {', '.join(i['tests']) or '-'}")
    for n, t in s["tests"].items():
        L = LEVERS.get(n, {})
        if t["state"] == "running":
            arms = _arm_counts(L.get("label", n))
            lines.append(f"- A/B 実行中 {n}（{L.get('what', '')}）: " +
                         " / ".join(f"{a} {len(v)}本 不調{sum(st in ('STALL', 'WEAK') for _, st, _ in v)}"
                                    for a, v in sorted(arms.items())) + f"（原因候補: {t.get('incident')}）")
            eng = engagement(L.get("label", n))
            if eng:
                lines.append("  反応（latest.json）: " + " / ".join(
                    f"{a} {e[0]}本 再生{e[1]} コメント/1k {e[2]} いいね/1k {e[3]}" for a, e in sorted(eng.items())))
        else:
            lines.append(f"- A/B 決着 {n} → {t.get('winner')}（{t.get('why')}）")
    for x in s["todo"]:
        lines.append(f"- Claude 待ち: {x['incident']}（{x['evidence']}）試した: {', '.join(x['tested']) or '-'}")
    if s["withdraw"]:
        lines.append("- 作り直し待ち: " + ", ".join(s["withdraw"]))
    if len(lines) == 1:
        lines.append("- 不調なし")
    return lines


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(ROOT, "sims"))
    cmd = sys.argv[1] if len(sys.argv) > 1 else "report"
    if cmd == "step":
        print("\n".join(step()))
    elif cmd == "todo":
        print(json.dumps(load()["todo"], ensure_ascii=False, indent=1))
    elif cmd == "withdraw":
        print("\n".join(take_withdrawals()))
    else:
        print("\n".join(report_lines()))
