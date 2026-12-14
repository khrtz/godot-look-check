"""The look-check config file (TOML or JSON): shots, capture settings, targets, tolerances.

Paths in the file are relative to the file. See ``demo/look_check.toml`` for a complete example.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
from dataclasses import dataclass, field, fields, replace
from typing import Any, Dict, List, Optional

from .compare import COMPARE_METRICS, CompareParams
from .metrics import METRICS, MetricParams

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib


class ConfigError(ValueError):
    """The config file is invalid. The message names the key."""


@dataclass(frozen=True)
class Rule:
    """``metric`` must be within [min, max]; ``abs_max`` bounds |value| (for signed deltas)."""

    metric: str
    min: Optional[float] = None
    max: Optional[float] = None
    abs_max: Optional[float] = None

    def describe(self) -> str:
        parts = []
        if self.min is not None and self.max is not None:
            parts.append(f"{self.min:g}..{self.max:g}")
        elif self.min is not None:
            parts.append(f">= {self.min:g}")
        elif self.max is not None:
            parts.append(f"<= {self.max:g}")
        if self.abs_max is not None:
            parts.append(f"|x| <= {self.abs_max:g}")
        return ", ".join(parts)

    def to_dict(self) -> dict:
        return {k: v for k, v in (("min", self.min), ("max", self.max), ("abs_max", self.abs_max)) if v is not None}


@dataclass
class Shot:
    name: str
    scene: str = ""
    camera: str = ""
    position: Optional[List[float]] = None
    look_at: Optional[List[float]] = None
    rotation_degrees: Optional[List[float]] = None
    fov: Optional[float] = None
    near: Optional[float] = None
    far: Optional[float] = None
    frames: Optional[int] = None
    params: Dict[str, Any] = field(default_factory=dict)
    set: Dict[str, Any] = field(default_factory=dict)
    targets: List[Rule] = field(default_factory=list)
    baseline_rules: List[Rule] = field(default_factory=list)
    reference: Optional[str] = None
    reference_rules: List[Rule] = field(default_factory=list)
    reference_required: bool = False

    def job_shot(self) -> dict:
        """The part of the shot the Godot runner reads."""
        d: Dict[str, Any] = {"name": self.name, "params": self.params, "set": self.set}
        for k in ("camera", "position", "look_at", "rotation_degrees", "fov", "near", "far", "frames"):
            v = getattr(self, k)
            if v not in (None, ""):
                d[k] = v
        return d


@dataclass
class CaptureSettings:
    width: int = 1280
    height: int = 720
    fps: int = 30
    physics_fps: Optional[int] = None
    frames: int = 60
    seed: int = 1
    hdr: bool = False
    jobs: int = 2
    timeout: float = 180.0
    retries: int = 0
    godot: str = ""
    rendering_method: str = ""
    rendering_driver: str = ""
    profile: str = "auto"
    window: str = "minimized"   # "minimized" (unfocusable, nothing on the desktop) | "normal" (debugging)
    import_assets: str = "auto"  # "auto" (when <project>/.godot is missing) | "always" | "never"
    extra_args: List[str] = field(default_factory=list)
    viewport: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Config:
    path: str
    root: str
    project: str
    scene: str
    capture: CaptureSettings
    shots: List[Shot]
    baseline_dir: str
    out_dir: str
    metric_params: MetricParams = field(default_factory=MetricParams)
    compare_params: CompareParams = field(default_factory=CompareParams)
    lpips: bool = False
    require_baseline: bool = False

    def shot(self, name: str) -> Shot:
        for s in self.shots:
            if s.name == name:
                return s
        raise KeyError(name)

    def job(self, shot: Shot, out_dir: str) -> dict:
        c = self.capture
        return {
            "scene": shot.scene or self.scene,
            "shot": shot.job_shot(),
            "out_dir": out_dir,
            "width": c.width, "height": c.height, "fps": c.fps,
            "physics_fps": c.physics_fps or c.fps,
            "frames": c.frames, "seed": c.seed, "hdr": c.hdr,
            "viewport": c.viewport,
        }

    def shot_hash(self, shot: Shot) -> str:
        """Hash of everything in the config that decides the shot's image (not paths)."""
        j = self.job(shot, "")
        j.pop("out_dir")
        j["rendering_method"] = self.capture.rendering_method
        j["rendering_driver"] = self.capture.rendering_driver
        return hashlib.sha256(json.dumps(j, sort_keys=True).encode()).hexdigest()[:16]


def known_metric(name: str, section: str) -> bool:
    if section == "targets":
        return name in METRICS
    if name.startswith("delta."):
        return name[6:] in METRICS
    if section == "reference" and name in ("ssim", "ssim.worst_block", "delta_e.mean", "delta_e.p95",
                                           "delta_e.worst_block", "changed", "lpips"):
        return True
    return name in COMPARE_METRICS


def _rules(table: Any, section: str, where: str) -> List[Rule]:
    if table is None:
        return []
    if not isinstance(table, dict):
        raise ConfigError(f"{where}: expected a table of metric = range")
    out = []
    for k, v in table.items():
        if k in ("image", "required"):
            continue
        if not known_metric(k, section):
            names = sorted(METRICS) if section == "targets" else sorted(COMPARE_METRICS)
            raise ConfigError(f"{where}: unknown metric '{k}'. Known: {', '.join(names)}")
        if isinstance(v, (list, tuple)) and len(v) == 2:
            out.append(Rule(k, _num(v[0]), _num(v[1])))
        elif isinstance(v, dict):
            bad = set(v) - {"min", "max", "abs_max"}
            if bad:
                raise ConfigError(f"{where}.{k}: unknown keys {sorted(bad)} (use min, max, abs_max)")
            out.append(Rule(k, _num(v.get("min")), _num(v.get("max")), _num(v.get("abs_max"))))
        else:
            raise ConfigError(f"{where}.{k}: use [min, max] or {{min = .., max = .., abs_max = ..}}")
    return out


