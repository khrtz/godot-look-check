"""Measurements and figures for the README, all from the demo scene (CC0 assets).

    python scripts/fetch_assets.py
    python scripts/make_figures.py [--godot PATH] [--skip-runs]

Runs look-check on the demo (normal, five deliberately broken variants, the Compatibility
renderer, a timing pass) into out/figures/, writes the numbers to docs/measurements.json and the
figures to docs/images/:

- hero.png        the HTML report of a run with one passing and two failing shots (headless Edge
                  or Chrome screenshot; no window is shown)
- baseline_diff.png  approved baseline, this run, CIEDE2000 heatmap (a moved rock)
- metrics.png     luma histogram against the target band, clipped pixels, colour temperature
- pipeline.png    the stages
- demo_shots.png  the three approved demo shots
"""
from __future__ import annotations

import argparse
import copy
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from look_check import load_config, measure  # noqa: E402
from look_check.compare import compare  # noqa: E402
from look_check.config import config_from_dict  # noqa: E402
from look_check.pipeline import run  # noqa: E402

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

CONFIG = os.path.join(ROOT, "demo", "look_check.toml")
OUT = os.path.join(ROOT, "out", "figures")
IMG = os.path.join(ROOT, "docs", "images")
MEAS = os.path.join(ROOT, "docs", "measurements.json")
ACCENT = "#1859d1"
GREY = "#8a8f98"
FAIL = "#c62828"
BREAKS = ["overexposed", "underexposed", "warm_cast", "blurry", "moved_rock"]


def _raw() -> dict:
    with open(CONFIG, "rb") as f:
        return tomllib.load(f)


def _cfg(raw: dict, **ov):
    raw = copy.deepcopy(raw)
    raw.setdefault("paths", {})["out"] = os.path.relpath(OUT, os.path.dirname(CONFIG))
    return config_from_dict(raw, CONFIG, ov)


def _summ(res) -> dict:
    return {
        "exit_code": res.exit_code, "counts": res.counts, "run_dir": os.path.relpath(res.run_dir, ROOT),
        "shots": {s.name: {"status": s.status, "seconds": s.capture.get("seconds"),
                           "metrics": {k: s.metrics.get(k) for k in
                                       ("luma.mean", "contrast.rms", "clip.high", "blocks.dark",
                                        "white.cct_grayworld", "white.cast", "sharpness.laplacian_var",
                                        "hdr.over_1")},
                           "baseline": {k: s.baseline.get("values", {}).get(k)
                                        for k in ("ssim", "ssim.worst_block", "delta_e.p95")},
                           "failed": [c.metric if c.section == "targets" else f"{c.section}:{c.metric}"
                                      for c in s.failed]}
                  for s in res.shots}}


def runs(godot: str) -> dict:
    raw = _raw()
    m: dict = {"godot": "", "adapter": ""}
    log = lambda s: print(s, file=sys.stderr)  # noqa: E731
    r = run(_cfg(raw), godot=godot, log=log)
    m["godot"], m["adapter"] = r.environment["godot"], r.environment["adapter"]
    m["normal"] = _summ(r)
    r2 = run(_cfg(raw), godot=godot, log=log)
    a = os.path.join(r.run_dir, "shots")
    b = os.path.join(r2.run_dir, "shots")
    m["repeat_identical"] = all(
        np.array_equal(np.asarray(Image.open(os.path.join(a, n + ".png"))), np.asarray(Image.open(os.path.join(b, n + ".png"))))
        for n in ("day_wide", "day_spheres", "dusk_wide"))
    m["variants"] = {}
    for brk in BREAKS:
        m["variants"][brk] = _summ(run(_cfg(raw, params={"break": brk}), godot=godot, log=log))
    m["compatibility"] = _summ(run(_cfg(raw, rendering_method="gl_compatibility"), godot=godot, log=log))
    # hero: day_wide with a moved rock and a higher exposure, day_spheres as approved, dusk_wide overexposed
    m["hero"] = hero_run(godot)
    # timing: wall time of the three shots one at a time and three at a time
    m["timing"] = {}
    for jobs in (1, 3):
        t0 = time.time()
        run(_cfg(raw, jobs=jobs), godot=godot)
        m["timing"][f"jobs_{jobs}"] = round(time.time() - t0, 1)
    with open(MEAS, "w", encoding="utf-8", newline="\n") as f:
        json.dump(m, f, indent=2)
        f.write("\n")
    return m


