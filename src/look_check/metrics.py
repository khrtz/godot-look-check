"""Named look metrics of one frame.

All metrics are plain floats under dotted names (``luma.mean``, ``clip.high``, ...) so that a config
file, a JSON result and an agent can refer to them the same way. ``METRICS`` documents each one.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Union

import numpy as np

from ._image import (ImageLike, block_reduce_mean, box_mean, cct_mccamy, linear_to_xyz, load_hdr, load_rgb,
                     luma, rel_luminance, srgb_to_lab, srgb_to_linear, xyz_to_lab)


@dataclass(frozen=True)
class MetricParams:
    """Tuning values of the measurements. Defaults and where they come from:

    - ``dark_block``/``dark_block_luma``: 40 x 40 px blocks with a mean luma below 0.08 were the
      "large near-black area" check of the original project's brightness script (pbr_lum.py).
    - ``key``: 0.18 linear (mid grey) is the usual exposure key; ``exposure.ev`` is the log-average
      luminance against it.
    - ``clip_high``/``clip_low``: 250/255 and 5/255 on the brightest / darkest channel.
    - ``local_window``: 15 px for the local contrast (about the size of a texture detail at 720p).
    - ``white_patch``: brightest 2 % of pixels for the white-patch colour estimate.
    """

    dark_block: int = 40
    dark_block_luma: float = 0.08
    bright_block_luma: float = 0.92
    key: float = 0.18
    clip_high: float = 250.0 / 255.0
    clip_low: float = 5.0 / 255.0
    local_window: int = 15
    white_patch: float = 0.02
    hist_bins: int = 64
    eps: float = 1.0 / 4096.0


DEFAULT_PARAMS = MetricParams()

# name -> (unit, description). Kept in one table so `look-check list-metrics` and the docs agree.
METRICS: Dict[str, tuple] = {
    "luma.mean": ("0..1", "mean of Rec.709 weights on the sRGB-encoded values (perceived brightness)"),
    "luma.median": ("0..1", "median luma"),
    "luma.std": ("0..1", "standard deviation of luma (= contrast.rms)"),
    "luma.p01": ("0..1", "1st percentile of luma"),
    "luma.p05": ("0..1", "5th percentile of luma"),
    "luma.p10": ("0..1", "10th percentile of luma"),
    "luma.p90": ("0..1", "90th percentile of luma"),
    "luma.p95": ("0..1", "95th percentile of luma"),
    "luma.p99": ("0..1", "99th percentile of luma"),
    "lum.mean": ("linear", "mean BT.709 relative luminance Y of the linearised frame"),
    "lum.log_avg": ("linear", "log-average (geometric mean) of Y"),
    "exposure.ev": ("EV", "log2(lum.log_avg / key): 0 = average at mid grey, +1 = one stop brighter"),
    "clip.high": ("fraction", "pixels whose brightest channel >= clip_high (blown highlights)"),
    "clip.low": ("fraction", "pixels whose brightest channel <= clip_low (crushed blacks)"),
    "blocks.dark": ("fraction", "40x40 px blocks with mean luma < 0.08 (large near-black areas)"),
    "blocks.bright": ("fraction", "40x40 px blocks with mean luma > 0.92 (large washed-out areas)"),
    "contrast.rms": ("0..1", "RMS contrast: standard deviation of luma"),
    "contrast.dynamic_range_ev": ("EV", "log2(p99 / p01) of Y: stops between the darkest and brightest 1 %"),
    "contrast.local": ("0..1", "mean local standard deviation of luma in a 15 px window"),
    "color.saturation": ("0..1", "mean HSV saturation"),
    "color.chroma": ("Lab", "mean CIELAB chroma C*"),
    "color.L": ("Lab", "mean CIELAB L*"),
    "color.a": ("Lab", "mean CIELAB a* (+ red, - green)"),
    "color.b": ("Lab", "mean CIELAB b* (+ yellow, - blue)"),
    "white.cct_grayworld": ("K", "colour temperature of the mean linear colour (grey-world estimate)"),
    "white.cct_whitepatch": ("K", "colour temperature of the brightest 2 % of pixels (white-patch estimate)"),
    "white.cast_a": ("Lab", "a* of the grey-world colour at L* 50: the red/green cast"),
    "white.cast_b": ("Lab", "b* of the grey-world colour at L* 50: the yellow/blue cast"),
    "white.cast": ("Lab", "length of (cast_a, cast_b)"),
    "white.rg": ("ratio", "mean linear R / mean linear G"),
    "white.bg": ("ratio", "mean linear B / mean linear G"),
    "sharpness.laplacian_var": ("1e-3", "variance of the 4-neighbour Laplacian of luma, x 1000"),
    "sharpness.tenengrad": ("1e-3", "mean squared Sobel gradient of luma, x 1000"),
    "hdr.max": ("linear", "(HDR frame) largest Y"),
    "hdr.p99": ("linear", "(HDR frame) 99th percentile of Y"),
    "hdr.log_avg": ("linear", "(HDR frame) log-average Y after exposure, before the tonemapper"),
    "hdr.over_1": ("fraction", "(HDR frame) pixels with Y > 1 (what the tonemapper has to compress)"),
    "hdr.dynamic_range_ev": ("EV", "(HDR frame) log2(p99.9 / p0.1) of Y"),
}


@dataclass
class Measurement:
    """The metrics of one frame. ``values`` holds every scalar under its dotted name; ``histogram`` is
    the luma histogram (fractions per bin over 0..1)."""

    values: Dict[str, float]
    histogram: List[float] = field(default_factory=list)
    width: int = 0
    height: int = 0

    def __getitem__(self, key: str) -> float:
        return self.values[key]

    def to_dict(self) -> dict:
        return asdict(self)


def _pct(a: np.ndarray, qs: List[float]) -> List[float]:
    return [float(v) for v in np.percentile(a, qs)]


def measure(image: ImageLike, hdr: Optional[Union[str, np.ndarray]] = None,
            params: MetricParams = DEFAULT_PARAMS) -> Measurement:
    """Measure an sRGB frame (path, PIL image or array). ``hdr`` is the optional linear frame
    (``<shot>.hdr.npy`` path or array) for the ``hdr.*`` metrics."""
    rgb = load_rgb(image)
    h, w = rgb.shape[:2]
    p = params
    v: Dict[str, float] = {}

    y_enc = luma(rgb)
    p01, p05, p10, p50, p90, p95, p99 = _pct(y_enc, [1, 5, 10, 50, 90, 95, 99])
    v["luma.mean"] = float(y_enc.mean())
    v["luma.median"] = p50
    v["luma.std"] = float(y_enc.std())
    v["luma.p01"], v["luma.p05"], v["luma.p10"] = p01, p05, p10
    v["luma.p90"], v["luma.p95"], v["luma.p99"] = p90, p95, p99

    lin = srgb_to_linear(rgb)
    Y = rel_luminance(lin)
    v["lum.mean"] = float(Y.mean())
    log_avg = float(np.exp(np.log(Y.astype(np.float64) + p.eps).mean()))
    v["lum.log_avg"] = log_avg
    v["exposure.ev"] = float(np.log2(log_avg / p.key))

    mx = rgb.max(axis=-1)
    v["clip.high"] = float((mx >= p.clip_high).mean())
    v["clip.low"] = float((mx <= p.clip_low).mean())
    blocks = block_reduce_mean(y_enc, p.dark_block)
    v["blocks.dark"] = float((blocks < p.dark_block_luma).mean())
    v["blocks.bright"] = float((blocks > p.bright_block_luma).mean())

    v["contrast.rms"] = v["luma.std"]
    y01, y99 = _pct(Y, [1, 99])
    v["contrast.dynamic_range_ev"] = float(np.log2((y99 + p.eps) / (y01 + p.eps)))
    m1 = box_mean(y_enc, p.local_window)
    m2 = box_mean(y_enc.astype(np.float64) ** 2, p.local_window)
    v["contrast.local"] = float(np.sqrt(np.clip(m2 - m1 * m1, 0.0, None)).mean())

    mn = rgb.min(axis=-1)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    v["color.saturation"] = float(sat.mean())
    lab = srgb_to_lab(rgb)
    v["color.L"] = float(lab[..., 0].mean())
    v["color.a"] = float(lab[..., 1].mean())
    v["color.b"] = float(lab[..., 2].mean())
    v["color.chroma"] = float(np.hypot(lab[..., 1], lab[..., 2]).mean())

    mean_lin = lin.reshape(-1, 3).astype(np.float64).mean(axis=0)
    v["white.cct_grayworld"] = cct_mccamy(linear_to_xyz(mean_lin))
    thr = np.quantile(Y, 1.0 - p.white_patch)
    top = lin[Y >= thr].reshape(-1, 3).astype(np.float64)
    v["white.cct_whitepatch"] = cct_mccamy(linear_to_xyz(top.mean(axis=0))) if len(top) else float("nan")
    gy = float(mean_lin @ np.array([0.2126, 0.7152, 0.0722]))
    scaled = mean_lin * (0.1842 / gy) if gy > 0 else mean_lin  # Y 0.1842 = L* 50
    cast = xyz_to_lab(linear_to_xyz(scaled))
    v["white.cast_a"] = float(cast[1])
    v["white.cast_b"] = float(cast[2])
    v["white.cast"] = float(np.hypot(cast[1], cast[2]))
    g = max(float(mean_lin[1]), 1e-9)
    v["white.rg"] = float(mean_lin[0] / g)
    v["white.bg"] = float(mean_lin[2] / g)

    yd = y_enc.astype(np.float64)
    lap = (yd[1:-1, :-2] + yd[1:-1, 2:] + yd[:-2, 1:-1] + yd[2:, 1:-1] - 4.0 * yd[1:-1, 1:-1])
    v["sharpness.laplacian_var"] = float(lap.var() * 1000.0)
    gx = (yd[:-2, 2:] + 2 * yd[1:-1, 2:] + yd[2:, 2:]) - (yd[:-2, :-2] + 2 * yd[1:-1, :-2] + yd[2:, :-2])
    gyy = (yd[2:, :-2] + 2 * yd[2:, 1:-1] + yd[2:, 2:]) - (yd[:-2, :-2] + 2 * yd[:-2, 1:-1] + yd[:-2, 2:])
    v["sharpness.tenengrad"] = float((gx * gx + gyy * gyy).mean() * 1000.0)

    if hdr is not None:
        v.update(measure_hdr(hdr, params))

    hist, _ = np.histogram(y_enc, bins=p.hist_bins, range=(0.0, 1.0))
    return Measurement(values=v, histogram=[float(x) for x in hist / max(1, y_enc.size)], width=w, height=h)


def measure_hdr(hdr: Union[str, np.ndarray], params: MetricParams = DEFAULT_PARAMS) -> Dict[str, float]:
    """``hdr.*`` metrics of a linear frame (array or .npy path)."""
    a = load_hdr(hdr) if isinstance(hdr, str) else np.asarray(hdr, dtype=np.float32)[..., :3]
    a = np.where(np.isfinite(a), np.clip(a, 0.0, None), 0.0)
    Y = rel_luminance(a).astype(np.float64)
    lo, p99, hi = (float(x) for x in np.percentile(Y, [0.1, 99, 99.9]))
    return {
        "hdr.max": float(Y.max()),
        "hdr.p99": p99,
        "hdr.log_avg": float(np.exp(np.log(Y + params.eps).mean())),
        "hdr.over_1": float((Y > 1.0).mean()),
        "hdr.dynamic_range_ev": float(np.log2((hi + params.eps) / (lo + params.eps))),
    }
