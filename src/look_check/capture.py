"""Running Godot to capture the shots of a config.

Each shot runs in its own Godot process (``res://addons/look_check/runner.tscn``), ``jobs`` at a
time. A shot that crashes or times out is reported as an error and the others go on.

The window: for the duration of the capture a temporary ``override.cfg`` next to ``project.godot``
starts Godot minimized and unfocusable (``display/window/size/mode=1``, ``no_focus``), and the
runner draws the frames itself. Nothing appears on the desktop and focus is never taken; on
Windows a taskbar button shows while it runs. An existing ``override.cfg`` is kept: it is moved
aside, extended, and restored afterwards. A lock file stops two look-check runs from editing it at
the same time, and a run that finds a stale one (its process is gone) restores it first.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional

from .config import Config, Shot

RUNNER = "res://addons/look_check/runner.tscn"
MARK = "; look-check: temporary override, removed after the capture"
WINDOW_OVERRIDE = """
[display]

window/size/mode=1
window/size/no_focus=true
window/size/always_on_top=false
window/size/window_width_override=64
window/size/window_height_override=64
window/energy_saving/keep_screen_on=false

[application]

run/low_processor_mode=false
"""


class CaptureError(RuntimeError):
    pass


@dataclass
class ShotCapture:
    name: str
    status: str                      # "ok" | "error" | "timeout"
    png: Optional[str] = None
    hdr: Optional[str] = None
    exr: Optional[str] = None
    meta: Dict = field(default_factory=dict)
    seconds: float = 0.0
    error: str = ""
    log_tail: List[str] = field(default_factory=list)
    attempts: int = 1

    def to_dict(self) -> dict:
        return asdict(self)


def find_godot(given: str = "") -> str:
    """``given`` > $GODOT > godot / godot4 on PATH."""
    for c in (given, os.environ.get("GODOT", "")):
        if c:
            if os.path.isfile(c) or shutil.which(c):
                return shutil.which(c) or c
            raise CaptureError(f"Godot not found at {c}")
    for name in ("godot", "godot4", "Godot"):
        w = shutil.which(name)
        if w:
            return w
    raise CaptureError("Godot not found: pass --godot, set GODOT, or put godot on PATH")


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True)
        return str(pid) in out.stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


class WindowOverride:
    """Context manager for the temporary override.cfg (see the module docstring)."""

    def __init__(self, project: str, wait: float = 600.0) -> None:
        self.project = project
        self.cfg = os.path.join(project, "override.cfg")
        self.backup = self.cfg + ".look-check-backup"
        self.lock = os.path.join(project, ".look-check.lock")
        self.wait = wait

    def _recover_stale(self) -> None:
        if os.path.exists(self.backup):
            os.replace(self.backup, self.cfg)
        elif os.path.exists(self.cfg):
            with open(self.cfg, encoding="utf-8", errors="replace") as f:
                ours = MARK in f.read()
            if ours:
                os.remove(self.cfg)
        os.remove(self.lock)

    def __enter__(self) -> "WindowOverride":
        t0 = time.time()
        while True:
            try:
                fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                break
            except FileExistsError:
                try:
                    with open(self.lock) as f:
                        pid = int(f.read().strip() or 0)
                except (OSError, ValueError):
                    pid = 0
                if not _pid_alive(pid):
                    self._recover_stale()
                    continue
                if time.time() - t0 > self.wait:
                    raise CaptureError(f"another look-check run holds {self.lock}")
                time.sleep(1.0)
        user = ""
        if os.path.exists(self.cfg):
            with open(self.cfg, encoding="utf-8") as f:
                user = f.read()
            os.replace(self.cfg, self.backup)
        with open(self.cfg, "w", encoding="utf-8", newline="\n") as f:
            f.write(user + ("\n" if user and not user.endswith("\n") else "") + MARK + "\n" + WINDOW_OVERRIDE)
        return self

    def __exit__(self, *exc: object) -> None:
        try:
            if os.path.exists(self.backup):
                os.replace(self.backup, self.cfg)
            elif os.path.exists(self.cfg):
                os.remove(self.cfg)
        finally:
            if os.path.exists(self.lock):
                os.remove(self.lock)


def _kill_tree(p: subprocess.Popen) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    else:
        try:
            os.killpg(os.getpgid(p.pid), signal.SIGKILL)
        except OSError:
            p.kill()


def godot_args(cfg: Config, godot: str) -> List[str]:
    c = cfg.capture
    a = [godot, "--path", cfg.project, "--fixed-fps", str(c.fps), "--disable-vsync", "--audio-driver", "Dummy"]
    if c.rendering_method:
        a += ["--rendering-method", c.rendering_method]
    if c.rendering_driver:
        a += ["--rendering-driver", c.rendering_driver]
    return a + list(c.extra_args)


def import_assets(cfg: Config, godot: str, log: Callable[[str], None]) -> None:
    """Import the project's assets once (a fresh clone has no .godot/ folder)."""
    mode = cfg.capture.import_assets
    if mode == "never" or (mode == "auto" and os.path.isdir(os.path.join(cfg.project, ".godot"))):
        return
    log("importing project assets (godot --headless --import) ...")
    r = subprocess.run([godot, "--headless", "--path", cfg.project, "--import"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=max(300.0, cfg.capture.timeout))
    if r.returncode != 0:
        raise CaptureError("godot --import failed:\n" + (r.stdout + r.stderr)[-2000:])


def _check_runner(cfg: Config) -> None:
    runner = os.path.join(cfg.project, "addons", "look_check", "runner.tscn")
    if not os.path.isfile(os.path.join(cfg.project, "project.godot")):
        raise CaptureError(f"no project.godot in {cfg.project} ([project] path in {cfg.path})")
    if not os.path.isfile(runner):
        raise CaptureError(f"the add-on is missing: copy addons/look_check/ into {cfg.project}/addons/")


def capture_shot(cfg: Config, shot: Shot, godot: str, out_dir: str) -> ShotCapture:
    """Capture one shot (the window override must already be in place)."""
    job = cfg.job(shot, out_dir)
    job_path = os.path.join(out_dir, f"{shot.name}.job.json")
    with open(job_path, "w", encoding="utf-8") as f:
        json.dump(job, f, indent=2)
    log_path = os.path.join(out_dir, f"{shot.name}.log")
    meta_path = os.path.join(out_dir, f"{shot.name}.meta.json")
    for p in (meta_path, os.path.join(out_dir, shot.name + ".png")):
        if os.path.exists(p):
            os.remove(p)
    args = godot_args(cfg, godot) + ["--log-file", log_path, RUNNER, "--", f"--look-check-job={job_path}"]
    t0 = time.time()
    kw: Dict = {"start_new_session": True} if sys.platform != "win32" else {}
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", **kw)
    status, err = "ok", ""
    try:
        out, _ = p.communicate(timeout=cfg.capture.timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(p)
        out, _ = p.communicate()
        status, err = "timeout", f"no result after {cfg.capture.timeout:g} s"
    lines = [ln for ln in (out or "").splitlines() if ln.strip()]
    if status == "timeout":
        prog = [ln for ln in lines if ln.startswith("LOOK_CHECK_FRAME") or ln.startswith("LOOK_CHECK_READY")]
        err += (f" (last progress: {prog[-1][len('LOOK_CHECK_'):]})" if prog else
                " (no frame stepped: stuck loading the scene or compiling shaders)")
    meta: Dict = {}
    if os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
    png = os.path.join(out_dir, shot.name + ".png")
    if status == "ok":
        if meta.get("errors"):
            status, err = "error", "; ".join(meta["errors"])
        elif p.returncode != 0 or not os.path.exists(png):
            status = "error"
            errs = [ln for ln in lines if "ERROR" in ln or "SCRIPT ERROR" in ln]
            err = (errs[0] if errs else f"godot exited with {p.returncode} and wrote no image")
    hdr = os.path.join(out_dir, shot.name + ".hdr.npy")
    exr = os.path.join(out_dir, shot.name + ".exr")
    return ShotCapture(name=shot.name, status=status, png=png if os.path.exists(png) else None,
                       hdr=hdr if os.path.exists(hdr) else None, exr=exr if os.path.exists(exr) else None,
                       meta=meta, seconds=round(time.time() - t0, 2), error=err, log_tail=lines[-15:])


def capture(cfg: Config, out_dir: str, godot: str = "", log: Callable[[str], None] = lambda s: None,
            jobs: Optional[int] = None) -> List[ShotCapture]:
    """Capture every shot of ``cfg`` into ``out_dir``. Returns one ShotCapture per shot, in config order."""
    _check_runner(cfg)
    exe = find_godot(godot or cfg.capture.godot)
    os.makedirs(out_dir, exist_ok=True)
    import_assets(cfg, exe, log)
    n = max(1, jobs or cfg.capture.jobs)

    def one(s: Shot) -> ShotCapture:
        r = capture_shot(cfg, s, exe, out_dir)
        for attempt in range(cfg.capture.retries):
            if r.status == "ok":
                break
            log(f"  {s.name}: {r.status} ({r.error}); retry {attempt + 1}")
            r = capture_shot(cfg, s, exe, out_dir)
            r.attempts = attempt + 2
        log(f"  {s.name}: {r.status} in {r.seconds:.1f} s" + (f" ({r.error})" if r.error else ""))
        return r

    log(f"capturing {len(cfg.shots)} shot(s), {n} at a time, {cfg.capture.width}x{cfg.capture.height}, "
        f"{cfg.capture.frames} frames at {cfg.capture.fps} fps")
    if cfg.capture.window == "minimized":
        with WindowOverride(cfg.project):
            with ThreadPoolExecutor(max_workers=n) as ex:
                return list(ex.map(one, cfg.shots))
    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(one, cfg.shots))