def hero_run(godot: str) -> dict:
    hr = _raw()
    hr["shot"][0]["params"] = {"time": "day", "break": "moved_rock"}
    hr["shot"][0]["set"] = {"WorldEnvironment:environment:tonemap_exposure": 1.05}
    hr["shot"][2]["params"] = {"time": "dusk", "break": "overexposed"}
    return _summ(run(_cfg(hr), godot=godot))


# --- figures -------------------------------------------------------------------------------------

def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 14, "axes.edgecolor": "#888",
                         "axes.spines.top": False, "axes.spines.right": False, "savefig.facecolor": "white",
                         "figure.facecolor": "white"})
    return plt


def hero(m: dict) -> None:
    html = os.path.join(ROOT, m["hero"]["run_dir"], "report.html")
    browsers = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                shutil.which("chromium") or "", shutil.which("google-chrome") or ""]
    exe = next((b for b in browsers if b and os.path.exists(b)), None)
    if not exe:
        print("no Edge/Chrome for the hero screenshot", file=sys.stderr)
        return
    tmp = tempfile.mkdtemp(prefix="lc_hero_")
    shot = os.path.join(tmp, "hero.png")
    uri = "file:///" + html.replace("\\", "/")
    subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--mute-audio",
                    f"--user-data-dir={os.path.join(tmp, 'profile')}", "--force-device-scale-factor=1",
                    "--window-size=1440,1010", f"--screenshot={shot}", uri],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    im = Image.open(shot).convert("RGB")
    im.save(os.path.join(IMG, "hero.png"), optimize=True)
    shutil.rmtree(tmp, ignore_errors=True)


def baseline_diff(m: dict) -> None:
    plt = _plt()
    rd = os.path.join(ROOT, m["variants"]["moved_rock"]["run_dir"])
    cur = os.path.join(rd, "shots", "day_wide.png")
    base = os.path.join(rd, "baseline", "day_wide.png")
    c = compare(cur, base)
    heat = c.heatmap(cur)
    fig, axs = plt.subplots(1, 3, figsize=(16, 3.8), dpi=80)
    titles = ["approved baseline", "this run (one rock moved)", "difference (CIEDE2000, 0-20)"]
    notes = ["demo/baseline/windows-forward_plus/day_wide.png", "same shot, --param break=moved_rock",
             f"SSIM {c['ssim']:.4f} (rule >= 0.995)" + chr(10) + f"worst 32 px block {c['ssim.worst_block']:.2f} (rule >= 0.95)"]
    for ax, im, t, n in zip(axs, [Image.open(base), Image.open(cur), heat], titles, notes):
        ax.imshow(im)
        ax.set_title(t, fontsize=15, loc="left")
        ax.text(0.0, -0.04, n, transform=ax.transAxes, fontsize=12.5, color="#444", va="top")
        ax.set_xticks([]), ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_visible(False)
    fig.subplots_adjust(left=0.005, right=0.995, top=0.9, bottom=0.15, wspace=0.03)
    fig.savefig(os.path.join(IMG, "baseline_diff.png"))
    plt.close(fig)


