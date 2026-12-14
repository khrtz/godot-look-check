"""capture -> measure -> compare -> judge -> result.json / report, for a whole config."""
from __future__ import annotations

import datetime as _dt
import json
import os
import platform
import shutil
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional

from PIL import Image

from . import __version__
from . import baseline as bl
from .capture import ShotCapture, capture
from .compare import compare
from .config import Config, Rule
from .judge import Check, check_rules
from .metrics import measure

SCHEMA = "look-check/result/1"
EXIT_PASS, EXIT_FAIL, EXIT_ERROR, EXIT_USAGE = 0, 1, 2, 3


@dataclass
class ShotResult:
    name: str
    status: str                                   # pass | fail | error
    checks: List[Check] = field(default_factory=list)
    metrics: Dict[str, float] = field(default_factory=dict)
    histogram: List[float] = field(default_factory=list)
    baseline: Dict = field(default_factory=dict)
    reference: Dict = field(default_factory=dict)
    capture: Dict = field(default_factory=dict)
    files: Dict[str, Optional[str]] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    config_hash: str = ""

    @property
    def failed(self) -> List[Check]:
        return [c for c in self.checks if not c.ok]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["failed"] = [c.to_dict() for c in self.failed]
        return d


@dataclass
class RunResult:
    run_id: str
    run_dir: str
    profile: str
    shots: List[ShotResult]
    environment: Dict
    config_path: str

    @property
    def counts(self) -> Dict[str, int]:
        c = {"pass": 0, "fail": 0, "error": 0}
        for s in self.shots:
            c[s.status] += 1
        return c

    @property
    def exit_code(self) -> int:
        c = self.counts
        return EXIT_ERROR if c["error"] else (EXIT_FAIL if c["fail"] else EXIT_PASS)

    @property
    def ok(self) -> bool:
        return self.exit_code == EXIT_PASS

    def next_steps(self) -> List[str]:
        steps = []
        for s in self.shots:
            if s.status == "error":
                steps.append(f"{s.name}: capture failed ({s.capture.get('error', '')}); see {s.name}.log in the run folder")
            for c in s.failed:
                if c.hint:
                    steps.append(f"{s.name}: {c.metric}: {c.hint}")
            if s.baseline.get("status") == "missing":
                steps.append(f"{s.name}: no baseline for profile {self.profile}; approve this capture with "
                             f"look-check baseline update --shot {s.name} --note \"first baseline\"")
        return steps

    def to_dict(self) -> dict:
        return {
            "schema": SCHEMA,
            "ok": self.ok,
            "exit_code": self.exit_code,
            "counts": self.counts,
            "run_id": self.run_id,
            "run_dir": self.run_dir,
            "profile": self.profile,
            "config": self.config_path,
            "environment": self.environment,
            "shots": [s.to_dict() for s in self.shots],
            "next_steps": self.next_steps(),
        }


def new_run_dir(cfg: Config) -> tuple:
    g = bl.git_state(cfg.root)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    rid = stamp + (f"-{str(g['commit'])[:8]}" if g["commit"] else "") + ("-dirty" if g["dirty"] else "")
    d = os.path.join(cfg.out_dir, rid)
    os.makedirs(os.path.join(d, "shots"), exist_ok=True)
    return rid, d


def latest_run(cfg: Config) -> Optional[str]:
    p = os.path.join(cfg.out_dir, "latest.txt")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        rid = f.read().strip()
    d = os.path.join(cfg.out_dir, rid)
    return d if os.path.isdir(d) else None


def load_captures(run_dir: str, cfg: Config) -> List[ShotCapture]:
    """ShotCaptures from an earlier run folder (to evaluate again without capturing)."""
    shots_dir = os.path.join(run_dir, "shots")
    out = []
    for s in cfg.shots:
        png = os.path.join(shots_dir, s.name + ".png")
        mp = os.path.join(shots_dir, s.name + ".meta.json")
        meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
        hdr = os.path.join(shots_dir, s.name + ".hdr.npy")
        out.append(ShotCapture(name=s.name, status="ok" if os.path.exists(png) else "error",
                               png=png if os.path.exists(png) else None,
                               hdr=hdr if os.path.exists(hdr) else None, meta=meta,
                               error="" if os.path.exists(png) else "no image in the run folder"))
    return out


def _environment(cfg: Config, caps: List[ShotCapture]) -> Dict:
    meta = next((c.meta for c in caps if c.meta), {})
    return {
        "look_check": __version__,
        "godot": meta.get("engine", {}).get("string", ""),
        "godot_hash": meta.get("engine", {}).get("hash", ""),
        "rendering_method": meta.get("rendering_method", ""),
        "rendering_driver": meta.get("rendering_driver", ""),
        "adapter": meta.get("adapter", ""),
        "os": meta.get("os", platform.system()),
        "python": platform.python_version(),
        "git": bl.git_state(cfg.root),
        "capture": asdict(cfg.capture),
    }


