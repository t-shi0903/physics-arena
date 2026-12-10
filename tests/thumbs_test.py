"""Offline check of pipeline/thumbs.py: daily switchback schedule, day attribution, and the promote/drop rule.

    python tests/thumbs_test.py
"""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline"))
import thumbs  # noqa: E402

UTC = dt.timezone.utc


def fake_video(root, vid_id, posted, arms, log, ctr, impr=1500, avd=(300, 300)):
    d = os.path.join(root, "videos", vid_id)
    os.makedirs(d)
    r = {"id": vid_id, "posted_at": posted.isoformat(), "youtube": {"video_id": "YT" + vid_id},
         "thumb_test": {"kind": "long", "arms": arms, "current": arms[0], "log": log,
                        "files": {a: f"thumbs/{a}.jpg" for a in arms}}}
    json.dump(r, open(os.path.join(d, "result.json"), "w"))
    rows = {}
    for i in range(10):
        day = (posted.astimezone(thumbs.PT).date() + dt.timedelta(days=i)).isoformat()
        s = arms[i % 2]
        rows[day] = {"impr": impr, "ctr": ctr[s], "views": int(impr * ctr[s]), "avd": avd[i % 2]}
    return "YT" + vid_id, rows


def main():
    root = tempfile.mkdtemp()
    try:
        thumbs.ROOT = root
        thumbs.STATE = os.path.join(root, "thumbs", "state.json")
        thumbs.REACH = os.path.join(root, "results", "reach.json")
        os.makedirs(os.path.join(root, "results"))
        posted = dt.datetime(2026, 12, 1, 14, 47, tzinfo=UTC)   # 06:47 PST on 12-01
        arms = ["question", "versus"]
        # schedule: day 0 first arm, day 1 second, ...; window ends after TEST_DAYS
        assert thumbs.want({"kind": "long", "arms": arms}, posted, posted) == "question"
        assert thumbs.want({"kind": "long", "arms": arms}, posted, posted + dt.timedelta(hours=20)) == "versus"
        assert thumbs.want({"kind": "long", "arms": arms}, posted, posted + dt.timedelta(days=11)) is None
        # switches made a few minutes after each Pacific midnight (08:00 UTC)
        log = [[(dt.datetime(2026, 12, 1 + i, 8, 5, tzinfo=UTC)).isoformat(), arms[i % 2]] for i in range(1, 10)]
        reach = {"videos": {}}
        for k in range(3):
            v, rows = fake_video(root, f"2026-12-0{k + 1}l", posted + dt.timedelta(days=k * 0), arms if k % 2 == 0
                                 else arms[::-1], [[a, s if k % 2 == 0 else arms[1 - arms.index(s)]] for a, s in log],
                                 {"question": 0.040, "versus": 0.052})
            reach["videos"][v] = rows
        json.dump(reach, open(thumbs.REACH, "w"))
        now = dt.datetime(2026, 12, 12, tzinfo=UTC)
        r = json.load(open(os.path.join(root, "videos", "2026-12-01l", "result.json")))
        days = thumbs.day_styles(r["thumb_test"], r["posted_at"], now)
        assert days["2026-12-02"] == "versus" and days["2026-12-03"] == "question", days
        assert "2026-12-01" not in days   # launch day: the first style was up < 80 % of that Pacific day
        rep = thumbs.evaluate()
        assert rep["long"]["verdict"] == "win", rep["long"]
        st = thumbs.load_state()
        assert st["long"]["champion"] == "versus" and "question" in st["long"]["challengers"], st["long"]
        # clickbait guard: more clicks but viewers leave much sooner -> not promoted
        shutil.rmtree(os.path.join(root, "videos")); os.remove(thumbs.STATE)
        reach = {"videos": {}}
        v, rows = fake_video(root, "2026-12-01l", posted, arms, log, {"question": 0.04, "versus": 0.06},
                             impr=5000, avd=(300, 150))
        reach["videos"][v] = rows
        json.dump(reach, open(thumbs.REACH, "w"))
        rep = thumbs.evaluate()
        assert rep["long"]["verdict"] != "win", rep["long"]
        print("thumbs ok")
    finally:
        shutil.rmtree(root)


if __name__ == "__main__":
    main()
