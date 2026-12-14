"""LPIPS extra (selected with -m lpips; needs pip install ".[lpips]" and downloads AlexNet weights)."""
import numpy as np
import pytest

pytestmark = pytest.mark.lpips


def test_lpips_identical_is_zero_and_noise_is_not():
    pytest.importorskip("lpips")
    from look_check.lpips_metric import lpips_distance
    rng = np.random.default_rng(0)
    a = rng.random((64, 64, 3)).astype(np.float32)
    b = np.clip(a + rng.normal(0, 0.2, a.shape), 0, 1).astype(np.float32)
    assert lpips_distance(a, a) == pytest.approx(0.0, abs=1e-6)
    assert lpips_distance(a, b) > 0.05
