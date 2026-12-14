"""Command line: look-check capture | measure | compare | run | baseline update | baseline log | list-metrics.

Exit codes: 0 pass, 1 a rule failed, 2 a capture failed (or a required file is missing),
3 usage or config error.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from typing import Any, Dict, List, Optional

from . import __version__
from . import baseline as bl
from .capture import CaptureError, capture
from .compare import COMPARE_METRICS, compare
from .config import ConfigError, Rule, load_config
from .judge import check_rules
from .metrics import METRICS, measure
from .pipeline import EXIT_ERROR, EXIT_FAIL, EXIT_PASS, EXIT_USAGE, latest_run, new_run_dir, run


def _value(s: str) -> Any:
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return s


def _kv(items: Optional[List[str]], what: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for it in items or []:
        if "=" not in it:
            raise ConfigError(f"{what} {it!r}: use key=value")
        k, v = it.split("=", 1)
        out[k.strip()] = _value(v.strip())
    return out


def _rule(s: str) -> Rule:
    """'luma.mean=0.38:0.50', 'clip.high=:0.01', 'ssim=0.99:', 'delta.luma.mean=~0.05' (abs)."""
    if "=" not in s:
        raise ConfigError(f"--rule {s!r}: use metric=min:max (either side may be empty) or metric=~abs_max")
    k, v = s.split("=", 1)
    if v.startswith("~"):
        return Rule(k, abs_max=float(v[1:]))
    lo, _, hi = v.partition(":")
    return Rule(k, float(lo) if lo else None, float(hi) if hi else None)


def _clean(o: Any) -> Any:
    if isinstance(o, float) and (math.isnan(o) or math.isinf(o)):
        return None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_clean(v) for v in o]
    return o


def _print_json(o: Any) -> None:
    sys.stdout.write(json.dumps(_clean(o), indent=2) + "\n")


def _overrides(a: argparse.Namespace) -> Dict[str, Any]:
    ov: Dict[str, Any] = {"params": _kv(getattr(a, "param", None), "--param"),
                          "set": _kv(getattr(a, "set", None), "--set")}
    if getattr(a, "shot", None):
        ov["shots"] = a.shot
    for k in ("jobs", "godot", "rendering_method", "frames", "width", "height", "timeout", "window", "profile"):
        v = getattr(a, k, None)
        if v is not None:
            ov[k] = v
    return ov


def _log(quiet: bool):
    return (lambda s: None) if quiet else (lambda s: print(s, file=sys.stderr, flush=True))


def cmd_measure(a: argparse.Namespace) -> int:
    rules = [_rule(r) for r in a.rule or []]
    results = []
    worst = EXIT_PASS
    for i, img in enumerate(a.images):
        hdr = a.hdr[i] if a.hdr and i < len(a.hdr) else None
        m = measure(img, hdr=hdr)
        checks = check_rules(m.values, rules, "targets")
        if any(not c.ok for c in checks):
            worst = EXIT_FAIL
        results.append({"image": img, "metrics": m.values, "histogram": m.histogram,
                        "checks": [c.to_dict() for c in checks], "ok": all(c.ok for c in checks)})
    if a.json:
        _print_json(results if len(results) > 1 else results[0])
    else:
        for r in results:
            print(r["image"])
            for k in (a.keys.split(",") if a.keys else METRICS):
                if k in r["metrics"]:
                    print(f"  {k:28s} {r['metrics'][k]:.4f}")
            for c in r["checks"]:
                print(("  ok    " if c["ok"] else "  FAIL  ") + c["message"] + ("" if c["ok"] else f"\n        {c['hint']}"))
    return worst


def cmd_compare(a: argparse.Namespace) -> int:
    c = compare(a.image, a.other, pixelwise=not a.distribution)
    checks = check_rules(c.values, [_rule(r) for r in a.rule or []], "reference" if a.distribution else "baseline")
    if a.heatmap:
        c.heatmap(a.image).save(a.heatmap)
    ok = all(x.ok for x in checks)
    if a.json:
        _print_json({"image": a.image, "other": a.other, "values": c.values, "checks": [x.to_dict() for x in checks],
                     "ok": ok, "heatmap": a.heatmap})
    else:
        keys = [k for k in c.values if not k.startswith("delta.")] + (
            [k for k in c.values if k.startswith("delta.")] if a.all else [])
        for k in keys:
            print(f"  {k:32s} {c.values[k]:.4f}")
        for x in checks:
            print(("  ok    " if x.ok else "  FAIL  ") + x.message)
    return EXIT_PASS if ok else EXIT_FAIL


def cmd_capture(a: argparse.Namespace) -> int:
    cfg = load_config(a.config, _overrides(a))
    rid, d = new_run_dir(cfg)
    caps = capture(cfg, os.path.join(d, "shots"), godot=a.godot or "", log=_log(a.quiet or a.json), jobs=a.jobs)
    out = {"run_id": rid, "run_dir": d, "shots": [c.to_dict() for c in caps]}
    if a.json:
        _print_json(out)
    else:
        for c in caps:
            print(f"{c.name}: {c.status} {c.png or c.error}")
    return EXIT_ERROR if any(c.status != "ok" for c in caps) else EXIT_PASS


def cmd_run(a: argparse.Namespace) -> int:
    cfg = load_config(a.config, _overrides(a))
    from_run = None
    if a.from_run:
        from_run = latest_run(cfg) if a.from_run == "latest" else a.from_run
        if not from_run:
            raise ConfigError("no earlier run to evaluate (run without --from-run first)")
    res = run(cfg, godot=a.godot or "", jobs=a.jobs, log=_log(a.quiet or a.json), from_run=from_run)
    if a.json:
        _print_json(res.to_dict())
    else:
        c = res.counts
        print(f"look-check: {'PASS' if res.ok else 'FAIL'}  {c['pass']} pass, {c['fail']} fail, {c['error']} error  "
              f"(profile {res.profile})")
        for s in res.shots:
            print(f"  {s.name:20s} {s.status}" + (f"  ({s.capture.get('error', '')})" if s.status == "error" else ""))
            for ch in s.failed:
                print(f"      {ch.message}\n        -> {ch.hint}")
        print(f"report: {os.path.join(res.run_dir, 'report.html')}")
    return res.exit_code


def cmd_baseline_update(a: argparse.Namespace) -> int:
    cfg = load_config(a.config)
    run_dir = a.run or latest_run(cfg)
    if not run_dir or not os.path.exists(os.path.join(run_dir, "result.json")):
        raise ConfigError("no run to take the images from: run `look-check run` first or pass --run <run folder>")
    with open(os.path.join(run_dir, "result.json"), encoding="utf-8") as f:
        res = json.load(f)
    profile = a.profile or res["profile"]
    by_name = {s["name"]: s for s in res["shots"]}
    names = list(by_name) if a.all else (a.shot or [])
    if not names:
        raise ConfigError("name the shots to approve with --shot NAME (repeatable) or --all")
    code = EXIT_PASS
    for n in names:
        s = by_name.get(n)
        if s is None:
            print(f"{n}: not in this run", file=sys.stderr)
            code = EXIT_USAGE
            continue
        if s["status"] == "error":
            print(f"{n}: the capture failed in this run; not approved", file=sys.stderr)
            code = EXIT_ERROR
            continue
        bad_targets = [c for c in s.get("failed", []) if c["section"] == "targets"]
        if bad_targets and not a.force:
            print(f"{n}: fails its targets ({bad_targets[0]['message']}); fix the look or pass --force",
                  file=sys.stderr)
            code = EXIT_FAIL
            continue
        png = os.path.join(run_dir, s["files"]["current"])
        prev_ssim = None
        if s.get("baseline", {}).get("status") == "compared":
            prev_ssim = s["baseline"]["values"].get("ssim")
        side = bl.update(cfg.baseline_dir, profile, n, png, s["capture"].get("meta", {}), s["metrics"],
                         s.get("config_hash", ""), a.note or "", cfg.root, res.get("run_id", ""), prev_ssim)
        print(f"{n}: baseline updated ({profile}, sha {side['image_sha256'][:12]}"
              + (f", SSIM vs previous {prev_ssim:.4f}" if prev_ssim is not None else ", first baseline") + ")")
    if code == EXIT_PASS:
        print("commit the baseline folder together with the change that caused it, e.g.\n"
              f"  git add {os.path.relpath(cfg.baseline_dir)} && git commit -m \"look: <what changed and why>\"")
    return code


def cmd_baseline_log(a: argparse.Namespace) -> int:
    cfg = load_config(a.config)
    profiles = [a.profile] if a.profile else sorted(
        d for d in os.listdir(cfg.baseline_dir) if os.path.isdir(os.path.join(cfg.baseline_dir, d))
    ) if os.path.isdir(cfg.baseline_dir) else []
    names = a.shot or [s.name for s in cfg.shots]
    out = []
    for p in profiles:
        for n in names:
            out.append({"profile": p, "shot": n, "entries": bl.log(cfg.baseline_dir, p, n)})
    if a.json:
        _print_json(out)
        return EXIT_PASS
    for o in out:
        if not o["entries"]:
            continue
        print(f"{o['profile']} / {o['shot']}")
        for e in o["entries"]:
            m = e.get("metrics", {})
            ss = e.get("ssim_vs_previous")
            print(f"  {str(e['commit'])[:10]:12s} {e.get('date', ''):10s} luma {m.get('luma.mean', float('nan')):.3f}"
                  f"  ssim-prev {'-' if ss is None else f'{ss:.4f}'}  {e.get('subject', '')}"
                  + (f"  [{e['note']}]" if e.get("note") else ""))
    return EXIT_PASS


def cmd_list_metrics(a: argparse.Namespace) -> int:
    if a.json:
        _print_json({"measure": {k: {"unit": u, "doc": d} for k, (u, d) in METRICS.items()},
                     "compare": {k: {"unit": u, "doc": d} for k, (u, d) in COMPARE_METRICS.items()}})
        return EXIT_PASS
    print("measure (targets):")
    for k, (u, d) in METRICS.items():
        print(f"  {k:28s} {u:9s} {d}")
    print("compare (baseline / reference):")
    for k, (u, d) in COMPARE_METRICS.items():
        print(f"  {k:28s} {u:9s} {d}")
    return EXIT_PASS


def _common_run_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("-c", "--config", required=True, help="look-check config (TOML or JSON)")
    p.add_argument("--shot", action="append", help="only this shot (repeatable)")
    p.add_argument("--param", action="append", help="key=value added to every shot's params (JSON values)")
    p.add_argument("--set", action="append", help="NodePath:property=value override for every shot (JSON values)")
    p.add_argument("--jobs", type=int, help="Godot processes at a time")
    p.add_argument("--godot", help="Godot executable (else [capture] godot, $GODOT, PATH)")
    p.add_argument("--rendering-method", dest="rendering_method", help="forward_plus | mobile | gl_compatibility")
    p.add_argument("--frames", type=int, help="frames to step before the capture")
    p.add_argument("--width", type=int, help="capture width (overrides [capture] width)")
    p.add_argument("--height", type=int, help="capture height")
    p.add_argument("--timeout", type=float, help="seconds per shot")
    p.add_argument("--window", choices=["minimized", "normal"],
                   help="minimized (default: nothing on the desktop, no focus) or normal (xvfb, debugging)")
    p.add_argument("--profile", help="baseline profile (default: <os>-<rendering method> of the capture)")
    p.add_argument("--json", action="store_true", help="print the result as JSON on stdout (logs go to stderr)")
    p.add_argument("-q", "--quiet", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="look-check", description="Capture Godot scenes from fixed cameras, "
                                 "measure the look, and judge it against targets and approved baselines.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run", help="capture, measure, compare and judge every shot (exit 0/1/2)")
    _common_run_args(p)
    p.add_argument("--from-run", help="evaluate an earlier run folder (or 'latest') instead of capturing")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("capture", help="only capture the shots")
    _common_run_args(p)
    p.set_defaults(func=cmd_capture)

    p = sub.add_parser("measure", help="metrics of image files")
    p.add_argument("images", nargs="+")
    p.add_argument("--hdr", action="append", help="matching <shot>.hdr.npy (repeatable, in order)")
    p.add_argument("--rule", action="append", help="metric=min:max, e.g. luma.mean=0.38:0.50 (exit 1 if broken)")
    p.add_argument("--keys", help="comma-separated metrics to print")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_measure)

    p = sub.add_parser("compare", help="compare an image with a baseline or a reference")
    p.add_argument("image")
    p.add_argument("other")
    p.add_argument("--distribution", action="store_true",
                   help="distribution metrics only (a reference with other content or size)")
    p.add_argument("--heatmap", help="write the CIEDE2000 heatmap here")
    p.add_argument("--rule", action="append", help="metric=min:max, e.g. ssim=0.99:")
    p.add_argument("--all", action="store_true", help="also print the delta.* metrics")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_compare)

    b = sub.add_parser("baseline", help="approve captures as baselines, show their history")
    bsub = b.add_subparsers(dest="bcmd", required=True)
    p = bsub.add_parser("update", help="approve shots of a run (default: the latest) as the new baselines")
    p.add_argument("-c", "--config", required=True)
    p.add_argument("--run", help="run folder (default: the latest run of this config)")
    p.add_argument("--shot", action="append")
    p.add_argument("--all", action="store_true")
    p.add_argument("--note", help="why the look changed (kept in the sidecar and history)")
    p.add_argument("--profile", help="store under this profile instead of the run's")
    p.add_argument("--force", action="store_true", help="approve even if the shot fails its targets")
    p.set_defaults(func=cmd_baseline_update)
    p = bsub.add_parser("log", help="commits that changed each baseline, with notes and numbers")
    p.add_argument("-c", "--config", required=True)
    p.add_argument("--shot", action="append")
    p.add_argument("--profile")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_baseline_log)

    p = sub.add_parser("list-metrics", help="every metric name with its unit and meaning")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list_metrics)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    a = build_parser().parse_args(argv)
    try:
        return int(a.func(a))
    except (ConfigError, FileNotFoundError, KeyError) as e:
        print(f"look-check: {e}", file=sys.stderr)
        return EXIT_USAGE
    except CaptureError as e:
        print(f"look-check: {e}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
