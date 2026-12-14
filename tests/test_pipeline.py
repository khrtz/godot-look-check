"""Config, judging, baselines and reports without Godot (captures are written by the test)."""
import json
import os
import shutil
import subprocess

import numpy as np
import pytest
from PIL import Image

from look_check import ConfigError, load_config
from look_check import baseline as bl
from look_check.capture import MARK, ShotCapture, WindowOverride
from look_check.cli import main
from look_check.config import Rule, config_from_dict
from look_check.judge import check_rules
from look_check.pipeline import EXIT_ERROR, EXIT_FAIL, EXIT_PASS, evaluate, load_captures, new_run_dir
from look_check.report import write_reports

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
META = {"engine": {"string": "4.7-stable (official)"}, "rendering_method": "forward_plus", "os": "Windows",
        "adapter": "test", "rendering_driver": "vulkan", "errors": []}


def scene(shift=0, bright=0.0, seed=0):
    rng = np.random.default_rng(seed)
    base = rng.random((9, 16)).repeat(20, 0).repeat(20, 1)
    img = np.stack([base * 0.5 + 0.2, base * 0.45 + 0.22, base * 0.4 + 0.2], -1) + bright
    return (np.clip(np.roll(img, shift, axis=1), 0, 1) * 255).astype(np.uint8)


def make_cfg(tmp, extra=""):
    text = f"""
[project]
path = "."
scene = "res://x.tscn"
[paths]
baseline = "base"
out = "out"
[defaults.baseline]
ssim = {{ min = 0.99 }}
[[shot]]
name = "a"
camera = "Cam"
[shot.targets]
"luma.mean" = [0.30, 0.50]
[[shot]]
name = "b"
{extra}
"""
    p = tmp / "lc.toml"
    p.write_text(text)
    return load_config(str(p))


def fake_run(cfg, images):
    rid, d = new_run_dir(cfg)
    caps = []
    for name, arr in images.items():
        sd = os.path.join(d, "shots")
        if arr is None:
            caps.append(ShotCapture(name=name, status="timeout", error="no result after 1 s"))
            continue
        png = os.path.join(sd, name + ".png")
        Image.fromarray(arr).save(png)
        with open(os.path.join(sd, name + ".meta.json"), "w") as f:
            json.dump(META, f)
        caps.append(ShotCapture(name=name, status="ok", png=png, meta=META))
    return rid, d, caps


def test_demo_config_loads():
    cfg = load_config(os.path.join(ROOT, "demo", "look_check.toml"))
    assert [s.name for s in cfg.shots] == ["day_wide", "day_spheres", "dusk_wide"]
    day = cfg.shot("day_wide")
    assert Rule("luma.mean", 0.38, 0.50) in day.targets
    assert any(r.metric == "clip.high" for r in day.targets)          # from [defaults.targets]
    assert cfg.shot("dusk_wide").reference.endswith(os.path.join("refs", "dusk_reference.png"))


def test_config_errors_name_the_key(tmp_path):
    with pytest.raises(ConfigError, match="unknown metric 'luma.avg'"):
        config_from_dict({"project": {"scene": "res://a.tscn"},
                          "shot": [{"name": "x", "targets": {"luma.avg": [0, 1]}}]}, str(tmp_path / "c.toml"))
    with pytest.raises(ConfigError, match="unknown keys"):
        config_from_dict({"project": {"scene": "res://a.tscn"}, "shot": [{"name": "x", "camra": "C"}]},
                         str(tmp_path / "c.toml"))


