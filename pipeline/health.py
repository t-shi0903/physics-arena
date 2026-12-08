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


def checks(now):
    problems, info = [], []
    posts = produce.post_times(until=now)   # published ones (scheduled stock is in the future)
    if posts:
        gap = (now - posts[-1]).total_seconds() / 3600
        info.append(f"最後の投稿：{gap:.0f} 時間前")
        if gap > 26:
            problems.append(f"{gap:.0f} 時間、動画が投稿されていません（1日2本の予定）。Actions の produce の記録を確認してください。")
    blocked = produce.upload_blocked(now)
    if blocked:
        info.append("YouTubeの1日のアップロード上限に達したため一時停止中（自動で再開）：" + blocked)
    queue = sorted(glob.glob("queue/*/item.json"))
    info.append(f"投稿待ち：{len(queue)} 本")
    if len(queue) < 4:
        problems.append(f"投稿待ちが {len(queue)} 本しかありません。空になると予備の企画（質が低め）で投稿が続きます。")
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
        info.append(f"今月の Actions 使用：約 {used} 分（月末予測 約 {projected:.0f} 分 / 無料枠 {MINUTES_QUOTA} 分）")
        if projected > MINUTES_QUOTA * MINUTES_WARN and day >= 5:
            problems.append(f"GitHub Actions の使用時間が月末に約 {projected:.0f} 分になる見込みです（無料枠 {MINUTES_QUOTA} 分）。超えると月末まで投稿が止まります。")
        recent = [r for r in runs if r["name"] == "produce" and r.get("conclusion") == "failure"
                  and (now - parse(r["created_at"])).total_seconds() < 86400]
        if len(recent) >= 2:
            problems.append(f"直近24時間で produce が {len(recent)} 回失敗しています：{recent[0]['html_url']}")
    except Exception as e:  # noqa: BLE001
        info.append(f"（Actions の記録を読めませんでした：{e}）")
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
