"""Run after install-windows.bat, on a real desktop: is the eye there, under the icons, following the mouse?"""
import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import ImageGrab

APP = Path(os.environ["LOCALAPPDATA"], "AsciiEye")
sys.path.insert(0, str(APP))
import wallpaper_windows as W  # noqa: E402

shots = Path("shots")
shots.mkdir(exist_ok=True)


def powershell(command):
    return subprocess.check_output(["powershell", "-NoProfile", "-Command", command], text=True).strip()


def cpu():
    return float(powershell("(Get-Process pythonw | Measure-Object CPU -Sum).Sum").replace(",", "."))


def shot(name):
    im = ImageGrab.grab()
    im.save(shots / f"{name}.png")
    return np.asarray(im.convert("RGB")).astype(int)


def children(parent):
    found, h = [], None
    while h := W.FindWindowEx(parent, h, None, None):
        name = ctypes.create_unicode_buffer(64)
        W.GetClassName(h, name, 64)
        found.append(name.value)
    return found                                                # top to bottom


W.SetDpiAwareness(W.HANDLE(-4))
powershell("(New-Object -ComObject Shell.Application).MinimizeAll()")
# GitHub kills what the installer started when its step ends, so open it again from the Start menu
os.startfile(Path(os.environ["APPDATA"], "Microsoft/Windows/Start Menu/Programs/ASCII Eye.lnk"))
for _ in range(40):
    time.sleep(1)
    parent, below = W.desktop_layer()
    if "AsciiEye" in children(parent):
        break
order = children(parent)
print("monitors", W.monitors(), "| layers, top first:", order)
assert "AsciiEye" in order, (APP / "ascii-eye.log").read_text()
if below:
    assert order.index("SHELLDLL_DefView") < order.index("AsciiEye")
eye = W.FindWindowEx(parent, None, "AsciiEye", None)
r = W.RECT()
W.GetWindowRect(eye, W.byref(r))
print("visible", W.IsWindowVisible(eye), "parent visible", W.IsWindowVisible(parent), "at", (r.left, r.top, r.right, r.bottom),
      "covered by", W.covering_rects())
dialog = W.FindWindow(None, "System Properties")                # GitHub's machines show one over the desktop
if dialog:
    W.user32.PostMessageW(W.HWND(dialog), 0x10, 0, 0)
time.sleep(3)

_, _, w, h, _ = W.monitors()[0]
looks = {}
for name, x, y in (("left", 5, h // 2), ("right", w - 5, h // 2), ("near", w // 2, h // 2)):
    ctypes.windll.user32.SetCursorPos(x, y)
    time.sleep(1.5)
    looks[name] = shot(name)[h // 4:3 * h // 4, w // 4:3 * w // 4]
lit = looks["near"].max(2) > 40
grey = np.ptp(looks["near"], axis=2) < 12
moved = (np.abs(looks["left"] - looks["right"]).max(2) > 40).mean()
print(f"lit {lit.mean():.2f}, grey {grey.mean():.2f}, changed between left and right {moved:.2f}")
assert lit.mean() > .05 and grey.mean() > .9 and moved > .05

frames, covers = [], []
a, t = cpu(), time.time()
while time.time() - t < 8:
    s = time.time() - t
    ctypes.windll.user32.SetCursorPos(int(w * (.5 + .4 * np.sin(s * 2))), int(h * (.5 + .4 * np.cos(s * 2.6))))
    time.sleep(1 / 60)
    if s > len(frames) + 1:
        frames.append(np.asarray(ImageGrab.grab((w // 4, h // 4, 3 * w // 4, 3 * h // 4)).convert("L")).astype(int))
        covers.append(W.covering_rects())
steps = [(np.abs(x - y) > 40).mean() for x, y in zip(frames, frames[1:])]
print("changed from second to second:", [f"{x:.2f}" for x in steps], "windows:", covers[-1])
assert min(steps) > .02
print(f"moving: {(cpu() - a) / (time.time() - t) * 100:.1f}% of one core")
time.sleep(6)
a, t = cpu(), time.time()
time.sleep(10)
print(f"idle: {(cpu() - a) / (time.time() - t) * 100:.1f}% of one core")

W.toggle_login()
print("login item:", W.login_command())
assert "wallpaper_windows.py" in W.login_command()
W.toggle_login()
assert W.login_command() is None

W.user32.PostMessageW(W.HWND(W.FindWindow("AsciiEye", None)), 0x10, 0, 0)      # WM_CLOSE, same path as Quit
time.sleep(3)
shot("after_quit")
assert "AsciiEye" not in children(W.desktop_layer()[0])
assert powershell("@(Get-Process | Where-Object Name -eq pythonw).Count") == "0"
print("ok")
