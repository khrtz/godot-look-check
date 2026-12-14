"""Comparing two frames: pixel-wise (SSIM, CIEDE2000) and by distribution (Lab statistics,
histogram distances, metric deltas).

Pixel-wise metrics need the same framing (a baseline of the same shot). For a style reference with
other content (a screenshot you are aiming at), use ``pixelwise=False``: only the distribution
metrics are computed, and the images may differ in size.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional

import numpy as np
from PIL import Image

from ._image import (ImageLike, block_reduce_mean, delta_e2000, gaussian_blur, load_rgb, luma, srgb_to_lab)
from .metrics import DEFAULT_PARAMS, Measurement, MetricParams, measure


@dataclass(frozen=True)
class CompareParams:
    """Defaults: SSIM as in Wang et al. 2004 (Gaussian window sigma 1.5, K1 0.01, K2 0.03) on luma.
    ``block`` 32 px for the worst-block scores (a local change of about 1/40 of a 720p frame shows up
    there even when the mean barely moves). ``changed_de`` 5: CIEDE2000 above this is a visible
    change at a glance; around 1-2 is the just-noticeable difference."""

    ssim_sigma: float = 1.5
    k1: float = 0.01
    k2: float = 0.03
    block: int = 32
    changed_de: float = 5.0
    hist_bins: int = 64
    heat_max_de: float = 20.0


DEFAULT_COMPARE = CompareParams()

COMPARE_METRICS: Dict[str, tuple] = {
    "ssim": ("0..1", "mean structural similarity of luma (1 = identical)"),
    "ssim.worst_block": ("0..1", "lowest mean SSIM over 32x32 px blocks (local changes)"),
    "delta_e.mean": ("dE00", "mean CIEDE2000 difference"),
    "delta_e.p95": ("dE00", "95th percentile of CIEDE2000"),
    "delta_e.worst_block": ("dE00", "highest mean CIEDE2000 over 32x32 px blocks"),
    "changed": ("fraction", "pixels with CIEDE2000 > 5"),
    "lab.dL": ("Lab", "mean L* of this frame minus the other's"),
    "lab.da": ("Lab", "mean a* difference"),
    "lab.db": ("Lab", "mean b* difference"),
    "lab.dL_std": ("Lab", "standard deviation of L* difference (contrast change)"),
    "hist.emd": ("0..1", "earth mover's distance between the luma histograms (mean shift of brightness mass)"),
    "hist.chi2": ("", "symmetric chi-square distance of the luma histograms (0 = same)"),
    "hist.bhattacharyya": ("0..1", "Bhattacharyya distance (Hellinger form) of the luma histograms"),
    "hist.intersection": ("0..1", "histogram intersection (1 = same)"),
    "lpips": ("", "(extra) learned perceptual distance, AlexNet LPIPS 0.1 (0 = same)"),
    "delta.<metric>": ("", "difference of any measurement metric, this frame minus the other"),
}


@dataclass
class Comparison:
    """Scalars under dotted names, plus the per-pixel maps when pixel-wise."""

    values: Dict[str, float]
    ssim_map: Optional[np.ndarray] = field(default=None, repr=False)
    delta_e_map: Optional[np.ndarray] = field(default=None, repr=False)

    def __getitem__(self, key: str) -> float:
        return self.values[key]

    def heatmap(self, base: Optional[ImageLike] = None, max_de: float = DEFAULT_COMPARE.heat_max_de) -> Image.Image:
        """The CIEDE2000 map as an image: the (dimmed, grey) frame with the difference over it, dark
        red -> orange -> yellow -> white up to ``max_de``."""
        if self.delta_e_map is None:
            raise ValueError("no pixel-wise comparison (pixelwise=False)")
        return heatmap_image(self.delta_e_map, base, max_de)


def ssim_map(a: np.ndarray, b: np.ndarray, p: CompareParams = DEFAULT_COMPARE) -> np.ndarray:
    """Per-pixel SSIM of two single-channel images in 0..1."""
    a = a.astype(np.float64)
    b = b.astype(np.float64)
    c1 = (p.k1 * 1.0) ** 2
    c2 = (p.k2 * 1.0) ** 2
    s = p.ssim_sigma
    mu_a = gaussian_blur(a, s, 5)
    mu_b = gaussian_blur(b, s, 5)
    saa = gaussian_blur(a * a, s, 5) - mu_a * mu_a
    sbb = gaussian_blur(b * b, s, 5) - mu_b * mu_b
    sab = gaussian_blur(a * b, s, 5) - mu_a * mu_b
    return ((2 * mu_a * mu_b + c1) * (2 * sab + c2)) / ((mu_a ** 2 + mu_b ** 2 + c1) * (saa + sbb + c2))


def ssim(a: ImageLike, b: ImageLike, params: CompareParams = DEFAULT_COMPARE) -> float:
    """Mean SSIM of the luma of two same-sized frames."""
    return float(ssim_map(luma(load_rgb(a)), luma(load_rgb(b)), params).mean())


def _hist(y: np.ndarray, bins: int) -> np.ndarray:
    h, _ = np.histogram(y, bins=bins, range=(0.0, 1.0))
    return h.astype(np.float64) / max(1, y.size)


def histogram_distances(ya: np.ndarray, yb: np.ndarray, bins: int = 64) -> Dict[str, float]:
    ha, hb = _hist(ya, bins), _hist(yb, bins)
    s = ha + hb
    chi2 = float(0.5 * np.sum(np.where(s > 0, (ha - hb) ** 2 / np.where(s > 0, s, 1), 0.0)))
    bc = float(np.sum(np.sqrt(ha * hb)))
    return {
        "hist.emd": float(np.sum(np.abs(np.cumsum(ha) - np.cumsum(hb))) / bins),
        "hist.chi2": chi2,
        "hist.bhattacharyya": float(np.sqrt(max(0.0, 1.0 - bc))),
        "hist.intersection": float(np.minimum(ha, hb).sum()),
    }


def compare(image: ImageLike, other: ImageLike, pixelwise: bool = True,
            params: CompareParams = DEFAULT_COMPARE, metric_params: MetricParams = DEFAULT_PARAMS,
            measurements: Optional[tuple] = None, lpips: bool = False) -> Comparison:
    """Compare ``image`` (this capture) against ``other`` (baseline or reference).

    Signs: every ``d*``/``delta.*`` value is this frame minus the other. ``measurements`` may pass
    already computed (Measurement, Measurement) to skip measuring again."""
    a = load_rgb(image)
    b = load_rgb(other)
    ma, mb = measurements if measurements else (measure(a, params=metric_params), measure(b, params=metric_params))
    v: Dict[str, float] = {}
    lab_a = srgb_to_lab(a)
    lab_b = srgb_to_lab(b)
    v["lab.dL"] = float(lab_a[..., 0].mean() - lab_b[..., 0].mean())
    v["lab.da"] = float(lab_a[..., 1].mean() - lab_b[..., 1].mean())
    v["lab.db"] = float(lab_a[..., 2].mean() - lab_b[..., 2].mean())
    v["lab.dL_std"] = float(lab_a[..., 0].std() - lab_b[..., 0].std())
    ya, yb = luma(a), luma(b)
    v.update(histogram_distances(ya, yb, params.hist_bins))
    for k, x in ma.values.items():
        if k in mb.values:
            v["delta." + k] = float(x - mb.values[k])
    smap = dmap = None
    if pixelwise:
        if a.shape != b.shape:
            raise ValueError(f"pixel-wise comparison needs the same size: {a.shape[1]}x{a.shape[0]} vs "
                             f"{b.shape[1]}x{b.shape[0]}")
        smap = ssim_map(ya, yb, params)
        v["ssim"] = float(smap.mean())
        v["ssim.worst_block"] = float(block_reduce_mean(smap, params.block).min())
        dmap = delta_e2000(lab_a, lab_b)
        v["delta_e.mean"] = float(dmap.mean())
        v["delta_e.p95"] = float(np.percentile(dmap, 95))
        v["delta_e.worst_block"] = float(block_reduce_mean(dmap, params.block).max())
        v["changed"] = float((dmap > params.changed_de).mean())
        if lpips:
            from .lpips_metric import lpips_distance
            v["lpips"] = lpips_distance(a, b)
    return Comparison(values=v, ssim_map=smap, delta_e_map=dmap)


# dark red -> red -> orange -> yellow -> white
_HEAT = np.array([[0.0, 0.0, 0.0], [0.55, 0.0, 0.05], [0.9, 0.15, 0.05], [1.0, 0.55, 0.0],
                  [1.0, 0.9, 0.2], [1.0, 1.0, 1.0]])


def heatmap_image(de: np.ndarray, base: Optional[ImageLike] = None, max_de: float = 20.0) -> Image.Image:
    t = np.clip(de / max_de, 0.0, 1.0)
    pos = t * (len(_HEAT) - 1)
    i = np.minimum(pos.astype(int), len(_HEAT) - 2)
    f = (pos - i)[..., None]
    col = _HEAT[i] * (1 - f) + _HEAT[i + 1] * f
    if base is not None:
        g = luma(load_rgb(base))[..., None].astype(np.float64)
        under = np.repeat(0.12 + 0.3 * g, 3, axis=-1)
        alpha = np.clip(t * 3.0, 0.0, 1.0)[..., None]
        col = under * (1 - alpha) + col * alpha
    return Image.fromarray((np.clip(col, 0, 1) * 255 + 0.5).astype(np.uint8))
