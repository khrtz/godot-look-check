"""Image loading, colour conversions and small filters (NumPy only)."""
from __future__ import annotations

import os
from typing import Union

import numpy as np
from numpy.typing import NDArray
from PIL import Image

FloatImage = NDArray[np.float32]
ImageLike = Union[str, "os.PathLike[str]", Image.Image, np.ndarray]

# BT.709 / sRGB primaries, D65 white
REC709 = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
RGB_TO_XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                       [0.2126729, 0.7151522, 0.0721750],
                       [0.0193339, 0.1191920, 0.9503041]], dtype=np.float64)
D65 = np.array([0.95047, 1.0, 1.08883], dtype=np.float64)


def load_rgb(img: ImageLike) -> FloatImage:
    """Return an sRGB-encoded float32 array (h, w, 3) in 0..1. Alpha is dropped (not composited)."""
    if isinstance(img, np.ndarray):
        a = img
        if a.ndim == 2:
            a = np.stack([a] * 3, axis=-1)
        a = a[..., :3]
        if a.dtype == np.uint8:
            return a.astype(np.float32) / 255.0
        if a.dtype == np.uint16:
            return a.astype(np.float32) / 65535.0
        return np.clip(a.astype(np.float32), 0.0, 1.0)
    im = img if isinstance(img, Image.Image) else Image.open(os.fspath(img))
    if im.mode in ("I;16", "I;16B", "I"):
        a16 = np.asarray(im, dtype=np.float32) / 65535.0
        return np.stack([a16] * 3, axis=-1)
    return np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0


def load_hdr(path: Union[str, "os.PathLike[str]"]) -> FloatImage:
    """Load the linear HDR frame written by the Godot runner (<shot>.hdr.npy, float16 h x w x 3)."""
    return np.load(os.fspath(path)).astype(np.float32)[..., :3]


def srgb_to_linear(v: NDArray) -> NDArray:
    v = np.asarray(v, dtype=np.float32)
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4).astype(np.float32)


def linear_to_srgb(v: NDArray) -> NDArray:
    v = np.clip(np.asarray(v, dtype=np.float32), 0.0, None)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * np.power(v, 1 / 2.4) - 0.055).astype(np.float32)


def luma(rgb: FloatImage) -> NDArray[np.float32]:
    """Rec.709 weights applied to the sRGB-encoded values (what a viewer perceives as brightness;
    the unit of the look targets measured in the original project)."""
    return (rgb @ REC709).astype(np.float32)


def rel_luminance(lin: FloatImage) -> NDArray[np.float32]:
    """BT.709 relative luminance Y of linear RGB."""
    return (lin @ REC709).astype(np.float32)


def linear_to_xyz(lin: NDArray) -> NDArray[np.float64]:
    return np.asarray(lin, dtype=np.float64) @ RGB_TO_XYZ.T


def xyz_to_lab(xyz: NDArray) -> NDArray[np.float64]:
    t = np.asarray(xyz, dtype=np.float64) / D65
    d = 6.0 / 29.0
    f = np.where(t > d ** 3, np.cbrt(t), t / (3 * d * d) + 4.0 / 29.0)
    L = 116.0 * f[..., 1] - 16.0
    a = 500.0 * (f[..., 0] - f[..., 1])
    b = 200.0 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1)


def srgb_to_lab(rgb: FloatImage) -> NDArray[np.float64]:
    return xyz_to_lab(linear_to_xyz(srgb_to_linear(rgb)))


def cct_mccamy(xyz: NDArray) -> float:
    """Correlated colour temperature (K) of an XYZ colour by McCamy's cubic (good to a few tens of
    kelvin between about 2000 K and 12500 K). sRGB white (D65) gives about 6500 K."""
    X, Y, Z = (float(v) for v in np.asarray(xyz, dtype=np.float64).reshape(3))
    s = X + Y + Z
    if s <= 0:
        return float("nan")
    x, y = X / s, Y / s
    n = (x - 0.3320) / (0.1858 - y)
    return float(449.0 * n ** 3 + 3525.0 * n ** 2 + 6823.3 * n + 5520.33)


