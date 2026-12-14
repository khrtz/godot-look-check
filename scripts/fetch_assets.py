"""Download the CC0 Poly Haven files the demo scene uses into demo/assets/ (not tracked by git).

    python scripts/fetch_assets.py

Files are fetched through the Poly Haven API (https://api.polyhaven.com) and checked against the
md5 it lists. All Poly Haven assets are CC0. Already present files with the right md5 are kept.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEST = os.path.join(ROOT, "demo", "assets")
UA = {"User-Agent": "godot-look-check-demo/0.1"}

# (asset id, kind, [(map, format)], resolution)
ASSETS = [
    ("kloofendal_48d_partly_cloudy_puresky", "hdri", [("hdri", "hdr")], "1k"),
    ("venice_sunset", "hdri", [("hdri", "hdr")], "1k"),
    ("coast_sand_rocks_02", "tex", [("Diffuse", "jpg"), ("nor_gl", "jpg"), ("arm", "jpg")], "1k"),
    ("rock_face_03", "tex", [("Diffuse", "jpg"), ("nor_gl", "jpg"), ("arm", "jpg")], "1k"),
]
NAMES = {"hdri": "{id}_{res}.hdr", "Diffuse": "{id}_diff_{res}.jpg", "nor_gl": "{id}_nor_gl_{res}.jpg",
         "arm": "{id}_arm_{res}.jpg"}


def _get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def main() -> int:
    os.makedirs(DEST, exist_ok=True)
    for aid, _kind, maps, res in ASSETS:
        files = json.loads(_get(f"https://api.polyhaven.com/files/{aid}"))
        for m, fmt in maps:
            info = files[m][res][fmt]
            name = NAMES[m].format(id=aid, res=res)
            path = os.path.join(DEST, name)
            if os.path.exists(path):
                with open(path, "rb") as f:
                    if hashlib.md5(f.read()).hexdigest() == info["md5"]:
                        print("ok   ", name)
                        continue
            data = _get(info["url"])
            if hashlib.md5(data).hexdigest() != info["md5"]:
                print("md5 mismatch:", name, file=sys.stderr)
                return 1
            with open(path, "wb") as f:
                f.write(data)
            print("got  ", name, f"{len(data) / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