def evaluate(cfg: Config, run_dir: str, caps: List[ShotCapture], run_id: str = "",
             profile: Optional[str] = None, log: Callable[[str], None] = lambda s: None) -> RunResult:
    meta0 = next((c.meta for c in caps if c.meta), {})
    prof = profile or (cfg.capture.profile if cfg.capture.profile != "auto" else bl.profile_of(meta0))
    os.makedirs(os.path.join(run_dir, "diff"), exist_ok=True)
    os.makedirs(os.path.join(run_dir, "baseline"), exist_ok=True)
    results = []
    for cap in caps:
        shot = cfg.shot(cap.name)
        r = ShotResult(name=shot.name, status="pass", capture=cap.to_dict(), config_hash=cfg.shot_hash(shot))
        r.files["current"] = _rel(cap.png, run_dir)
        if cap.status != "ok" or not cap.png:
            r.status = "error"
            results.append(r)
            continue
        m = measure(cap.png, hdr=cap.hdr, params=cfg.metric_params)
        r.metrics, r.histogram = m.values, m.histogram
        r.checks += check_rules(m.values, shot.targets, "targets", shot.name)

        b = bl.load(cfg.baseline_dir, prof, shot.name)
        if b is None:
            r.baseline = {"status": "missing", "profile": prof}
            if cfg.require_baseline:
                r.checks.append(Check("baseline", "baseline", None, "present", False,
                                      f"no baseline for profile {prof}",
                                      f"look-check baseline update --shot {shot.name} --note \"...\""))
        else:
            side = b.sidecar
            for key, mine, label in (("godot", meta0.get("engine", {}).get("string", ""), "Godot version"),
                                     ("adapter", cap.meta.get("adapter", ""), "GPU adapter"),
                                     ("config_hash", r.config_hash, "shot settings (config hash)")):
                if side.get(key) and mine and side.get(key) != mine:
                    r.warnings.append(f"{label} changed since the baseline was approved: {side.get(key)} -> {mine}")
            try:
                bm = measure(b.png, params=cfg.metric_params)
                c = compare(cap.png, b.png, params=cfg.compare_params, metric_params=cfg.metric_params,
                            measurements=(m, bm), lpips=cfg.lpips)
                diff_path = os.path.join(run_dir, "diff", shot.name + ".png")
                c.heatmap(cap.png, cfg.compare_params.heat_max_de).save(diff_path)
                copy = os.path.join(run_dir, "baseline", shot.name + ".png")
                shutil.copyfile(b.png, copy)
                r.files["baseline"] = _rel(copy, run_dir)
                r.files["diff"] = _rel(diff_path, run_dir)
                r.baseline = {"status": "compared", "profile": prof, "values": c.values,
                              "approved": {k: side.get(k) for k in ("updated_at", "note", "source_commit", "godot",
                                                                    "adapter", "image_sha256")}}
                r.checks += check_rules(c.values, shot.baseline_rules, "baseline", shot.name)
            except ValueError as e:
                r.baseline = {"status": "error", "profile": prof, "error": str(e)}
                r.checks.append(Check("baseline", "baseline", None, "comparable", False, str(e),
                                      "the capture size changed; approve a new baseline if intended"))

        if shot.reference:
            if os.path.exists(shot.reference):
                c = compare(cap.png, shot.reference, pixelwise=_same_size(cap.png, shot.reference),
                            params=cfg.compare_params, metric_params=cfg.metric_params)
                thumb = os.path.join(run_dir, "baseline", shot.name + ".reference.jpg")
                with Image.open(shot.reference) as im:
                    im = im.convert("RGB")
                    im.thumbnail((960, 960))
                    im.save(thumb, quality=88)
                r.files["reference"] = _rel(thumb, run_dir)
                r.reference = {"status": "compared", "image": shot.reference, "values": c.values}
                r.checks += check_rules(c.values, shot.reference_rules, "reference", shot.name)
            else:
                r.reference = {"status": "missing", "image": shot.reference}
                msg = f"reference image not found: {shot.reference} (references are not shipped; put your own there)"
                if shot.reference_required:
                    r.checks.append(Check("reference", "reference", None, "present", False, msg))
                else:
                    r.warnings.append(msg)
        if r.failed:
            r.status = "fail"
        results.append(r)
        log(f"  {shot.name}: {r.status}" + (f" ({len(r.failed)} rule(s) broken)" if r.failed else ""))
    return RunResult(run_id=run_id or os.path.basename(run_dir), run_dir=run_dir, profile=prof, shots=results,
                     environment=_environment(cfg, caps), config_path=cfg.path)


def _same_size(a: str, b: str) -> bool:
    with Image.open(a) as ia, Image.open(b) as ib:
        return ia.size == ib.size


def _rel(p: Optional[str], base: str) -> Optional[str]:
    return None if not p else os.path.relpath(p, base).replace(os.sep, "/")


def run(cfg: Config, godot: str = "", jobs: Optional[int] = None, log: Callable[[str], None] = lambda s: None,
        from_run: Optional[str] = None) -> RunResult:
    """The whole pipeline. ``from_run``: evaluate the images of an earlier run folder instead of capturing."""
    from .report import write_reports

    if from_run:
        run_dir = os.path.abspath(from_run)
        rid = os.path.basename(run_dir)
        caps = load_captures(run_dir, cfg)
    else:
        rid, run_dir = new_run_dir(cfg)
        caps = capture(cfg, os.path.join(run_dir, "shots"), godot=godot, log=log, jobs=jobs)
    log("judging ...")
    res = evaluate(cfg, run_dir, caps, rid, log=log)
    write_reports(res, cfg)
    with open(os.path.join(cfg.out_dir, "latest.txt"), "w", encoding="utf-8") as f:
        f.write(rid)
    return res


def rules_table(rules: List[Rule]) -> Dict[str, dict]:
    return {r.metric: r.to_dict() for r in rules}
