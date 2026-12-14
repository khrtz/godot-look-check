"""Pixel-wise and distribution comparisons on synthetic images."""
import numpy as np
import pytest

from look_check import compare, ssim
from look_check._image import delta_e2000
from look_check.compare import histogram_distances, ssim_map


def texture(seed=0, h=96, w=128):
    rng = np.random.default_rng(seed)
    base = rng.random((h // 8, w // 8)).repeat(8, 0).repeat(8, 1)
    return np.stack([base * 0.8 + 0.1] * 3, axis=-1).astype(np.float32)


def test_ssim_identical_is_one():
    t = texture()
    assert ssim(t, t) == pytest.approx(1.0)


def test_ssim_of_two_constants_matches_the_formula():
    # zero variance: SSIM = (2 mu_a mu_b + C1) / (mu_a^2 + mu_b^2 + C1), C1 = (0.01)^2
    c1 = 0.01 ** 2
    expected = (2 * 0.5 * 0.6 + c1) / (0.25 + 0.36 + c1)
    m = ssim_map(np.full((32, 32), 0.5), np.full((32, 32), 0.6))
    assert m.mean() == pytest.approx(expected, rel=1e-9)


def test_ssim_falls_with_shift_and_is_symmetric():
    t = texture(3)
    s1 = ssim(t, np.roll(t, 1, axis=1))
    s4 = ssim(t, np.roll(t, 4, axis=1))
    assert 1.0 > s1 > s4
    assert ssim(np.roll(t, 4, axis=1), t) == pytest.approx(s4)


def test_local_change_shows_in_worst_block_not_in_mean():
    t = texture(5, 256, 256)
    u = t.copy()
    u[100:132, 100:132] = 0.95            # 1.6 % of the frame
    c = compare(u, t)
    assert c["ssim"] > 0.97
    assert c["ssim.worst_block"] < 0.5
    assert c["changed"] == pytest.approx(32 * 32 / 256 ** 2, rel=0.2)


@pytest.mark.parametrize("lab1,lab2,expected", [
    # Sharma, Wu & Dalal (2005) test data
    ((50.0, 2.6772, -79.7751), (50.0, 0.0, -82.7485), 2.0425),
    ((50.0, 3.1571, -77.2803), (50.0, 0.0, -82.7485), 2.8615),
    ((50.0, 2.5, 0.0), (73.0, 25.0, -18.0), 27.1492),
    ((60.2574, -34.0099, 36.2677), (60.4626, -34.1751, 39.4387), 1.2644),
    ((2.0776, 0.0795, -1.1350), (0.9033, -0.0636, -0.5514), 0.9082),
])
def test_ciede2000_reference_pairs(lab1, lab2, expected):
    assert float(delta_e2000(np.array(lab1), np.array(lab2))) == pytest.approx(expected, abs=1e-4)


def test_histogram_emd_is_the_brightness_shift():
    a = np.full(10000, 0.25)
    b = np.full(10000, 0.75)
    d = histogram_distances(a, b, 64)
    assert d["hist.emd"] == pytest.approx(0.5, abs=1 / 64)
    assert d["hist.intersection"] == pytest.approx(0.0)
    assert histogram_distances(a, a, 64)["hist.chi2"] == pytest.approx(0.0)


def test_distribution_compare_takes_other_sizes_and_signs():
    a = np.full((40, 60, 3), 0.6, np.float32)
    b = np.full((90, 30, 3), 0.4, np.float32)
    c = compare(a, b, pixelwise=False)
    assert "ssim" not in c.values
    assert c["delta.luma.mean"] == pytest.approx(0.2, abs=1e-6)
    assert c["lab.dL"] > 0
    with pytest.raises(ValueError):
        compare(a, b)


def test_heatmap_is_bright_where_changed():
    t = texture(7)
    u = t.copy()
    u[:16, :16] = 0.0
    img = np.asarray(compare(u, t).heatmap(u))
    assert img.shape == t.shape
    assert img[:16, :16].mean() > img[40:, 40:].mean() + 40
