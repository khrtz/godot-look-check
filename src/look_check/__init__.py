"""look-check: capture Godot scenes from fixed cameras, measure the look, judge it.

    from look_check import measure, compare, load_config, run

``measure(image)`` returns named metrics (``luma.mean``, ``clip.high``, ``white.cct_grayworld`` ...),
``compare(image, other)`` SSIM / CIEDE2000 / histogram distances and a diff heatmap,
``load_config(path)`` + ``run(cfg)`` the whole capture -> judge pipeline.
"""
__version__ = "0.1.0"

from .compare import COMPARE_METRICS, CompareParams, Comparison, compare, ssim  # noqa: E402
from .config import CaptureSettings, Config, ConfigError, Rule, Shot, load_config  # noqa: E402
from .judge import Check, check_rules  # noqa: E402
from .metrics import METRICS, Measurement, MetricParams, measure  # noqa: E402
from .pipeline import RunResult, ShotResult, evaluate, run  # noqa: E402

__all__ = [
    "measure", "Measurement", "MetricParams", "METRICS",
    "compare", "ssim", "Comparison", "CompareParams", "COMPARE_METRICS",
    "load_config", "Config", "CaptureSettings", "Shot", "Rule", "ConfigError",
    "check_rules", "Check", "run", "evaluate", "RunResult", "ShotResult",
]
