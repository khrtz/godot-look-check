<h1 align="center">godot-look-check</h1>

<h3 align="center">A measurement harness for the look of Godot 4 scenes: capture from fixed cameras, measure the frame, and judge it against target ranges and approved baselines.</h3>

<p align="center">
  <a href="README.md">日本語</a> ・ English
</p>

<p align="center">
  <img alt="license MIT" src="https://img.shields.io/badge/license-MIT-1859d1?style=flat-square">
  <img alt="Godot 4.7" src="https://img.shields.io/badge/Godot-4.7-478cbf?style=flat-square">
  <img alt="Python 3.10-3.13" src="https://img.shields.io/badge/Python-3.10%E2%80%933.13-666666?style=flat-square">
</p>

> **Status: work in progress** — capture, metrics, judging, baseline management and the CI parts are in place, and capture-to-verdict runs on Windows (Vulkan, Forward+) and on GitHub Actions Linux (xvfb with Mesa llvmpipe, Compatibility) ([measurements](#capturing-in-linux-ci)).

<p align="center">
  <img src="docs/images/hero.png" alt="The look-check HTML report. day_wide FAIL: baseline, this run and the difference heatmap, each rule with its value and a hint, the luma histogram against the target band" width="960">
</p>

<p align="center"><sub>A real HTML report of the demo scene (made by <code>scripts/make_figures.py</code>). In this run one rock was moved and the exposure raised: the mean luma of 0.540 is outside the day target of 0.38–0.50 and the SSIM against the baseline dropped, so the shot fails. The moved rock lights up in the heatmap, and the hint column says roughly what to change ("lower exposure by about 0.64 EV").</sub></p>

---

A tool for ending "it looks dark", "a bit yellow" or "it was better before" with numbers.
It captures the same scene at the same resolution, the same frame and the same random seed, measures named metrics (`luma.mean`, `clip.high`, `white.cct_grayworld`, ...), and decides pass or fail from the ranges written in a config file and the difference from the image approved earlier. Results come back as JSON and an exit code, so people, AI agents and CI can all run "change → capture → measure".

- **Capture** (Godot side, `addons/look_check/`): the scene goes into a SubViewport of a fixed size; animation and physics step at a fixed fps before one frame is taken. Writes a PNG and the linear HDR frame (EXR and a NumPy `.npy`). The window starts minimized and unfocusable; nothing appears on the desktop.
- **Analysis** (Python, NumPy and Pillow only): luminance, exposure, clipped highlights and crushed blacks, contrast, saturation, colour temperature and cast, sharpness, HDR. Between images: SSIM, CIEDE2000, Lab differences, histogram distances, a difference heatmap. LPIPS as an optional extra.
- **Judging**: per-shot target ranges and tolerances against the baseline in TOML or JSON. Pass/fail, reasons and a hint of what to change go to `result.json`, HTML and Markdown; the exit code is 0 / 1 / 2.
- **Baselines**: approved images are stored with the Godot version, GPU, config hash, git commit and a note; `look-check baseline log` traces which commit changed the look.

## What it solves

| Problem | Usual approach | look-check |
| --- | --- | --- |
| "Too dark" / "too bright" never gets settled | adjust by eye | judge mean and percentiles of luma against a target range (e.g. 0.38–0.50 for day), and estimate how many EV to move when outside |
| Every capture differs (window size, elapsed time, physics) | manual screenshots | SubViewport at a fixed size, `--fixed-fps` frame stepping, fixed seed. Same machine, same image (two captures of three shots matched bit for bit) |
| Image diff tools do not know exposure or colour temperature | pixel difference only | both pixel differences (SSIM, CIEDE2000) and differences of look metrics (`delta.luma.mean`, ...) |
| A mean SSIM passes even when a prop has moved | an SSIM threshold | also the minimum over 32 px blocks (`ssim.worst_block`): moving one rock keeps the mean at 0.990 while the worst block drops to 0.144 |
| Every capture opens a Godot window and steals focus | an off-screen position (Godot moves it back) | start minimized and unfocusable, and the runner draws itself (`RenderingServer.force_draw`). In 181 samples the foreground window never changed |
| An AI agent cannot judge whether the look got better | show it the picture and ask | pass/fail, per-rule values and machine-readable suggestions (`suggest.exposure_ev`) in JSON |
| Nobody knows when or why the look changed | dig through the commit history | each baseline carries its commit, Godot version, GPU and note; `baseline log` reads the history from git |

## Installation

```bash
pip install git+https://github.com/khrtz/godot-look-check
```

On the Godot side, copy `addons/look_check/` into your project's `addons/` (no plugin to enable: the runner scene is only started for captures).

```bash
git clone https://github.com/khrtz/godot-look-check
cp -r godot-look-check/addons/look_check <your-project>/addons/
```

Verified with Godot 4.7 (official stable); earlier versions are untested. The Godot executable is taken from `--godot`, the config's `[capture] godot`, `$GODOT`, then `PATH`. Python 3.10–3.13.

To run the demo, open this repository and fetch the CC0 assets (two Poly Haven HDRIs and two texture sets, 9 MB):

```bash
python scripts/fetch_assets.py
look-check run -c demo/look_check.toml
```

## Minimal example

### Config

`demo/look_check.toml` (excerpt):

```toml
[project]
path = ".."                          # folder with project.godot
scene = "res://demo/demo.tscn"

[capture]
width = 1280
height = 720
fps = 30                             # one frame = 1/30 s
frames = 90                          # step 3 s before the capture
seed = 1
hdr = true
jobs = 3                             # Godot processes at a time

[paths]
baseline = "baseline"
out = "../out/look-check"

[defaults.targets]                   # for every shot
"clip.high" = { max = 0.01 }
"blocks.dark" = { max = 0.02 }

[defaults.baseline]
ssim = { min = 0.995 }
"ssim.worst_block" = { min = 0.95 }
"delta_e.p95" = { max = 2.0 }

[[shot]]
name = "day_wide"
camera = "Cameras/Wide"              # a Camera3D in the scene
params = { time = "day" }            # passed to the scene's look_check_apply(params)
[shot.targets]
"luma.mean" = [0.38, 0.50]
"white.cct_grayworld" = [5200, 7200]

[[shot]]
name = "dusk_wide"
camera = "Cameras/Wide"
params = { time = "dusk" }
[shot.targets]
"luma.mean" = [0.30, 0.42]
[shot.reference]                     # a reference image you supply (not in the repository)
image = "refs/dusk_reference.png"
"delta.luma.mean" = { abs_max = 0.08 }
```

### Running

Real output of a deliberately overexposed variant (`--param break=overexposed`), shortened:

```
$ look-check run -c demo/look_check.toml --shot day_wide --param break=overexposed
look-check: FAIL  0 pass, 1 fail, 0 error  (profile windows-forward_plus)
  day_wide             fail
      contrast.rms = 0.0789 (expected >= 0.08): below 0.08
        -> too flat: stronger key light against fill, less fog/haze, more SSAO
      luma.mean = 0.6647 (expected 0.38..0.5): above 0.5
        -> lower exposure (or the key/fill light) by about 1.30 EV (estimate through the sRGB curve; ...)
      ssim = 0.9336 (expected >= 0.995): below 0.995
        -> the frame differs from the approved baseline; open the diff heatmap. If the change is
           intended, approve it: look-check baseline update --shot day_wide --note "why"
      ...
report: out/look-check/20261214-005601-e128b2d7/report.html
$ echo $?
1
```

Each run creates `out/look-check/<time>-<commit>/` with `shots/` (PNG, EXR, `.npy`, meta.json, the Godot log), `diff/` (heatmaps), `result.json`, `report.html`, `report.md` and `summary.md` (for a PR comment).

### From Python

```python
from look_check import measure, compare

m = measure("demo/baseline/windows-forward_plus/day_wide.png")
m["luma.mean"], m["exposure.ev"], m["white.cct_grayworld"]
# (0.4688, 0.0162, 5785.1)

c = compare("this_run.png", "baseline.png")           # same framing: SSIM, CIEDE2000, maps
c["ssim"], c["ssim.worst_block"], c["delta_e.p95"]
c.heatmap("this_run.png").save("diff.png")

r = compare("this_run.png", "my_reference.png", pixelwise=False)   # other picture: distributions only
r["delta.luma.mean"], r["hist.emd"], r["lab.db"]
```

Commands for image files alone (no Godot needed):

```
$ look-check measure shot.png --rule luma.mean=0.38:0.50 --json
$ look-check compare shot.png baseline.png --heatmap diff.png --rule ssim=0.99:
$ look-check list-metrics
```

## API

| Name | Purpose |
| --- | --- |
| `measure(image, hdr=None, params=MetricParams())` → `Measurement` | metrics of one frame: `values` (named floats), `histogram` (64 luma bins) |
| `compare(image, other, pixelwise=True)` → `Comparison` | comparison of two frames; `pixelwise=False` accepts references of another size or framing; `.heatmap()` |
| `load_config(path, overrides)` → `Config` | read a config; unknown metric names and keys raise a `ConfigError` that names them |
| `run(cfg, godot="", jobs=None)` → `RunResult` | capture → measure → compare → judge → reports; `exit_code`, `to_dict()` |
| `check_rules(values, rules, section)` → `[Check]` | apply rules; a `Check` has `ok`, `message`, `hint`, `suggest` |
| `MetricParams`, `CompareParams` | tuning values (block size, clipping thresholds, SSIM window ...), with the reasons for the defaults in comments |

Commands: `look-check run | capture | measure | compare | baseline update | baseline log | list-metrics`.

Exit codes: **0** everything passed, **1** a rule failed, **2** a shot's capture failed (or a required reference is missing), **3** usage or config error.

### Shots

| Key | Meaning |
| --- | --- |
| `camera` | NodePath of a Camera3D in the scene |
| `position`, `look_at`, `rotation_degrees`, `fov`, `near`, `far` | place the camera (a new one when there is no `camera`) |
| `params` | values for the scene. The scene root and nodes in the group `look_check` that have `look_check_apply(params: Dictionary)` get it after `_ready`, before the first frame; `params.seed` and `params.shot` are included. `get_meta("look_check_params")` reads them inside `_ready` |
| `set` | property overrides as `NodePath:property`, e.g. `"WorldEnvironment:environment:tonemap_exposure" = 0.8`; arrays become the property's type (Color, Vector3). Applied after `look_check_apply` |
| `frames` | another frame count for this shot |
| `targets`, `baseline`, `reference` | rules: `[min, max]` or `{ min, max, abs_max }` |

`--param key=value` and `--set Node:prop=value` on the command line apply to every shot, to try values without editing the config.

## Metrics

| Name | Meaning |
| --- | --- |
| `luma.mean / median / p01…p99 / std` | Rec.709 weights (0.2126, 0.7152, 0.0722) on the sRGB-encoded values: close to perceived brightness; targets are written in this unit |
| `lum.mean`, `lum.log_avg` | mean and log-average of the linear BT.709 relative luminance Y |
| `exposure.ev` | log2(log-average Y / 0.18): 0 = average at mid grey, +1 = one stop brighter |
| `clip.high`, `clip.low` | share of pixels whose brightest channel is ≥ 250/255 (blown) or ≤ 5/255 (crushed) |
| `blocks.dark`, `blocks.bright` | share of 40×40 px blocks with mean luma < 0.08 (large black areas) or > 0.92 |
| `contrast.rms`, `contrast.dynamic_range_ev`, `contrast.local` | standard deviation of luma, stops between the 1 % and 99 % of Y, mean local standard deviation in 15 px windows |
| `color.saturation`, `color.chroma`, `color.L / a / b` | HSV saturation, CIELAB chroma C* and means |
| `white.cct_grayworld`, `white.cct_whitepatch` | correlated colour temperature (McCamy) of the mean linear colour (grey world) and of the brightest 2 % |
| `white.cast_a`, `white.cast_b`, `white.cast`, `white.rg`, `white.bg` | a*, b* of the mean colour at L* 50 and their length (cast), R/G, B/G |
| `sharpness.laplacian_var`, `sharpness.tenengrad` | variance of the Laplacian, mean squared Sobel gradient (both × 1000) |
| `hdr.max / p99 / log_avg / over_1 / dynamic_range_ev` | from the linear HDR frame (after exposure, before the tonemapper) |

Comparison (for `baseline` and `reference` rules): `ssim`, `ssim.worst_block`, `delta_e.mean / p95 / worst_block`, `changed` (share of pixels with CIEDE2000 > 5), `lab.dL / da / db / dL_std`, `hist.emd / chi2 / bhattacharyya / intersection`, `lpips` (extra), `delta.<metric>` (this run minus the other). All documented in `look-check list-metrics`.

<p align="center"><img src="docs/images/metrics.png" alt="Left: luma histograms of the day shot. Approved mean 0.469 inside the target band 0.38-0.50, overexposed 0.665, underexposed 0.293. Middle: clipped pixels of the overexposed dusk shot in red, clip.high 0.0113. Right: grey-world colour temperature: day 5785 K, dusk 5331 K, warm-cast day 4618 K outside its band" width="960"></p>

<p align="center"><sub>What the metrics see. Left: luma histograms of the day shot and the target band. Middle: clipped pixels (red) in the overexposed dusk shot. Right: grey-world colour temperature per shot with the target bands. All measured on the demo.</sub></p>

## Baselines

```
demo/baseline/
  windows-forward_plus/          # profile = <OS>-<rendering method>; not compared across GPU paths
    day_wide.png                 # the approved frame
    day_wide.json                # Godot version, GPU, config hash, commit, note, metrics
  history.jsonl                  # one line per update (append only)
```

Procedure:

1. `look-check run -c look_check.toml` fails. Look at the heatmap and numbers in the report.
2. If the change is intended, approve it. A shot outside its targets cannot be approved without `--force`.

   ```bash
   look-check baseline update -c look_check.toml --shot day_wide --note "sun 5 degrees lower"
   ```

3. Commit the scene change and the baseline images together. In the PR, GitHub's image diff shows the baseline change and the look-check comment shows the numbers; review approves.
4. Later, `look-check baseline log` lists the commits that changed each baseline, newest first, with the note and numbers of that time (it reads the sidecar JSON with `git show <commit>:`).

```
$ look-check baseline log -c demo/look_check.toml --shot day_wide
windows-forward_plus / day_wide
  eb5bb6efd1   2026-12-14 luma 0.469  ssim-prev -  feat: capture add-on, ...  [first baseline of the demo]
```

Baselines are kept per profile (`windows-forward_plus`, `linux-gl_compatibility`, ...). When the Godot version, GPU or shot settings differ from those at approval, the report warns (it does not fail). Repositories with many images can put `**/baseline/**/*.png` in Git LFS.

## Using it in an agent loop

An agent only needs this contract:

- Run `look-check run -c look_check.toml --json -q` and read the JSON on stdout (logs go to stderr).
- `exit_code` 0: done. 1: read `message`, `hint` and `suggest` in `shots[].failed[]` and change something. 2: read `shots[].capture.error` and `<shot>.log`.
- Only for an intended change: `look-check baseline update --shot ... --note ...`; a shot outside its targets cannot be approved.

`examples/agent_loop.py` fixes the exposure with nothing but this contract (the one value it changes is the demo's exposure, passed with `--set`). Real output:

```
$ python examples/agent_loop.py --start-exposure 2.0
step 1: exposure 2.000  luma.mean 0.670  exit 1  failed targets: ['contrast.rms', 'luma.mean']
step 2: exposure 0.802  luma.mean 0.483  exit 0  failed targets: none
targets met
```

The first `suggest.exposure_ev` (−1.32 EV, estimated through the sRGB curve only) put the second capture inside the target. The AgX tonemapper compresses the top end, so the estimate is a first step: always capture and measure again.

Main fields of `result.json`:

```json
{
  "schema": "look-check/result/1",
  "ok": false, "exit_code": 1,
  "counts": {"pass": 0, "fail": 1, "error": 0},
  "profile": "windows-forward_plus",
  "environment": {"godot": "4.7-stable (official)", "adapter": "...", "git": {"commit": "...", "dirty": false}},
  "shots": [{
    "name": "day_wide", "status": "fail",
    "metrics": {"luma.mean": 0.6647, "...": 0},
    "failed": [{"section": "targets", "metric": "luma.mean", "value": 0.6647, "expected": "0.38..0.5",
                "hint": "lower exposure ... by about 1.30 EV ...", "suggest": {"exposure_ev": -1.3}}],
    "baseline": {"status": "compared", "values": {"ssim": 0.9336, "...": 0}},
    "files": {"current": "shots/day_wide.png", "baseline": "baseline/day_wide.png", "diff": "diff/day_wide.png"}
  }],
  "next_steps": ["day_wide: luma.mean: lower exposure ..."]
}
```

## Using it in CI

Reusable workflow (in the calling repository):

```yaml
jobs:
  look:
    uses: khrtz/godot-look-check/.github/workflows/look-check.yml@main
    with:
      config: look_check.toml
      rendering-method: gl_compatibility   # GPU-less runners: Mesa llvmpipe
      pre-run: python tools/fetch_assets.py
    permissions:
      contents: read
      pull-requests: write
```

Or the composite action in your own steps:

```yaml
- uses: actions/checkout@v4
- uses: khrtz/godot-look-check@main
  with:
    config: look_check.toml
    godot-version: 4.7-stable
    comment: "true"        # comment the result table on the PR (updates the same comment)
    fail-on: fail          # fail | error | never
```

The action installs Python and look-check, xvfb and Mesa, downloads and caches the official Godot build, runs `xvfb-run look-check run --window normal`, writes `summary.md` to the job summary, uploads the captures, heatmaps and HTML report as an artifact, comments a table on the PR (shot, result, mean luma, SSIM against the baseline, ΔE00, first failure), and fails the step by exit code.

CI baselines are made in the CI profile (e.g. `linux-gl_compatibility`): download the artifact, approve it with `look-check baseline update --run <artifact folder> --all --note ...`, and commit.

## How it works

<p align="center"><img src="docs/images/pipeline.png" alt="Stages: look_check.toml, Godot runner (SubViewport, fixed fps, seed, minimized), measure, compare, judge (result.json, reports, exit code). A dashed line from judge back to the config: an agent or CI changes the scene and captures again" width="960"></p>

1. **One Godot process per shot**: `godot --path <project> --fixed-fps <fps> --disable-vsync --audio-driver Dummy res://addons/look_check/runner.tscn -- --look-check-job=<job.json>`, up to `jobs` at a time. A shot that crashes or times out is recorded as an error and the others go on.
2. **The window**: for the duration of the capture an `override.cfg` sits next to `project.godot` (`display/window/size/mode=1` minimized, `no_focus`, 64×64). Godot does not draw a minimized window, so the runner calls `RenderingServer.force_draw(true, delta)` at the end of each frame. A user's `override.cfg` is moved aside, extended and restored. A lock file keeps two look-check runs from editing it at once; a stale lock (its process gone) is cleaned up by the next run.
3. **The scene** goes into a SubViewport of the given size; the runner copies the project's MSAA, screen-space AA, TAA, 3D scaling and similar settings onto it. Then `seed(seed)`, `Engine.physics_ticks_per_second = fps`, `look_check_apply(params)`, property overrides, the camera, and `frames` stepped frames.
4. **HDR**: with `hdr = true`, the same World3D is also drawn into a second SubViewport (`use_hdr_2d`) by a camera whose environment uses the linear tonemapper. The linear values of the same frame go to EXR and `.npy` (float16). The `.npy` is written from GDScript, so Python needs no EXR library.
5. **Records**: `meta.json` holds the Godot version and hash, rendering method and driver, GPU, OS, fps, seed, camera, overridden properties; `result.json` the per-shot config hash and the git commit and dirty flag.
6. **Measuring, comparing, judging** happen in Python: pixel-wise against a baseline (same framing), distributions only against a reference.

## Measurements

Conditions: Windows 11, NVIDIA GeForce RTX 3080, Godot 4.7-stable (official), Vulkan, Forward+. The demo scene (a procedural scene of this repository with CC0 Poly Haven assets), 1280×720, 90 frames at 30 fps, HDR on. The numbers are those `scripts/make_figures.py` wrote to `docs/measurements.json`.

<p align="center"><img src="docs/images/demo_shots.png" alt="The three demo shots: day wide, day close-up of the spheres, dusk wide" width="960"></p>

<p align="center"><sub>The approved demo shots (day_wide, day_spheres, dusk_wide): ground, rocks, metal and dielectric spheres, a dropped ball, a spinning ring.</sub></p>

### Repeatability and time

| Item | Result |
| --- | --- |
| Two captures with the same config (three shots) | every pixel equal |
| Time per shot (start, 90 frames, HDR, writing) | 3.3–3.8 s |
| `run` of three shots (measuring, comparing and reports included) | 16.6 s one at a time, 10.9 s three at a time |
| HDR `.npy` encoded to sRGB vs a PNG captured with the linear tonemapper | mean difference 0.00098 (0–1) |

### Window and focus (`scripts/verify_offscreen.py`)

During a capture of three shots, the foreground window and the Godot windows were sampled every 20 ms.

| Start mode | Samples | Godot windows | Foreground window |
| --- | --- | --- | --- |
| look-check default (minimized, `no_focus`) | 181 | all three minimized (-32000, -32000) | never changed |
| borderless, `no_focus`, position (-30000, -30000) (tried and dropped) | — | shown at (0, 0), 64×64 | the Godot window came to the front |
| `--window normal` (for comparison) | 150 | shown on screen | the Godot window came to the front |

On Windows a taskbar button shows while a capture runs.

### Deliberately broken variants

The demo has five ways to break it (`--param break=...`). Every variant failed all three shots. The table lists the rules that failed and their values. "baseline" is the comparison with the approved image (SSIM ≥ 0.995, worst block ≥ 0.95, 95th percentile of ΔE00 ≤ 2).

| Variant | day_wide | day_spheres | dusk_wide |
| --- | --- | --- | --- |
| exposure × 2.6 | `luma.mean` 0.665, `contrast.rms` 0.079, baseline (SSIM 0.934) | `luma.mean` 0.627, baseline (0.921) | `luma.mean` 0.560, `clip.high` 0.0113, `white.cct_grayworld` 5677 K, baseline (0.893) |
| exposure × 0.4 | `luma.mean` 0.293, `contrast.rms` 0.070, baseline (0.881) | `luma.mean` 0.273, `white.cast` 6.15, `sharpness` 1.47, baseline (0.870) | `luma.mean` 0.273, `blocks.dark` 0.037, baseline (0.856) |
| orange sun and ambient | `white.cct_grayworld` 4618 K, `white.cast` 12.1, baseline (0.919) | `luma.mean` 0.364, `white.cast` 13.4, `sharpness` 1.15, baseline (0.924) | targets pass (dusk is warm anyway), baseline (0.986) |
| 3D resolution × 0.3 | targets pass, baseline (0.823, block 0.523) | `sharpness.laplacian_var` 0.160, baseline (0.884) | targets pass, baseline (0.855, block 0.373) |
| one rock moved | targets pass, baseline (SSIM 0.990, **block 0.144**) | targets pass, baseline (0.9925, block 0.313) | targets pass, baseline (0.9937, block 0.503) |

<p align="center"><img src="docs/images/baseline_diff.png" alt="Approved baseline, this run with one rock moved, CIEDE2000 heatmap. SSIM 0.9901, worst 32 px block 0.14" width="960"></p>

<p align="center"><sub>One rock moved. The mean SSIM is 0.9901, which a threshold of 0.99 would have passed; the minimum over 32 px blocks (0.14) fails it.</sub></p>

Target ranges alone miss blur and moved props in some shots ("targets pass" above). Targets (does the picture hold up) and baselines (has it changed since approval) are both needed.

### Capturing in Linux CI

On GitHub Actions `ubuntu-latest`, the `demo-capture` job (this repository's composite action) ran Godot 4.7's Compatibility renderer (OpenGL 3) on xvfb with Mesa llvmpipe (LLVM 22.1.2), captured the three shots and judged them (run 49192508811).

| Shot | Capture time | 90 frames stepped at | Verdict (targets tuned for Forward+) |
| --- | --- | --- | --- |
| day_wide | 45.8 s | 43.0 s | fail: `white.cast` 7.48 |
| day_spheres | 32.2 s | 31.0 s | fail: `luma.mean` 0.336, `blocks.dark` 0.0208 |
| dusk_wide | 40.0 s | 38.7 s | fail: `blocks.dark` 0.215 |

Conditions: 640×360, one shot at a time (`--jobs 1`), 900 s limit, HDR on. The whole job (apt, Godot download, assets, capture, artifact) took 2 min 31 s. There is no baseline for this profile yet, so the comparison is "new"; the exit code is 1 (targets failed) and the job, with `fail-on: error` (fail only on capture errors), succeeds. The failing rules have nearly the same values as the Compatibility capture on Windows (below).

The first attempt (1280×720, three at a time, 120 s limit) timed out on all three shots after Godot had started and begun rendering on llvmpipe. Progress was not logged then, so the log could not tell slow from stuck. The runner now logs progress every 15 frames, and with a lower resolution and one shot at a time it passed (at 640×360 one shot takes 30-odd seconds, so four times the pixels, three at once, in 120 s was out of reach; an inference).

### Another renderer

Captured with the Compatibility renderer (OpenGL 3), the same demo missed the targets tuned for Forward+ in all three shots: day_wide `white.cast` 7.41 (limit 6), day_spheres `luma.mean` 0.335 and `blocks.dark` 0.069, dusk_wide `blocks.dark` 0.214. Compatibility has no SSAO and fog looks different; the sky came out deeper and the shadows darker. That is why baselines are kept per profile.

### Where the target values come from

The mean-luma targets of 0.38–0.50 (day) and 0.30–0.42 (dusk), and the rule "no large area whose 40 px blocks average below 0.08", come from the PBR look work of the 3D game this tool grew out of (same unit: Rec.709 weights on sRGB values). In that project's notes, the first PBR frame measured a mean of 0.283 (median 0.24) and was called "looks like night"; once the targets were set in numbers, the close shot came to 0.38–0.42 and the wide shot to 0.35–0.37. The demo lighting was tuned with this tool (first exposure 1.0 / 1.35 and fog density 0.012: day 0.530, dusk 0.603, `contrast.rms` 0.080; with exposure 0.75 / 0.5 and fog 0.004: day 0.469, dusk 0.406).

## Design decisions and what was dropped

- **An off-screen window position** (borderless, `no_focus`, `initial_position` and `--position` at -30000): Godot 4.7 put the window back at (0, 0) of the screen and it came to the front (table above). Replaced by minimized + self-drawing.
- **`--headless`**: the rendering server is a dummy; no pictures.
- **Capturing the root window**: tied to the window size (in the original project the Movie Maker output stayed at 1280×720 whatever `--resolution` said). The SubViewport fixes the size; since it does not inherit the project's quality settings, the runner copies them.
- **Reading EXR in Python**: more dependencies (OpenEXR). The runner writes the same data as `.npy`.
- **Mean SSIM only**: misses one moved prop (0.990). The worst block was added.
- **Units of brightness**: targets use `luma` (Rec.709 weights on encoded values: perceived brightness, the original project's unit); the linear `lum` and `exposure.ev` are reported separately.
- **Importing the demo assets into Godot**: opening the editor can change texture import settings (3D compression detection) and so the picture. `demo/assets/` has a `.gdignore` and the files are read with `Image.load_from_file`.
- **Numeric suggestions**: the exposure estimate uses the sRGB curve only; tonemapper shapes differ per environment, so no exact inversion. Expect a few iterations.

## Limitations and known issues

- Linux CI (llvmpipe) renders on the CPU and is slow (32–46 s per shot at 640×360). At 1280×720, three at a time with a 120 s limit, all three shots timed out. CI captures at a lower resolution, one shot at a time. There is no CI baseline (`linux-gl_compatibility`) yet, so the demo is judged on its targets only in CI.
- Identical images were verified for the same machine and version. Other GPUs and drivers change pixels: keep baselines per profile and loosen tolerances across machines (start around `ssim` 0.98 and measure).
- Scripts driven by real time (`Time.get_ticks_msec` ...), GPUParticles without `use_fixed_seed`, and randomness seeded from the clock still change between runs at a fixed fps.
- Drawing into a minimized window was verified on Windows; Linux desktops with a window manager were not tested.
- The exposure suggestion (`suggest.exposure_ev`) is an estimate. Colour temperature, contrast and the rest only get directional hints.
- The LPIPS extra's test is separated with `-m lpips` and was not run here.
- No reference images (screenshots of other games and the like) are shipped; `demo/refs/` is git-ignored. Comparisons with a reference are distribution comparisons; differently framed pictures are not compared pixel by pixel.
- During a capture, `override.cfg` and a lock file live in your project. If the look-check process is killed they remain until the next run cleans them up (add `override.cfg`, `override.cfg.look-check-backup` and `.look-check.lock` to your `.gitignore`).

## Tests

```bash
pip install -e ".[test]"
python -m pytest -q              # 39 tests: metrics, comparison, judging, baselines, CLI on synthetic images (no Godot)
GODOT=/path/to/godot python -m pytest -q -m godot    # captures the demo twice and checks bit-identical output
python scripts/verify_offscreen.py                   # Windows: watches the windows and the foreground during a capture
```

Synthetic tests: known luminance (grey, pure green), one stop over the key, known clipped and crushed fractions, dark block share, colour temperature (neutral grey near 6500 K, warm and cool casts), sharpness falling with blur, SSIM (the closed form for constants, falling with shift, local changes in the worst block), CIEDE2000 (five pairs from Sharma et al.), histogram EMD, baseline approval and git history, `override.cfg` preservation and stale lock clean-up.

## License

MIT ([LICENSE](LICENSE)).

| Dependency | Used for | License |
| --- | --- | --- |
| NumPy | computation | BSD-3-Clause |
| Pillow | image I/O | MIT-CMU (HPND) |
| tomli (Python 3.10 only) | TOML | MIT |
| Godot Engine | capture | MIT |
| matplotlib (figures only) | README figures | Matplotlib License (PSF-based) |
| lpips (extra) | LPIPS | BSD-2-Clause |
| PyTorch / torchvision (extra) | AlexNet for LPIPS | BSD-3-Clause; the AlexNet weights are downloaded by torchvision on first use (trained on ImageNet: mind the ImageNet terms) |
| GitHub Actions: checkout, setup-python, cache, upload-artifact, github-script | CI | MIT |

Demo assets (not in the repository; fetched by `scripts/fetch_assets.py`), all CC0 from [Poly Haven](https://polyhaven.com): HDRIs `kloofendal_48d_partly_cloudy_puresky` and `venice_sunset`, textures `coast_sand_rocks_02` and `rock_face_03`. The images in `demo/baseline/` are captures of this repository's demo.
