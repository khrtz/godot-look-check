"""Check that a capture shows nothing on the desktop and never takes focus (Windows).

    python scripts/verify_offscreen.py [-c demo/look_check.toml] [look-check run args ...]

Runs `look-check capture` and, every 20 ms while it runs, records the foreground window and the
position, size and state of every visible top-level window that belongs to a Godot process.
Prints a JSON summary and exits 1 if a Godot window was ever in the foreground or shown on screen
(neither minimized nor entirely off every monitor).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import subprocess
import sys
import threading
import time

if sys.platform != "win32":
    sys.exit("this check is for Windows (on Linux, captures run under xvfb)")

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def exe_of(pid: int) -> str:
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = wt.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(h)


def godot_windows() -> list:
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if "godot" in exe_of(pid.value).lower():
            r = wt.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            found.append({"hwnd": int(hwnd), "rect": [r.left, r.top, r.right, r.bottom],
                          "minimized": bool(user32.IsIconic(hwnd))})
        return True

    user32.EnumWindows(cb, 0)
    return found


def on_a_monitor(rect: list) -> bool:
    MONITOR_DEFAULTTONULL = 0
    r = wt.RECT(*rect)
    return bool(user32.MonitorFromRect(ctypes.byref(r), MONITOR_DEFAULTTONULL))


def main() -> int:
    args = sys.argv[1:] or ["-c", "demo/look_check.toml"]
    fg_before = int(user32.GetForegroundWindow() or 0)
    samples = 0
    fg_seen = set()
    godot_fg = False
    shown = []
    seen_windows = {}
    done = threading.Event()

    def poll() -> None:
        nonlocal samples, godot_fg
        while not done.is_set():
            fg = int(user32.GetForegroundWindow() or 0)
            fg_seen.add(fg)
            for w in godot_windows():
                seen_windows[w["hwnd"]] = w
                if w["hwnd"] == fg:
                    godot_fg = True
                if not w["minimized"] and on_a_monitor(w["rect"]):
                    shown.append(w)
            samples += 1
            time.sleep(0.02)

    t = threading.Thread(target=poll, daemon=True)
    t.start()
    t0 = time.time()
    r = subprocess.run(["look-check", "capture", *args, "--json", "-q"], capture_output=True, text=True)
    done.set()
    t.join()
    caps = json.loads(r.stdout)["shots"] if r.stdout.strip().startswith("{") else []
    out = {
        "look_check_exit": r.returncode,
        "seconds": round(time.time() - t0, 1),
        "samples": samples,
        "shots_ok": sum(1 for c in caps if c["status"] == "ok"),
        "foreground_changed": fg_seen != {fg_before},
        "godot_window_in_foreground": godot_fg,
        "godot_windows_seen": len(seen_windows),
        "godot_window_on_screen": len(shown) > 0,
        "godot_window_states": sorted({("minimized" if w["minimized"] else "normal") + " " + str(w["rect"])
                                       for w in seen_windows.values()}),
    }
    print(json.dumps(out, indent=2))
    return 1 if (godot_fg or shown or r.returncode not in (0,)) else 0


if __name__ == "__main__":
    sys.exit(main())
