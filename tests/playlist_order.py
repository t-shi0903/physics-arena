"""Offline check of pipeline/playlists.place(): a fake YouTube playlist ends up in the wanted order."""
import os
import random
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline"))
fake = types.ModuleType("youtube")
STORE = []
calls = {"n": 0}


def insert_playlist_item(pid, vid, pos):
    calls["n"] += 1
    STORE.insert(pos, {"id": "i" + vid, "videoId": vid})
    return "i" + vid


def move_playlist_item(iid, pid, vid, pos):
    calls["n"] += 1
    cur = next(i for i in STORE if i["id"] == iid)
    STORE.remove(cur)
    STORE.insert(pos, cur)


fake.insert_playlist_item, fake.move_playlist_item = insert_playlist_item, move_playlist_item
sys.modules["youtube"] = fake
import playlists  # noqa: E402

for trial in range(200):
    rng = random.Random(trial)
    order = [f"v{k}" for k in range(rng.randint(1, 12))]
    present = [v for v in order if rng.random() < 0.6] + ["sched1"] * (rng.random() < 0.5)
    rng.shuffle(present)
    STORE[:] = [{"id": "i" + v, "videoId": v} for v in present]
    for v in order:
        assert playlists.place("x", "p", order, v, list(STORE), playlists.Budget(10 ** 6)) is not None
    got = [i["videoId"] for i in STORE if i["videoId"] != "sched1"]
    assert got == order, (trial, got, order)
    calls["n"] = 0   # idempotent: a second pass changes nothing
    for v in order:
        playlists.place("x", "p", order, v, list(STORE), playlists.Budget(10 ** 6))
    assert calls["n"] == 0, trial
print("playlist ordering OK")