def metrics_fig(m: dict) -> None:
    plt = _plt()
    fig = plt.figure(figsize=(16, 5.2), dpi=80)
    gs = fig.add_gridspec(1, 3, width_ratios=[1.15, 1.15, 1.0], wspace=0.42)
    # (a) luma histograms against the day target band
    ax = fig.add_subplot(gs[0])
    runs_ = [("approved", m["normal"]["run_dir"], ACCENT, "-"),
             ("overexposed", m["variants"]["overexposed"]["run_dir"], FAIL, "-"),
             ("underexposed", m["variants"]["underexposed"]["run_dir"], "#444444", "--")]
    ax.axvspan(0.38, 0.50, color=ACCENT, alpha=0.13, lw=0)
    top = 0.0
    for label, rd, col, ls in runs_:
        mm = measure(os.path.join(ROOT, rd, "shots", "day_wide.png"))
        x = (np.arange(64) + 0.5) / 64
        y = np.asarray(mm.histogram) * 100
        top = max(top, y.max())
        ax.plot(x, y, color=col, ls=ls, lw=2)
        ax.axvline(mm["luma.mean"], color=col, ls=ls, lw=1.2, alpha=0.8)
        i = int(np.argmax(y))
        ax.text(x[i] + (0.03 if label != "underexposed" else -0.03), y[i] * 0.98,
                f"{label}\nmean {mm['luma.mean']:.3f}", color=col, fontsize=12,
                ha="left" if label != "underexposed" else "right", va="top")
    ax.set_ylim(0, top * 1.28)
    ax.text(0.44, top * 1.25, "day target 0.38-0.50", color=ACCENT, fontsize=12, ha="center", va="top")
    ax.set_xlim(0, 1)
    ax.set_xlabel("luma (Rec.709 weights on sRGB values)")
    ax.set_ylabel("% of pixels")
    ax.set_title("brightness: day_wide histogram vs target", loc="left", fontsize=15)
    # (b) clipped pixels of the overexposed dusk shot (upper right quarter, where the sun is)
    ax = fig.add_subplot(gs[1])
    p = os.path.join(ROOT, m["variants"]["overexposed"]["run_dir"], "shots", "dusk_wide.png")
    a = np.asarray(Image.open(p).convert("RGB")).astype(np.float32) / 255
    clip_all = a.max(-1) >= 250 / 255
    a = a[0:400, 560:1280]
    clip = a.max(-1) >= 250 / 255
    g = (a @ np.array([0.2126, 0.7152, 0.0722]))[..., None] * 0.6 + 0.15
    over = np.repeat(g, 3, -1)
    over[clip] = np.array([0.85, 0.1, 0.1])
    ax.imshow(over)
    ax.set_xticks([]), ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_title(f"clipping: clip.high = {clip_all.mean():.4f} > 0.01", loc="left", fontsize=15)
    ax.text(0.0, -0.04, "overexposed dusk_wide, upper right of the frame:\npixels with a channel >= 250/255 in red",
            transform=ax.transAxes, fontsize=12.5, color="#444", va="top")
    # (c) grey-world colour temperature per shot
    ax = fig.add_subplot(gs[2])
    rows = [("day_wide", m["normal"], (5200, 7200)), ("dusk_wide", m["normal"], (3000, 5600)),
            ("day_wide" + chr(10) + "warm_cast", m["variants"]["warm_cast"], (5200, 7200))]
    for i, (label, src, rng) in enumerate(rows):
        shot = label.split(chr(10))[0]
        k = src["shots"][shot]["metrics"]["white.cct_grayworld"]
        ok = rng[0] <= k <= rng[1]
        ax.plot([rng[0], rng[1]], [i, i], color=ACCENT, alpha=0.22, lw=14, solid_capstyle="butt")
        ax.plot([k], [i], "o", color=ACCENT if ok else FAIL, ms=11)
        ax.text(k, i + 0.28, f"{k:.0f} K", ha="center", fontsize=12.5, color=ACCENT if ok else FAIL)
    ax.set_yticks(range(len(rows)), [r[0] for r in rows], fontsize=12.5)
    ax.set_ylim(-0.6, len(rows) - 0.35)
    ax.set_xlim(2800, 7600)
    ax.axvline(6504, color=GREY, lw=1, ls=":")
    ax.text(6540, -0.5, "D65", color="#666", fontsize=11.5)
    ax.set_xlabel("grey-world CCT (K); band = target")
    ax.set_title("white balance", loc="left", fontsize=15)
    fig.subplots_adjust(left=0.05, right=0.99, top=0.9, bottom=0.2)
    fig.savefig(os.path.join(IMG, "metrics.png"))
    plt.close(fig)


