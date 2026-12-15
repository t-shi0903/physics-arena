"""Daily health check (Claude-free, stdlib only). Opens a GitHub issue -- which emails the owner -- when the
machine needs attention: no post for 26 h, queue nearly empty, stats collection stalled (often an expired
YouTube token), repeated produce failures, or GitHub Actions minutes close to the private-repo free quota.
One open issue at a time (titled HEALTH_TITLE); it is updated with a comment instead of duplicated, and closed
automatically once everything is OK again."""
import datetime as dt
import glob
import json
import math
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import produce  # noqa: E402  (cheap import: no third-party deps at module level)

REPO = os.environ.get("GITHUB_REPOSITORY", "t-shi0903/physics-arena")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
HEALTH_TITLE = "⚠️ Physics Arena: 自動運転の点検で問題が見つかりました"
MINUTES_QUOTA = int(os.environ.get("PA_ACTIONS_QUOTA", "2000"))   # GitHub Free, private repos
MINUTES_WARN = 0.75
STOCK_ALARM_H = 3          # a slot this close must already have its scheduled video
PLANNER_MAX_DAYS = 3.5     # planner runs every 2 days


def api(path, method="GET", body=None):
    req = urllib.request.Request(f"https://api.github.com/{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Accept", "application/vnd.github+json")
    if TOKEN:
        req.add_header("Authorization", f"Bearer {TOKEN}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


def parse(ts):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


def month_runs(now):
    """All workflow runs since the 1st of this month (UTC), paged."""
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    runs, page = [], 1
    while page <= 20:
        d = api(f"repos/{REPO}/actions/runs?per_page=100&page={page}&created=>={start:%Y-%m-%d}")
        batch = d.get("workflow_runs", [])
        runs += batch
        if len(batch) < 100:
            break
        page += 1
    return runs


def run_minutes(r):
    # Billing rounds every job up to a whole minute; approximate with one job per run.
    if not r.get("run_started_at") or not r.get("updated_at"):
        return 0
    return max(1, math.ceil((parse(r["updated_at"]) - parse(r["run_started_at"])).total_seconds() / 60))


def stock_checks(now, info):
    """Render-ahead stock (owner 2026-12-08: videos are uploaded ahead and go public on the minute).
    A slot starting within STOCK_ALARM_H with no uploaded video means the dispatcher or uploads are stuck."""
    out = []
    posts = produce.post_times("short")
    slots = []
    for days in range(0, 4):
        d = (now + dt.timedelta(days=days)).date()
        for h, m in produce.slots_on(d):
            t = dt.datetime(d.year, d.month, d.day, h, m, tzinfo=dt.timezone.utc)
            if now < t <= now + dt.timedelta(hours=72):
                slots.append(t)
    filled = [t for t in sorted(slots) if produce._filled(t, posts)]
    ahead = max(filled) if filled else None
    info.append(f"予約済みのショート：今後72時間の {len(slots)} 枠のうち {len(filled)} 枠" +
                (f"（最後は {ahead:%m/%d %H:%M} UTC）" if ahead else ""))
    soon = [t for t in slots if t - now <= dt.timedelta(hours=STOCK_ALARM_H) and not produce._filled(t, posts)]
    if soon:
        out.append(f"{soon[0]:%m/%d %H:%M} UTC の枠（あと {(soon[0] - now).total_seconds() / 3600:.1f} 時間）に予約済みの動画がありません。"
                   "produce が動いていないか、アップロードが止まっています（Actions の produce の記録を確認）。")
    return out


def loop_checks(now, info):
    """The machine around the uploads: replies, the Claude planner (improvement loop), league consistency,
    chores after publishing. Each of these failed silently once (2026-12-08/09)."""
    out = []
    try:
        for wf, limit_h, what in (("engage.yml", 4, "コメントの自動返信"), ("produce.yml", 10, "投稿（produce）"),
                                  ("collect.yml", 36, "成績の収集")):
            runs = api(f"repos/{REPO}/actions/workflows/{wf}/runs?per_page=1").get("workflow_runs", [])
            if runs:
                age = (now - parse(runs[0]["created_at"])).total_seconds() / 3600
                info.append(f"{what}：最後の実行 {age:.0f} 時間前")
                if age > limit_h:
                    out.append(f"{what}が {age:.0f} 時間動いていません（GitHub の定時実行が止まり、"
                               "Claude の定期タスク「Physics Arena 投稿枠の起動」も動いていない可能性）。")
    except Exception as e:  # noqa: BLE001
        info.append(f"（ワークフローの記録を読めませんでした：{e}）")
    try:   # the improvement loop: the Claude planner commits ANALYSIS.md every 2 days
        c = api(f"repos/{REPO}/commits?path=ANALYSIS.md&per_page=1")
        if c:
            age = (now - parse(c[0]["commit"]["committer"]["date"])).total_seconds() / 86400
            info.append(f"分析（ANALYSIS.md）の更新：{age:.1f} 日前")
            if age > PLANNER_MAX_DAYS:
                out.append(f"分析・企画（Claude の定期タスク、2日ごと）が {age:.1f} 日動いていません。"
                           "改善のループが止まっています（claude.ai の定期タスク「Physics Arena 企画・分析」を確認）。")
    except Exception as e:  # noqa: BLE001
        info.append(f"（分析の更新日を読めませんでした：{e}）")
    try:
        import league
        probs = league.check(league.replay())
        if probs:
            out.append("リーグの順位表に食い違いがあります：" + "; ".join(probs[:3]))
    except Exception as e:  # noqa: BLE001
        info.append(f"（リーグを確認できませんでした：{e}）")
    stuck = []
    for f in glob.glob(os.path.join(produce.ROOT, "videos", "*", "result.json")):
        r = json.load(open(f))
        if (now - parse(r["posted_at"])).total_seconds() > 3 * 86400 or parse(r["posted_at"]) > now:
            continue
        errs = [k[:-6] for k in r if k.endswith("_error") and k[:-6] not in r and k != "youtube_error"]
        late = r.get("pending") and (now - parse(r["posted_at"])).total_seconds() > 12 * 3600
        if errs or late:
            stuck.append(f"{r['id']}（{', '.join(errs or r['pending'])}）")
    if stuck:
        out.append("公開後の作業（最初のコメント・再生リスト・前後の回へのリンクなど）が終わっていない動画：" + "、".join(stuck))
    return out


def lab_checks(now, runs=None):
    """Second channel "Physics Lab 3D" (channels/lab, owner 2026-12-14): posts, 3D render stock, stats, failures."""
    problems, info = [], []
    lab = "channels/lab"
    if not os.path.isdir(os.path.join(lab, "videos")):
        return problems, info
    posted, ahead = [], []
    for f in glob.glob(os.path.join(lab, "videos", "*", "result.json")):
        try:
            r = json.load(open(f))
            if r.get("youtube") and not r.get("withdrawn"):
                t = dt.datetime.fromisoformat(r["posted_at"])
                (posted if t <= now else ahead).append(t)
        except Exception:  # noqa: BLE001
            continue
    if posted:
        gap = (now - max(posted)).total_seconds() / 3600
        info.append(f"[3D] 最後の公開：{gap:.0f} 時間前、予約済み {len(ahead)} 本")
        if gap > 14 and not ahead:
            problems.append(f"[3D] Physics Lab 3D の投稿が {gap:.0f} 時間止まっています（1日3本の予定）。render3d / produce-lab の記録を確認してください。")
    queue = glob.glob(os.path.join(lab, "queue", "*", "item.json"))
    ready = [q for q in queue if os.path.exists(os.path.join(os.path.dirname(q), "render3d.json"))]
    failed = [q for q in queue if os.path.exists(os.path.join(os.path.dirname(q), "render3d_failed.json"))]
    info.append(f"[3D] 投稿待ち {len(queue)} 本（描画済み {len(ready)} 本、描画失敗あり {len(failed)} 本）")
    if len(queue) < 3:
        problems.append(f"[3D] 3Dの投稿待ちが {len(queue)} 本しかありません（lab3dgen.top_up が補充できていない）。")
    if len(failed) >= 2:
        problems.append(f"[3D] 3D描画の失敗が {len(failed)} 本あります（channels/lab/queue/*/render3d_failed.json）。")
    try:
        age = (now - parse(json.load(open(os.path.join(lab, "results", "latest.json")))["collected_at"])).total_seconds() / 3600
        info.append(f"[3D] 成績の収集：{age:.0f} 時間前")
        if age > 36:
            problems.append(f"[3D] 3Dチャンネルの成績収集が {age:.0f} 時間止まっています（YT_LAB_REFRESH_TOKEN が切れた可能性）。")
    except Exception as e:  # noqa: BLE001
        info.append(f"[3D] results/latest.json を読めません：{e}")
    for name in ("produce-lab", "render3d"):
        bad = [r for r in (runs or []) if r["name"] == name and r.get("conclusion") == "failure"
               and (now - parse(r["created_at"])).total_seconds() < 86400]
        if len(bad) >= 2:
            problems.append(f"[3D] 直近24時間で {name} が {len(bad)} 回失敗しています：{bad[0]['html_url']}")
    return problems, info


def checks(now):
    problems, info = [], []
    posts = produce.post_times(until=now)   # published ones (scheduled stock is in the future)
    if posts:
        gap = (now - posts[-1]).total_seconds() / 3600
        info.append(f"最後の投稿：{gap:.0f} 時間前")
        if gap > 26:
            problems.append(f"{gap:.0f} 時間、動画が投稿されていません（1日3本の予定）。Actions の produce の記録を確認してください。")
    blocked = produce.upload_blocked(now)
    if blocked:
        info.append("YouTubeの1日のアップロード上限に達したため一時停止中（自動で再開）：" + blocked)
    queue = sorted(glob.glob("queue/*/item.json"))
    info.append(f"投稿待ち：{len(queue)} 本")
    if len(queue) < 6:
        problems.append(f"投稿待ちが {len(queue)} 本しかありません。空になると予備の企画（質が低め）で投稿が続きます。")
    problems += stock_checks(now, info)
    problems += loop_checks(now, info)
    try:
        collected = parse(json.load(open("results/latest.json"))["collected_at"])
        age = (now - collected).total_seconds() / 3600
        info.append(f"成績の収集：{age:.0f} 時間前")
        if age > 36:
            problems.append(f"成績の収集が {age:.0f} 時間止まっています。YouTube の許可（トークン）が切れた可能性があります（OWNER_TODO.md ①の手順で更新）。")
    except Exception as e:  # noqa: BLE001
        problems.append(f"results/latest.json が読めません：{e}")
    try:
        runs = month_runs(now)
        used = sum(run_minutes(r) for r in runs)
        day = now.day
        days_in_month = ((now.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)).day
        projected = used / max(day - 0.5, 0.5) * days_in_month if day > 1 else used * days_in_month
        try:  # public repos (since 2026-12-09) have unlimited free Actions minutes on standard runners
            private = bool(api(f"repos/{REPO}").get("private", True))
        except Exception:  # noqa: BLE001
            private = True
        if private:
            info.append(f"今月の Actions 使用：約 {used} 分（月末予測 約 {projected:.0f} 分 / 無料枠 {MINUTES_QUOTA} 分）")
        else:
            info.append(f"今月の Actions 使用：約 {used} 分（公開リポジトリのため無制限・無料）")
        if private and projected > MINUTES_QUOTA * MINUTES_WARN and day >= 5:
            problems.append(f"GitHub Actions の使用時間が月末に約 {projected:.0f} 分になる見込みです（無料枠 {MINUTES_QUOTA} 分）。超えると月末まで投稿が止まります。")
        recent = [r for r in runs if r["name"] == "produce" and r.get("conclusion") == "failure"
                  and (now - parse(r["created_at"])).total_seconds() < 86400]
        if len(recent) >= 2:
            problems.append(f"直近24時間で produce が {len(recent)} 回失敗しています：{recent[0]['html_url']}")
    except Exception as e:  # noqa: BLE001
        runs = None
        info.append(f"（Actions の記録を読めませんでした：{e}）")
    try:
        p2, i2 = lab_checks(now, runs)
        problems += p2
        info += i2
    except Exception as e:  # noqa: BLE001
        info.append(f"（3Dチャンネルの点検に失敗：{e}）")
    try:  # Facebook/Instagram cross-posts (2026-12-11: token stopped working and nobody noticed; chores give up after 3 tries)
        # only failures after the newest successful cross-post count (2026-12-13: alarm kept firing after the
        # owner had fixed the token, because older failures stayed in the window); order by publish time, not id
        tried = []
        for f in sorted(glob.glob("videos/*/result.json"))[-16:]:
            r = json.load(open(f))
            if r.get("posted_at") and dt.datetime.fromisoformat(r["posted_at"]) <= now and (r.get("social_error") or r.get("social")):
                tried.append((r["posted_at"], r["id"], r.get("social_error")))
        tried.sort()
        last_ok = max((i for i, t in enumerate(tried) if not t[2]), default=-1)
        errs = [(i_d, e) for _, i_d, e in tried[last_ok + 1:] if e]
        if errs:
            info.append(f"Facebook/Instagram への転載失敗：{len(errs)} 本（最新 {errs[-1][0]}）")
            if any("OAuthException" in e or "Cannot call API" in e or "access token" in e.lower() for _, e in errs):
                problems.append("Facebook/Instagram への転載が鍵（トークン）のエラーで失敗しています。Facebook にログインして"
                                "警告や本人確認が出ていないか確認し、グラフAPIエクスプローラでページの鍵を作り直して "
                                "META_PAGE_TOKEN を差し替えてください（OWNER_TODO.md、Claudeが案内します）。"
                                f"（最新の失敗：{errs[-1][0]}。詳しいエラーは videos/<id>/result.json の social_error）")
    except Exception as e:  # noqa: BLE001
        info.append(f"（転載の記録を読めませんでした：{e}）")
    try:  # Claude API credit for thought-out replies (prepaid; owner tops up when told)
        led = json.load(open(os.path.join(produce.ROOT, "engage", "api_usage.json")))
        left = led["credit_usd"] - led.get("spent_usd_est", 0)
        info.append(f"返信用 Claude API：{led['calls']} 件で約 ${led.get('spent_usd_est', 0):.2f} 使用（残り約 ${left:.2f} / ${led['credit_usd']:.0f}）")
        if left < 1.0:
            problems.append(f"返信用 Claude API の残高が約 ${left:.2f} になりました。https://platform.claude.com の Billing でチャージし、"
                            "engage/api_usage.json の credit_usd を増やしてください（Claudeに頼めばやります）。切れても返信は決まった一言で続きます。")
    except FileNotFoundError:
        pass
    except Exception as e:  # noqa: BLE001
        info.append(f"（API使用量を読めませんでした：{e}）")
    return problems, info


def main():
    now = dt.datetime.now(dt.timezone.utc)
    problems, info = checks(now)
    print("\n".join(info + ["PROBLEM: " + p for p in problems]) or "ok")
    if not TOKEN:
        return
    open_issues = [i for i in api(f"repos/{REPO}/issues?state=open&per_page=100")
                   if i["title"] == HEALTH_TITLE and "pull_request" not in i]
    body = ("自動の点検（毎日）で次の問題が見つかりました。\n\n" + "\n".join(f"- {p}" for p in problems)
            + "\n\n参考：\n" + "\n".join(f"- {x}" for x in info)
            + "\n\n直し方が分からなければ、Claude に「Physics Arenaのことで：点検のIssueが来た」と伝えてください。"
              "問題が解消すると、このIssueは自動で閉じます。")
    if problems and not open_issues:
        api(f"repos/{REPO}/issues", "POST", {"title": HEALTH_TITLE, "body": body})
    elif problems:
        api(f"repos/{REPO}/issues/{open_issues[0]['number']}/comments", "POST", {"body": body})
    else:
        for i in open_issues:
            api(f"repos/{REPO}/issues/{i['number']}/comments", "POST",
                {"body": "点検で問題がなくなったので閉じます。\n\n" + "\n".join(f"- {x}" for x in info)})
            api(f"repos/{REPO}/issues/{i['number']}", "PATCH", {"state": "closed"})


if __name__ == "__main__":
    main()