def test_overrides_and_shot_hash(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg2 = load_config(cfg.path, {"params": {"time": "dusk"}, "shots": ["a"], "jobs": 5})
    assert [s.name for s in cfg2.shots] == ["a"] and cfg2.capture.jobs == 5
    assert cfg2.shot("a").params == {"time": "dusk"}
    assert cfg.shot_hash(cfg.shot("a")) != cfg2.shot_hash(cfg2.shot("a"))


def test_rules_and_hints():
    checks = check_rules({"luma.mean": 0.30, "clip.high": 0.0}, [Rule("luma.mean", 0.38, 0.50),
                                                                Rule("clip.high", max=0.01), Rule("hdr.max", max=10)],
                         "targets")
    assert [c.ok for c in checks] == [False, True, False]
    assert "raise exposure" in checks[0].hint and "EV" in checks[0].hint
    assert "hdr = true" in checks[2].message
    assert check_rules({"delta.luma.mean": -0.1}, [Rule("delta.luma.mean", abs_max=0.05)], "reference")[0].ok is False


def test_evaluate_baseline_cycle(tmp_path):
    cfg = make_cfg(tmp_path)
    # first run: no baselines yet -> pass with "missing"
    rid, d, caps = fake_run(cfg, {"a": scene(), "b": scene(seed=1)})
    res = evaluate(cfg, d, caps, rid)
    write_reports(res, cfg)
    assert res.exit_code == EXIT_PASS
    assert all(s.baseline["status"] == "missing" for s in res.shots)
    out = json.load(open(os.path.join(d, "result.json")))
    assert out["schema"] == "look-check/result/1" and out["ok"] is True
    assert any("baseline update" in x for x in out["next_steps"])
    # approve
    for s in res.shots:
        bl.update(cfg.baseline_dir, res.profile, s.name, s.capture["png"], META, s.metrics, s.config_hash, "first",
                  str(tmp_path), rid)
    assert os.path.exists(os.path.join(cfg.baseline_dir, "windows-forward_plus", "a.png"))
    hist = open(os.path.join(cfg.baseline_dir, "history.jsonl")).read().splitlines()
    assert len(hist) == 2 and json.loads(hist[0])["note"] == "first"
    # same images -> pass; a shifted 'a' and a failed 'b' capture -> fail + error
    rid, d, caps = fake_run(cfg, {"a": scene(), "b": scene(seed=1)})
    res = evaluate(cfg, d, caps, rid)
    assert res.exit_code == EXIT_PASS and res.shots[0].baseline["values"]["ssim"] == pytest.approx(1.0)
    rid, d, caps = fake_run(cfg, {"a": scene(shift=3), "b": None})
    res = evaluate(cfg, d, caps, rid)
    paths = write_reports(res, cfg)
    assert [s.status for s in res.shots] == ["fail", "error"]
    assert res.exit_code == EXIT_ERROR
    assert res.shots[0].failed[0].section == "baseline"
    assert os.path.exists(os.path.join(d, "diff", "a.png"))
    html = open(paths["html"], encoding="utf-8").read()
    assert "FAIL" in html and "diff/a.png" in html
    assert "| a | **FAIL** |" in open(paths["summary"], encoding="utf-8").read()


def test_targets_fail_without_baseline(tmp_path):
    cfg = make_cfg(tmp_path)
    rid, d, caps = fake_run(cfg, {"a": scene(bright=0.5), "b": scene()})
    res = evaluate(cfg, d, caps, rid)
    assert res.exit_code == EXIT_FAIL
    assert res.shots[0].failed[0].metric == "luma.mean"


def test_missing_reference_only_warns(tmp_path):
    cfg = make_cfg(tmp_path, extra='[shot.reference]\nimage = "refs/none.png"\n"hist.emd" = { max = 0.1 }')
    rid, d, caps = fake_run(cfg, {"a": scene(), "b": scene()})
    res = evaluate(cfg, d, caps, rid)
    assert res.ok and "reference image not found" in res.shots[1].warnings[0]


def test_reference_compare(tmp_path):
    os.makedirs(tmp_path / "refs")
    Image.fromarray(scene(seed=9)[::2, ::3]).save(tmp_path / "refs" / "r.png")   # other content, other size
    cfg = make_cfg(tmp_path, extra='[shot.reference]\nimage = "refs/r.png"\n"delta.luma.mean" = { abs_max = 0.001 }')
    rid, d, caps = fake_run(cfg, {"a": scene(), "b": scene(bright=0.1)})
    res = evaluate(cfg, d, caps, rid)
    b = res.shots[1]
    assert b.reference["status"] == "compared" and "ssim" not in b.reference["values"]
    assert b.status == "fail" and b.failed[0].section == "reference"


def test_cli_baseline_update_and_log_with_git(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    g = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    cfg = make_cfg(tmp_path)
    rid, d, caps = fake_run(cfg, {"a": scene(), "b": scene(seed=1)})
    res = evaluate(cfg, d, caps, rid)
    write_reports(res, cfg)
    with open(os.path.join(cfg.out_dir, "latest.txt"), "w") as f:
        f.write(rid)
    assert main(["baseline", "update", "-c", cfg.path]) == 3          # names required
    assert main(["baseline", "update", "-c", cfg.path, "--all", "--note", "first look"]) == 0
    subprocess.run(g + ["add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(g + ["commit", "-q", "-m", "look: first"], cwd=tmp_path, check=True)
    # a brighter 'a', approved in a second commit
    rid, d, caps = fake_run(cfg, {"a": scene(bright=0.03), "b": scene(seed=1)})
    res = evaluate(cfg, d, caps, rid)
    write_reports(res, cfg)
    assert main(["baseline", "update", "-c", cfg.path, "--run", d, "--shot", "a", "--note", "brighter"]) == 0
    subprocess.run(g + ["commit", "-q", "-am", "look: brighter a"], cwd=tmp_path, check=True)
    entries = bl.log(cfg.baseline_dir, "windows-forward_plus", "a")
    assert [e["subject"] for e in entries] == ["look: brighter a", "look: first"]
    assert entries[0]["note"] == "brighter" and entries[0]["ssim_vs_previous"] < 1.0
    assert entries[0]["metrics"]["luma.mean"] > entries[1]["metrics"]["luma.mean"]


def test_cli_refuses_to_approve_a_target_failure(tmp_path):
    cfg = make_cfg(tmp_path)
    rid, d, caps = fake_run(cfg, {"a": scene(bright=0.5), "b": scene()})
    write_reports(evaluate(cfg, d, caps, rid), cfg)
    assert main(["baseline", "update", "-c", cfg.path, "--run", d, "--shot", "a"]) == EXIT_FAIL
    assert main(["baseline", "update", "-c", cfg.path, "--run", d, "--shot", "a", "--force"]) == EXIT_PASS


def test_cli_run_from_existing_run_folder(tmp_path, capsys):
    cfg = make_cfg(tmp_path)
    rid, d, caps = fake_run(cfg, {"a": scene(), "b": scene()})
    assert [c.status for c in load_captures(d, cfg)] == ["ok", "ok"]
    assert main(["run", "-c", cfg.path, "--from-run", d, "--json"]) == EXIT_PASS
    out = json.loads(capsys.readouterr().out)
    assert out["counts"] == {"pass": 2, "fail": 0, "error": 0}


def test_cli_measure_rules_exit_code(tmp_path, capsys):
    p = tmp_path / "g.png"
    Image.fromarray(np.full((20, 20, 3), 128, np.uint8)).save(p)
    assert main(["measure", str(p), "--rule", "luma.mean=0.4:0.6", "--json"]) == EXIT_PASS
    assert json.loads(capsys.readouterr().out)["metrics"]["luma.mean"] == pytest.approx(128 / 255)
    assert main(["measure", str(p), "--rule", "luma.mean=0.6:"]) == EXIT_FAIL
    assert main(["run", "-c", str(tmp_path / "missing.toml")]) == 3


def test_window_override_keeps_the_users_file(tmp_path):
    user = "[display]\nwindow/size/viewport_width=800\n"
    (tmp_path / "override.cfg").write_text(user)
    with WindowOverride(str(tmp_path)):
        text = (tmp_path / "override.cfg").read_text()
        assert text.startswith(user) and MARK in text and "window/size/mode=1" in text
        assert (tmp_path / ".look-check.lock").exists()
    assert (tmp_path / "override.cfg").read_text() == user
    assert not (tmp_path / ".look-check.lock").exists()


def test_window_override_recovers_a_stale_lock(tmp_path):
    (tmp_path / ".look-check.lock").write_text("999999999")
    (tmp_path / "override.cfg").write_text(MARK + "\n[display]\n")
    with WindowOverride(str(tmp_path), wait=1):
        pass
    assert not (tmp_path / "override.cfg").exists()
