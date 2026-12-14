"""Approved baselines: one image per shot and profile, a sidecar JSON, and an append-only history.

Layout under the config's ``[paths] baseline`` folder::

    <profile>/<shot>.png     the approved frame (profile = "<os>-<rendering method>", e.g.
                             windows-forward_plus; frames from another GPU path are not comparable)
    <profile>/<shot>.json    what it was made from: engine version, adapter, config hash, the git
                             commit of the source tree, the metrics, the note given when approving
    history.jsonl            one line per update (also kept when the images are not committed)

Commit the baseline files together with the change that made them; ``look-check baseline log``
then reads, from git, every commit that changed a shot's baseline and the note and numbers in the
sidecar at that commit, so a change in the look can be traced to the commit that approved it.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Dict, List, Optional

KEY_METRICS = ("luma.mean", "exposure.ev", "clip.high", "white.cct_grayworld", "contrast.rms")


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _git(args: List[str], cwd: str) -> Optional[str]:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
    except OSError:
        return None
    return r.stdout if r.returncode == 0 else None


def git_state(cwd: str) -> Dict[str, object]:
    """{"commit": full hash or None, "dirty": bool, "branch": str}."""
    commit = _git(["rev-parse", "HEAD"], cwd)
    if commit is None:
        return {"commit": None, "dirty": False, "branch": ""}
    status = _git(["status", "--porcelain", "--untracked-files=no"], cwd) or ""
    branch = (_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd) or "").strip()
    return {"commit": commit.strip(), "dirty": bool(status.strip()), "branch": branch}


def profile_of(meta: Dict) -> str:
    os_name = str(meta.get("os", "unknown")).lower().replace(" ", "")
    return f"{os_name}-{meta.get('rendering_method', 'unknown')}"


@dataclass
class BaselineEntry:
    png: str
    sidecar: Dict


def baseline_paths(baseline_dir: str, profile: str, shot: str) -> tuple:
    d = os.path.join(baseline_dir, profile)
    return os.path.join(d, shot + ".png"), os.path.join(d, shot + ".json")


def load(baseline_dir: str, profile: str, shot: str) -> Optional[BaselineEntry]:
    png, js = baseline_paths(baseline_dir, profile, shot)
    if not os.path.exists(png):
        return None
    side: Dict = {}
    if os.path.exists(js):
        with open(js, encoding="utf-8") as f:
            side = json.load(f)
    return BaselineEntry(png=png, sidecar=side)


def update(baseline_dir: str, profile: str, shot: str, png: str, meta: Dict, metrics: Dict[str, float],
           config_hash: str, note: str, source_dir: str, run_id: str = "",
           ssim_vs_previous: Optional[float] = None) -> Dict:
    """Copy ``png`` in as the approved baseline of ``shot`` and record why. Returns the sidecar."""
    dst_png, dst_js = baseline_paths(baseline_dir, profile, shot)
    os.makedirs(os.path.dirname(dst_png), exist_ok=True)
    prev = load(baseline_dir, profile, shot)
    prev_sha = prev.sidecar.get("image_sha256") if prev else None
    shutil.copyfile(png, dst_png)
    g = git_state(source_dir)
    now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()
    engine = meta.get("engine", {})
    side = {
        "shot": shot,
        "profile": profile,
        "image_sha256": sha256(dst_png),
        "previous_sha256": prev_sha,
        "updated_at": now,
        "note": note,
        "source_commit": g["commit"],
        "source_dirty": g["dirty"],
        "run_id": run_id,
        "config_hash": config_hash,
        "godot": engine.get("string", ""),
        "godot_hash": engine.get("hash", ""),
        "rendering_method": meta.get("rendering_method", ""),
        "rendering_driver": meta.get("rendering_driver", ""),
        "adapter": meta.get("adapter", ""),
        "size": meta.get("size"),
        "frames": meta.get("frames"),
        "fixed_fps": meta.get("fixed_fps"),
        "seed": meta.get("seed"),
        "ssim_vs_previous": ssim_vs_previous,
        "metrics": {k: round(float(v), 6) for k, v in metrics.items()},
    }
    with open(dst_js, "w", encoding="utf-8", newline="\n") as f:
        json.dump(side, f, indent=2, sort_keys=False)
        f.write("\n")
    hist = {k: side[k] for k in ("updated_at", "profile", "shot", "image_sha256", "previous_sha256", "note",
                                 "source_commit", "source_dirty", "config_hash", "godot", "adapter",
                                 "ssim_vs_previous")}
    hist["metrics"] = {k: side["metrics"][k] for k in KEY_METRICS if k in side["metrics"]}
    with open(os.path.join(baseline_dir, "history.jsonl"), "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(hist, sort_keys=False) + "\n")
    return side


def log(baseline_dir: str, profile: str, shot: str) -> List[Dict]:
    """Every git commit that changed the shot's baseline image, newest first, with the sidecar's
    note and key metrics at that commit. Uncommitted changes come first as commit "(working tree)"."""
    png, js = baseline_paths(baseline_dir, profile, shot)
    d = os.path.dirname(png)
    out: List[Dict] = []
    top = _git(["rev-parse", "--show-toplevel"], d if os.path.isdir(d) else baseline_dir)
    if top is None:
        side = load(baseline_dir, profile, shot)
        if side:
            out.append({"commit": "(no git)", **_summary(side.sidecar)})
        return out
    top = top.strip()
    rel_png = os.path.relpath(png, top).replace(os.sep, "/")
    rel_js = os.path.relpath(js, top).replace(os.sep, "/")
    status = _git(["status", "--porcelain", "--", rel_png, rel_js], top) or ""
    if status.strip() and os.path.exists(js):
        with open(js, encoding="utf-8") as f:
            out.append({"commit": "(working tree)", "date": "", "subject": "", **_summary(json.load(f))})
    raw = _git(["log", "--format=%H%x09%ad%x09%an%x09%s", "--date=short", "--", rel_png], top) or ""
    for line in raw.splitlines():
        parts = line.split("\t", 3)
        if len(parts) < 4:
            continue
        h, date, author, subject = parts
        side_txt = _git(["show", f"{h}:{rel_js}"], top)
        side = json.loads(side_txt) if side_txt else {}
        out.append({"commit": h, "date": date, "author": author, "subject": subject, **_summary(side)})
    return out


def _summary(side: Dict) -> Dict:
    m = side.get("metrics", {})
    return {
        "note": side.get("note", ""),
        "source_commit": side.get("source_commit"),
        "source_dirty": side.get("source_dirty"),
        "godot": side.get("godot", ""),
        "adapter": side.get("adapter", ""),
        "ssim_vs_previous": side.get("ssim_vs_previous"),
        "image_sha256": side.get("image_sha256", ""),
        "metrics": {k: m[k] for k in KEY_METRICS if k in m},
    }
