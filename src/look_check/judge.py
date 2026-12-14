"""Rules -> pass / fail with reasons and a hint of what to change."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional

from ._image import srgb_to_linear
from .config import Rule


@dataclass
class Check:
    """One rule applied to one value. ``section`` is targets, baseline or reference."""

    section: str
    metric: str
    value: Optional[float]
    expected: str
    ok: bool
    message: str
    hint: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _fmt(x: float) -> str:
    if x == 0 or 1e-3 <= abs(x) < 1e5:
        return f"{x:.4g}"
    return f"{x:.3e}"


def _ev_hint(rule: Rule, value: float) -> str:
    """How many stops would bring a luma value into its range, through the sRGB curve only (the
    tonemapper bends the top, so treat it as a first step and measure again)."""
    lo = rule.min if rule.min is not None else value
    hi = rule.max if rule.max is not None else value
    goal = (lo + hi) / 2.0 if rule.min is not None and rule.max is not None else (lo if value < lo else hi)
    a = float(srgb_to_linear(max(value, 1e-4)))
    b = float(srgb_to_linear(max(goal, 1e-4)))
    ev = math.log2(b / a)
    word = "raise" if ev > 0 else "lower"
    return (f"{word} exposure (or the key/fill light) by about {abs(ev):.2f} EV "
            f"(estimate through the sRGB curve; the tonemapper compresses highlights, so measure again)")


def hint_for(section: str, rule: Rule, value: float, shot: str) -> str:
    m = rule.metric
    low = rule.min is not None and value < rule.min
    if section == "baseline":
        return (f"the frame differs from the approved baseline; open the diff heatmap. If the change is "
                f"intended, approve it: look-check baseline update --shot {shot} --note \"why\"")
    if section == "reference" and m.startswith("delta."):
        m = m[6:]
        low = rule.abs_max is None and rule.min is not None and value < rule.min
    if m.startswith("luma.") or m.startswith("lum.") or m == "color.L":
        if m.startswith("luma."):
            return _ev_hint(rule, value)
        return "raise exposure / light" if low else "lower exposure / light"
    if m == "exposure.ev":
        step = (rule.min - value) if low else ((rule.max - value) if rule.max is not None else 0.0)
        return f"{'raise' if low else 'lower'} exposure by at least {abs(step):.2f} EV"
    if m == "clip.high" or m == "blocks.bright":
        return ("highlights are blown: lower exposure, the sun/key energy or emissive strength, or use a "
                "tonemapper with a softer shoulder (AgX, Filmic)")
    if m == "clip.low" or m == "blocks.dark":
        return "large near-black areas: raise ambient / sky light or fill light, or check shadow and SSAO strength"
    if m.startswith("contrast."):
        return ("too flat: stronger key light against fill, less fog/haze, more SSAO" if low else
                "too harsh: more ambient/fill light, softer shadows, or a softer tonemapper")
    if m.startswith("white.cct"):
        return ("too warm (orange): cool the sun/sky colour or the grade" if low else
                "too cool (blue): warm the sun/sky colour or the grade")
    if m.startswith("white.cast") or m in ("color.a", "color.b", "white.rg", "white.bg"):
        return "colour cast: check light colours, sky tint, fog colour and the colour grade"
    if m in ("color.saturation", "color.chroma"):
        return ("washed out: check fog/haze amount and saturation in the grade" if low else
                "oversaturated: lower saturation in the grade or the albedo colours")
    if m.startswith("sharpness."):
        return ("soft: check 3D resolution scale, TAA/FSR sharpness, texture mipmaps/filtering, DOF" if low else
                "over-sharpened or aliased: check sharpening, MSAA/FXAA")
    if m.startswith("hdr."):
        return "check light energies and exposure before the tonemapper"
    if m.startswith("hist.") or m.startswith("lab."):
        return "the tonal distribution moved away from the reference; compare the histograms in the report"
    return ""


def check_rules(values: Dict[str, float], rules: List[Rule], section: str, shot: str = "") -> List[Check]:
    out = []
    for r in rules:
        v = values.get(r.metric)
        if v is None or (isinstance(v, float) and math.isnan(v)):
            why = "not available" + (" (needs [capture] hdr = true)" if r.metric.startswith("hdr.") else "")
            out.append(Check(section, r.metric, None, r.describe(), False, f"{r.metric}: {why}"))
            continue
        bad = []
        if r.min is not None and v < r.min:
            bad.append(f"below {r.min:g}")
        if r.max is not None and v > r.max:
            bad.append(f"above {r.max:g}")
        if r.abs_max is not None and abs(v) > r.abs_max:
            bad.append(f"|x| above {r.abs_max:g}")
        ok = not bad
        msg = f"{r.metric} = {_fmt(v)} (expected {r.describe()})" + ("" if ok else ": " + ", ".join(bad))
        out.append(Check(section, r.metric, float(v), r.describe(), ok, msg,
                         "" if ok else hint_for(section, r, float(v), shot)))
    return out
