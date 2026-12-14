"""End to end with a real Godot (selected with -m godot; needs $GODOT, the demo assets from
scripts/fetch_assets.py, and a display: a desktop, or xvfb on Linux)."""
import os

import numpy as np
import pytest
from PIL import Image

from look_check import load_config
from look_check.capture import capture

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pytestmark = pytest.mark.godot


@pytest.fixture
def cfg():
    if not os.environ.get("GODOT"):
        pytest.skip("set GODOT to a Godot 4.7 executable")
    if not os.path.exists(os.path.join(ROOT, "demo", "assets", "venice_sunset_1k.hdr")):
        pytest.skip("run python scripts/fetch_assets.py first")
    return load_config(os.path.join(ROOT, "demo", "look_check.toml"), {"shots": ["day_spheres"], "frames": 20})


def test_capture_is_repeatable(cfg, tmp_path):
    a = capture(cfg, str(tmp_path / "a"))[0]
    b = capture(cfg, str(tmp_path / "b"))[0]
    assert a.status == b.status == "ok", (a.error, b.error)
    ia = np.asarray(Image.open(a.png))
    assert ia.shape == (cfg.capture.height, cfg.capture.width, 3)
    assert np.array_equal(ia, np.asarray(Image.open(b.png)))
    assert a.meta["engine"]["major"] == 4
    assert not os.path.exists(os.path.join(cfg.project, "override.cfg"))
