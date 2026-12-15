"""Apply channel branding (description, keywords, language, banner) via the YouTube Data API.
Run by .github/workflows/ops-branding.yml when ops/branding/apply.json changes. The icon (profile picture)
cannot be set through the API; the owner uploads ops/branding/icon.png in YouTube Studio."""
import json
import os
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import youtube  # noqa: E402

API = "https://www.googleapis.com/youtube/v3"


def main():
    # BRANDING_CFG: another channel's config (Physics Lab 3D: ops/branding/lab3d/apply.json, run with its own token)
    cfg = json.load(open(os.path.join(ROOT, os.environ.get("BRANDING_CFG") or "ops/branding/apply.json")))
    tok = youtube.access_token()
    h = {"Authorization": f"Bearer {tok}"}
    r = requests.get(f"{API}/channels", params={"part": "brandingSettings", "mine": "true"}, headers=h, timeout=30)
    youtube.check(r)
    ch = r.json()["items"][0]
    bs = ch["brandingSettings"]
    c = bs.setdefault("channel", {})
    c["description"] = cfg["description"]
    c["keywords"] = cfg["keywords"]
    c["defaultLanguage"] = cfg.get("defaultLanguage", "en")
    if cfg.get("banner"):
        with open(os.path.join(ROOT, cfg["banner"]), "rb") as f:
            br = requests.post("https://www.googleapis.com/upload/youtube/v3/channelBanners/insert",
                               params={"uploadType": "media"}, headers={**h, "Content-Type": "image/png"},
                               data=f.read(), timeout=120)
        youtube.check(br)
        bs.setdefault("image", {})["bannerExternalUrl"] = br.json()["url"]
    body = {"id": ch["id"], "brandingSettings": bs}
    u = requests.put(f"{API}/channels", params={"part": "brandingSettings"},
                     headers={**h, "Content-Type": "application/json"}, data=json.dumps(body), timeout=60)
    youtube.check(u)
    out = u.json()["brandingSettings"]
    print(json.dumps({"title": out["channel"].get("title"), "description": out["channel"].get("description")[:80],
                      "keywords": out["channel"].get("keywords"), "banner": bool(out.get("image"))}, ensure_ascii=False))


if __name__ == "__main__":
    main()