def _num(v: Any) -> Optional[float]:
    return None if v is None else float(v)


def _merge_rules(base: List[Rule], over: List[Rule]) -> List[Rule]:
    names = {r.metric for r in over}
    return [r for r in base if r.metric not in names] + list(over)


def _dataclass_from(cls: Any, table: Dict[str, Any], where: str) -> Any:
    names = {f.name for f in fields(cls)}
    bad = set(table) - names
    if bad:
        raise ConfigError(f"{where}: unknown keys {sorted(bad)}. Known: {sorted(names)}")
    return cls(**table)


def load_config(path: str, overrides: Optional[Dict[str, Any]] = None) -> Config:
    """Read a config file. ``overrides`` (from the command line): ``params`` (added to every shot),
    ``set`` (property overrides added to every shot), ``shots`` (names to keep), and any
    ``CaptureSettings`` field."""
    path = os.path.abspath(path)
    with open(path, "rb") as f:
        raw = json.load(f) if path.endswith(".json") else tomllib.load(f)
    return config_from_dict(raw, path, overrides)


def config_from_dict(raw: Dict[str, Any], path: str, overrides: Optional[Dict[str, Any]] = None) -> Config:
    raw = copy.deepcopy(raw)
    root = os.path.dirname(os.path.abspath(path))
    ov = dict(overrides or {})
    proj = raw.get("project", {})
    project = os.path.normpath(os.path.join(root, proj.get("path", ".")))
    scene = proj.get("scene", "")

    cap_t = dict(raw.get("capture", {}))
    for k in [f.name for f in fields(CaptureSettings)]:
        if ov.get(k) is not None:
            cap_t[k] = ov[k]
    capture = _dataclass_from(CaptureSettings, cap_t, "[capture]")
    if capture.window not in ("minimized", "normal"):
        raise ConfigError("[capture] window: 'minimized' or 'normal'")

    paths = raw.get("paths", {})
    baseline_dir = os.path.normpath(os.path.join(root, paths.get("baseline", "look_check_baseline")))
    out_dir = os.path.normpath(os.path.join(root, paths.get("out", "look_check_out")))

    mp = _dataclass_from(MetricParams, raw.get("metric_params", {}), "[metric_params]")
    cp = _dataclass_from(CompareParams, raw.get("compare_params", {}), "[compare_params]")

    d = raw.get("defaults", {})
    d_targets = _rules(d.get("targets"), "targets", "[defaults.targets]")
    d_base = _rules(d.get("baseline"), "baseline", "[defaults.baseline]")
    d_ref = _rules(d.get("reference"), "reference", "[defaults.reference]")
    d_params = d.get("params", {})
    d_set = d.get("set", {})

    shots: List[Shot] = []
    seen = set()
    for i, s in enumerate(raw.get("shot", [])):
        where = f"[[shot]] #{i + 1}"
        s = dict(s)
        name = s.pop("name", None)
        if not name or not isinstance(name, str):
            raise ConfigError(f"{where}: needs a name")
        if name in seen:
            raise ConfigError(f"{where}: duplicate name '{name}'")
        seen.add(name)
        where = f"shot '{name}'"
        targets = _merge_rules(d_targets, _rules(s.pop("targets", None), "targets", f"{where} targets"))
        base = _merge_rules(d_base, _rules(s.pop("baseline", None), "baseline", f"{where} baseline"))
        ref_t = s.pop("reference", None)
        ref_img = None
        ref_req = False
        ref_rules: List[Rule] = []
        if isinstance(ref_t, str):
            ref_img = ref_t
            ref_rules = list(d_ref)
        elif isinstance(ref_t, dict):
            ref_img = ref_t.get("image")
            ref_req = bool(ref_t.get("required", False))
            ref_rules = _merge_rules(d_ref, _rules(ref_t, "reference", f"{where} reference"))
        if ref_img:
            ref_img = os.path.normpath(os.path.join(root, ref_img))
        params = {**d_params, **s.pop("params", {}), **ov.get("params", {})}
        sets = {**d_set, **s.pop("set", {}), **ov.get("set", {})}
        allowed = {f.name for f in fields(Shot)} - {"targets", "baseline_rules", "reference", "reference_rules",
                                                     "reference_required", "params", "set", "name"}
        bad = set(s) - allowed
        if bad:
            raise ConfigError(f"{where}: unknown keys {sorted(bad)}")
        shots.append(Shot(name=name, params=params, set=sets, targets=targets, baseline_rules=base,
                          reference=ref_img, reference_rules=ref_rules, reference_required=ref_req, **s))
    if not shots:
        raise ConfigError("no [[shot]] in the config")
    for s in shots:
        if not (s.scene or scene):
            raise ConfigError(f"shot '{s.name}': no scene ([project] scene or the shot's scene)")
    if ov.get("shots"):
        want = list(ov["shots"])
        missing = [n for n in want if n not in seen]
        if missing:
            raise ConfigError(f"unknown shot(s) {missing}; the config has {sorted(seen)}")
        shots = [s for s in shots if s.name in want]
    return Config(path=os.path.abspath(path), root=root, project=project, scene=scene, capture=capture,
                  shots=shots, baseline_dir=baseline_dir, out_dir=out_dir, metric_params=mp, compare_params=cp,
                  lpips=bool(raw.get("lpips", False)), require_baseline=bool(raw.get("require_baseline", False)))


def with_capture(cfg: Config, **kw: Any) -> Config:
    return replace(cfg, capture=replace(cfg.capture, **kw))
