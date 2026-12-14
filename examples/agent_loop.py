"""A minimal "change -> capture -> measure" loop, the way an agent would drive look-check.

The change here is one number (the demo's tonemap exposure, passed with --set) so the example runs
on its own. An agent editing scene files, materials or lights works the same way: run, read
result.json (exit code + failed checks + machine-readable suggestions), change, run again.

    python examples/agent_loop.py --start-exposure 2.0
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys

CONFIG = "demo/look_check.toml"
PROP = "WorldEnvironment:environment:tonemap_exposure"


def look_check(shot: str, exposure: float) -> dict:
    r = subprocess.run(["look-check", "run", "-c", CONFIG, "--shot", shot, "--set", f"{PROP}={exposure:.4f}",
                        "--json", "-q"], capture_output=True, text=True)
    if r.returncode == 3:
        sys.exit(r.stderr)
    return json.loads(r.stdout)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shot", default="day_wide")
    ap.add_argument("--start-exposure", type=float, default=2.0)
    ap.add_argument("--max-steps", type=int, default=6)
    a = ap.parse_args()
    exposure = a.start_exposure
    for step in range(1, a.max_steps + 1):
        res = look_check(a.shot, exposure)
        shot = res["shots"][0]
        targets = [c for c in shot["failed"] if c["section"] == "targets"]
        print(f"step {step}: exposure {exposure:.3f}  luma.mean {shot['metrics']['luma.mean']:.3f}  "
              f"exit {res['exit_code']}  failed targets: {[c['metric'] for c in targets] or 'none'}")
        if not targets:
            print("targets met" + ("" if res["ok"] else " (the baseline comparison still differs: "
                                                         "approve with look-check baseline update if intended)"))
            return 0
        ev = next((c["suggest"]["exposure_ev"] for c in targets if "exposure_ev" in c.get("suggest", {})), None)
        if ev is None:
            print("no exposure suggestion for: " + "; ".join(c["message"] for c in targets))
            return 1
        exposure *= 2.0 ** ev
    return 1


if __name__ == "__main__":
    sys.exit(main())