def delta_e2000(lab1: NDArray, lab2: NDArray) -> NDArray[np.float64]:
    """CIEDE2000 colour difference, element-wise over (..., 3) Lab arrays (kL = kC = kH = 1)."""
    L1, a1, b1 = lab1[..., 0], lab1[..., 1], lab1[..., 2]
    L2, a2, b2 = lab2[..., 0], lab2[..., 1], lab2[..., 2]
    C1 = np.hypot(a1, b1)
    C2 = np.hypot(a2, b2)
    Cm = (C1 + C2) / 2.0
    G = 0.5 * (1.0 - np.sqrt(Cm ** 7 / (Cm ** 7 + 25.0 ** 7)))
    a1p = (1.0 + G) * a1
    a2p = (1.0 + G) * a2
    C1p = np.hypot(a1p, b1)
    C2p = np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360.0
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360.0
    dLp = L2 - L1
    dCp = C2p - C1p
    dh = h2p - h1p
    dh = np.where(dh > 180.0, dh - 360.0, dh)
    dh = np.where(dh < -180.0, dh + 360.0, dh)
    dh = np.where(C1p * C2p == 0, 0.0, dh)
    dHp = 2.0 * np.sqrt(C1p * C2p) * np.sin(np.radians(dh) / 2.0)
    Lpm = (L1 + L2) / 2.0
    Cpm = (C1p + C2p) / 2.0
    hsum = h1p + h2p
    hpm = np.where(np.abs(h1p - h2p) > 180.0, (hsum + 360.0) / 2.0, hsum / 2.0)
    hpm = np.where(hpm >= 360.0, hpm - 360.0, hpm)
    hpm = np.where(C1p * C2p == 0, hsum, hpm)
    T = (1.0 - 0.17 * np.cos(np.radians(hpm - 30.0)) + 0.24 * np.cos(np.radians(2.0 * hpm))
         + 0.32 * np.cos(np.radians(3.0 * hpm + 6.0)) - 0.20 * np.cos(np.radians(4.0 * hpm - 63.0)))
    dtheta = 30.0 * np.exp(-(((hpm - 275.0) / 25.0) ** 2))
    Rc = 2.0 * np.sqrt(Cpm ** 7 / (Cpm ** 7 + 25.0 ** 7))
    Sl = 1.0 + 0.015 * (Lpm - 50.0) ** 2 / np.sqrt(20.0 + (Lpm - 50.0) ** 2)
    Sc = 1.0 + 0.045 * Cpm
    Sh = 1.0 + 0.015 * Cpm * T
    Rt = -np.sin(np.radians(2.0 * dtheta)) * Rc
    return np.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh))


def gaussian_kernel(sigma: float, radius: int) -> NDArray[np.float64]:
    x = np.arange(-radius, radius + 1, dtype=np.float64)
    k = np.exp(-(x * x) / (2.0 * sigma * sigma))
    return k / k.sum()


def _conv_axis(a: NDArray, k: NDArray, axis: int) -> NDArray:
    r = len(k) // 2
    pad = [(0, 0)] * a.ndim
    pad[axis] = (r, r)
    p = np.pad(a, pad, mode="reflect")
    out = np.zeros_like(a, dtype=np.float64)
    n = a.shape[axis]
    for i, w in enumerate(k):
        sl = [slice(None)] * a.ndim
        sl[axis] = slice(i, i + n)
        out += w * p[tuple(sl)]
    return out


def gaussian_blur(a: NDArray, sigma: float, radius: int | None = None) -> NDArray[np.float64]:
    """Separable Gaussian blur of a 2-D array (reflect padding)."""
    radius = int(np.ceil(3.5 * sigma)) if radius is None else radius
    k = gaussian_kernel(sigma, radius)
    return _conv_axis(_conv_axis(np.asarray(a, dtype=np.float64), k, 0), k, 1)


def box_mean(a: NDArray, size: int) -> NDArray[np.float64]:
    """Mean over a size x size window around each pixel (integral image, edge padding)."""
    r = size // 2
    p = np.pad(np.asarray(a, dtype=np.float64), r, mode="edge")
    c = np.cumsum(np.cumsum(p, axis=0), axis=1)
    c = np.pad(c, ((1, 0), (1, 0)))
    h, w = a.shape
    s = c[size:size + h, size:size + w] - c[0:h, size:size + w] - c[size:size + h, 0:w] + c[0:h, 0:w]
    return s / float(size * size)


def block_reduce_mean(a: NDArray, block: int) -> NDArray[np.float64]:
    """Mean over non-overlapping block x block tiles (the ragged edge is dropped)."""
    h, w = a.shape[:2]
    hb, wb = h // block, w // block
    if hb == 0 or wb == 0:
        return np.asarray(a, dtype=np.float64).mean(axis=(0, 1), keepdims=True)
    t = np.asarray(a[:hb * block, :wb * block], dtype=np.float64)
    return t.reshape(hb, block, wb, block, *a.shape[2:]).mean(axis=(1, 3))