def pipeline_fig() -> None:
    plt = _plt()
    from matplotlib.patches import FancyArrowPatch, Rectangle
    fig, ax = plt.subplots(figsize=(16, 4.6), dpi=80)
    ax.set_xlim(0, 16)
    ax.set_ylim(0, 4.6)
    ax.axis("off")
    boxes = [
        ("look_check.toml", ["shots: camera, params,", "property overrides,", "targets, tolerances"]),
        ("Godot runner", ["SubViewport W x H", "--fixed-fps, seed", "minimized, no focus"]),
        ("measure", ["luma, EV, clipping,", "contrast, colour,", "sharpness, HDR"]),
        ("compare", ["baseline: SSIM, dE00", "reference: Lab, hist.", "diff heatmap"]),
        ("judge", ["result.json + hints", "report.html / .md", "exit 0 / 1 / 2"]),
    ]
    w, h, y, gap = 2.82, 2.0, 1.75, 0.37
    xs = [0.1 + i * (w + gap) for i in range(len(boxes))]
    for i, ((title, lines), x) in enumerate(zip(boxes, xs)):
        col = ACCENT if i in (1, 4) else "#555"
        ax.add_patch(Rectangle((x, y), w, h, fill=False, ec=col, lw=2.2))
        ax.text(x + 0.14, y + h - 0.32, title, fontsize=16, weight="bold", va="center",
                color=ACCENT if i in (1, 4) else "#1d1f23")
        for j, ln in enumerate(lines):
            ax.text(x + 0.14, y + h - 0.85 - j * 0.42, ln, fontsize=13, va="center", color="#333")
        if i < len(boxes) - 1:
            ax.add_patch(FancyArrowPatch((x + w + 0.03, y + h / 2), (x + w + gap - 0.03, y + h / 2),
                                         arrowstyle="-|>", mutation_scale=16, color="#555", lw=1.8))
    ax.text(xs[1], y + h + 0.3, "per shot: PNG (sRGB), EXR + .npy (linear), meta.json (engine, renderer, adapter)",
            fontsize=13, color="#444")
    # loop back under the boxes: judge -> config
    xj = xs[4] + w / 2
    xc = xs[0] + w / 2
    yl = 0.95
    ax.plot([xj, xj, xc], [y - 0.05, yl, yl], color=ACCENT, lw=1.8, ls="--")
    ax.add_patch(FancyArrowPatch((xc, yl), (xc, y - 0.05), arrowstyle="-|>", mutation_scale=16, color=ACCENT,
                                 lw=1.8, ls="--"))
    ax.text((xj + xc) / 2, yl - 0.2, "agent or CI: change the scene, capture, measure, until exit 0.   "
            "Intended change: look-check baseline update --note, then commit", ha="center", va="top",
            fontsize=13, color=ACCENT)
    fig.savefig(os.path.join(IMG, "pipeline.png"), bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)


def demo_shots() -> None:
    d = os.path.join(ROOT, "demo", "baseline", "windows-forward_plus")
    ims = [Image.open(os.path.join(d, n + ".png")).convert("RGB") for n in ("day_wide", "day_spheres", "dusk_wide")]
    w, h = 640, 360
    sheet = Image.new("RGB", (w * 3 + 8, h), "white")
    for i, im in enumerate(ims):
        sheet.paste(im.resize((w, h), Image.LANCZOS), (i * (w + 4), 0))
    sheet.save(os.path.join(IMG, "demo_shots.png"), optimize=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--godot", default="")
    ap.add_argument("--skip-runs", action="store_true", help="reuse docs/measurements.json and out/figures/")
    ap.add_argument("--only-hero", action="store_true", help="re-run only the hero run")
    a = ap.parse_args()
    os.makedirs(IMG, exist_ok=True)
    if a.skip_runs or a.only_hero:
        with open(MEAS, encoding="utf-8") as f:
            m = json.load(f)
    else:
        m = runs(a.godot)
    if a.only_hero:
        m["hero"] = hero_run(a.godot)
        with open(MEAS, "w", encoding="utf-8", newline="\n") as f:
            json.dump(m, f, indent=2)
            f.write("\n")
    hero(m)
    baseline_diff(m)
    metrics_fig(m)
    pipeline_fig()
    demo_shots()
    print(json.dumps({k: m[k] for k in ("godot", "adapter", "repeat_identical", "timing")}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
