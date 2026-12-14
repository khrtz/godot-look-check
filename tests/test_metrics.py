"""Metrics on synthetic images with known answers."""
import math

import numpy as np
import pytest

from look_check import measure
from look_check._image import linear_to_srgb, srgb_to_linear
from look_check.metrics import measure_hdr


def flat(v, h=120, w=160):
    return np.full((h, w, 3), v, dtype=np.float32)


def test_luma_of_grey_is_its_value():
    m = measure(flat(0.42))
    assert m["luma.mean"] == pytest.approx(0.42, abs=1e-6)
    assert m["luma.median"] == pytest.approx(0.42, abs=1e-6)
    assert m["lum.mean"] == pytest.approx(float(srgb_to_linear(np.float32(0.42))), abs=1e-5)


def test_luma_weights_rec709():
    img = np.zeros((10, 10, 3), np.float32)
    img[..., 1] = 1.0  # pure green
    assert measure(img)["luma.mean"] == pytest.approx(0.7152, abs=1e-6)


def test_exposure_ev_one_stop_over_key():
    v = float(linear_to_srgb(np.float32(0.36)))
    m = measure(flat(v))
    assert m["exposure.ev"] == pytest.approx(1.0, abs=0.01)


def test_known_clipping_fractions():
    img = flat(0.5, 100, 100)
    img[:7, :, :] = 1.0          # 7 % white
    img[7:10, :, :] = 0.0        # 3 % black
    m = measure(img)
    assert m["clip.high"] == pytest.approx(0.07, abs=1e-9)
    assert m["clip.low"] == pytest.approx(0.03, abs=1e-9)


def test_one_saturated_channel_counts_as_clipped():
    img = flat(0.3, 10, 10)
    img[:5, :, 0] = 1.0          # red channel blown in half the frame
    assert measure(img)["clip.high"] == pytest.approx(0.5)


def test_dark_blocks():
    img = flat(0.5, 80, 160)
    img[:, :80] = 0.02           # the left half (2 of 4 blocks of 40 px) is near-black
    assert measure(img)["blocks.dark"] == pytest.approx(0.5)


def test_rms_contrast_and_dynamic_range():
    img = flat(0.0, 100, 100)
    img[:, 50:] = 1.0
    m = measure(img)
    assert m["contrast.rms"] == pytest.approx(0.5, abs=1e-6)
    lo = float(srgb_to_linear(np.float32(0.25)))
    img2 = flat(0.25, 100, 100)
    img2[:, 50:] = float(linear_to_srgb(np.float32(lo * 8)))  # 3 stops brighter
    assert measure(img2)["contrast.dynamic_range_ev"] == pytest.approx(3.0, abs=0.02)


def test_neutral_grey_is_d65():
    m = measure(flat(0.5))
    assert m["white.cct_grayworld"] == pytest.approx(6504, abs=60)
    assert m["white.cast"] == pytest.approx(0.0, abs=0.05)
    assert m["color.saturation"] == pytest.approx(0.0)


def test_warm_and_cool_casts():
    lin = np.full((50, 50, 3), 0.2, np.float32)
    warm = lin * np.array([1.25, 1.0, 0.7], np.float32)
    cool = lin * np.array([0.8, 1.0, 1.3], np.float32)
    mw = measure(linear_to_srgb(warm))
    mc = measure(linear_to_srgb(cool))
    assert mw["white.cct_grayworld"] < 5000 < 6500 < mc["white.cct_grayworld"]
    assert mw["white.cast_b"] > 5 and mc["white.cast_b"] < -5
    assert mw["white.rg"] == pytest.approx(1.25, abs=1e-4)
    assert mc["white.bg"] == pytest.approx(1.3, abs=1e-4)


def test_blur_lowers_sharpness():
    rng = np.random.default_rng(0)
    img = rng.random((128, 128, 3)).astype(np.float32)
    k = np.ones(5) / 5
    blur = img.copy()
    for ax in (0, 1):
        blur = np.apply_along_axis(lambda r: np.convolve(r, k, mode="same"), ax, blur)
    a, b = measure(img), measure(blur)
    assert b["sharpness.laplacian_var"] < 0.2 * a["sharpness.laplacian_var"]
    assert b["sharpness.tenengrad"] < a["sharpness.tenengrad"]
    assert b["contrast.local"] < a["contrast.local"]


def test_histogram_sums_to_one():
    rng = np.random.default_rng(1)
    m = measure(rng.random((64, 64, 3)).astype(np.float32))
    assert sum(m.histogram) == pytest.approx(1.0)
    assert len(m.histogram) == 64


def test_uint8_and_file_input_agree(tmp_path):
    from PIL import Image
    rng = np.random.default_rng(2)
    a8 = (rng.random((40, 60, 3)) * 255).astype(np.uint8)
    p = tmp_path / "x.png"
    Image.fromarray(a8).save(p)
    assert measure(str(p))["luma.mean"] == pytest.approx(measure(a8)["luma.mean"], abs=1e-7)


def test_hdr_metrics_from_npy(tmp_path):
    a = np.full((100, 100, 3), 0.18, np.float16)
    a[:10] = 4.0                 # 10 % above 1
    a[0, 0] = 100.0
    p = tmp_path / "s.hdr.npy"
    np.save(p, a)
    m = measure_hdr(str(p))
    assert m["hdr.over_1"] == pytest.approx(0.10)
    assert m["hdr.max"] == pytest.approx(100.0, rel=1e-3)
    assert m["hdr.p99"] == pytest.approx(4.0, rel=1e-3)
    expected = math.exp(0.9 * math.log(0.18 + 1 / 4096) + 0.1 * math.log(4.0 + 1 / 4096))
    assert m["hdr.log_avg"] == pytest.approx(expected, rel=0.02)
