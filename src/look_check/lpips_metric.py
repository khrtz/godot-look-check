"""Optional LPIPS distance (``pip install "godot-look-check[lpips]"``).

Uses the ``lpips`` package (BSD-2-Clause, Zhang et al. 2018) with its AlexNet variant. The linear
calibration weights ship inside the package; the AlexNet backbone weights are downloaded by
torchvision on first use (BSD-3-Clause code; trained on ImageNet). Nothing is downloaded unless
this extra is installed and used.
"""
from __future__ import annotations

from typing import Any, Optional

import numpy as np

_MODEL: Optional[Any] = None


def lpips_distance(a: np.ndarray, b: np.ndarray) -> float:
    """LPIPS between two sRGB float arrays (h, w, 3) in 0..1 of the same size."""
    global _MODEL
    try:
        import lpips  # type: ignore[import-not-found]
        import torch  # type: ignore[import-not-found]
    except ImportError as e:  # pragma: no cover - depends on the extra
        raise RuntimeError('LPIPS needs the extra: pip install "godot-look-check[lpips]"') from e
    if _MODEL is None:
        _MODEL = lpips.LPIPS(net="alex", verbose=False).eval()

    def t(x: np.ndarray) -> "torch.Tensor":
        return torch.from_numpy(np.ascontiguousarray(x.transpose(2, 0, 1)))[None].float() * 2.0 - 1.0

    with torch.no_grad():
        return float(_MODEL(t(a), t(b)).item())
