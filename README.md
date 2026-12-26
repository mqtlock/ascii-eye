<div align="center">

# ASCII Eye

**A live wallpaper that watches you back.**<br>
One realistic eye, drawn entirely in text characters, following your cursor.

[![Windows check](https://github.com/mqtlock/ascii-eye/actions/workflows/windows.yml/badge.svg)](https://github.com/mqtlock/ascii-eye/actions/workflows/windows.yml)
[![Latest release](https://img.shields.io/github/v/release/mqtlock/ascii-eye?color=black)](https://github.com/mqtlock/ascii-eye/releases/latest)
![macOS and Windows](https://img.shields.io/badge/macOS%20%7C%20Windows-black)

<img src="demo.gif" width="900" alt="The eye looking around, blinking, and its pupil widening">

**[Download for Windows](https://github.com/mqtlock/ascii-eye/releases/latest/download/install-windows.bat)** · **[Install on macOS](#macos)**

</div>

## What it does

- **Follows your cursor** anywhere on screen, over any app.
- **Feels alive.** It blinks, glances around when you stop moving, and its pupil widens as you get close.
- **Stays out of the way.** It sits behind your desktop icons, never takes a click, and stops drawing when covered.
- **Sleeps when you lock (macOS).** The lock screen shows the same eye, closed.
- **Uses only text.** Every mark is a printable character in one of eight shades of grey.

![The eye on a Mac desktop, behind the widgets and icons](screenshot.png)

## Install

### Windows

For Windows 10 and 11.

1. Download **[install-windows.bat](https://github.com/mqtlock/ascii-eye/releases/latest/download/install-windows.bat)**.
2. Double-click it. If Windows shows a blue warning, choose **More info**, then **Run anyway**.

It needs no admin rights and no Python; it brings its own private copy. Start it again later from the Start menu, and run
the file again to update.

### macOS

Needs Python 3.12 or newer (`brew install python`).

```sh
git clone https://github.com/mqtlock/ascii-eye.git
cd ascii-eye
./run.sh
```

The first start sets everything up. After that the eye appears in about 3 seconds.

## Use

The eye icon in the menu bar (macOS) or near the clock (Windows) has **Pause**, **Start at Login** and **Quit**. Start at
Login is off until you turn it on. On macOS, `./run.sh stop` also stops it.

To change the look or the behaviour, edit `settings.py` and start the eye again:

| Setting | What it changes |
|---|---|
| `EYE_WIDTH` | Size of the eye, as a share of the screen width |
| `CELL_W`, `CELL_H` | Character size. Smaller means more detail and more CPU |
| `FOLLOW_SPEED` | How quickly it catches your cursor |
| `BLINK_EVERY` | Shortest and longest gap between blinks, in seconds |
| `IDLE_AFTER` | Seconds without mouse movement before it looks around |

On Windows the file is in `%LOCALAPPDATA%\AsciiEye`. Updating resets it.

## How it works

The eyeball is a true 3D sphere, worked out again for every character each time it moves, so the iris narrows as it looks
sideways. The program measures how much ink each character really has and uses that to choose one for each shade.
Eyelashes are drawn as curved hairs, then matched to the characters with the closest shape.

On a 14-inch M5 MacBook Pro it uses about 9% of one CPU core while the cursor sweeps the screen, 2% when idle, and none
when covered.

| File | Job |
|---|---|
| `eye.py` | Draws the eye. Run it to save stills to `stills/` |
| `motion.py` | Decides where to look and when to blink |
| `wallpaper.py`, `wallpaper_windows.py` | Put it behind the desktop icons on each system |
| `check.py` | Quick self-check |

## Uninstall

Turn off Start at Login and choose Quit first.

- **Windows:** delete the folder `%LOCALAPPDATA%\AsciiEye` and the "ASCII Eye" Start menu shortcut.
- **macOS:** choose another wallpaper in System Settings, since the closed eye is set as yours. Then delete the project
  folder, `~/Library/Application Support/local.ascii-eye`, `~/Library/Caches/local.ascii-eye.pid` and
  `~/Library/Logs/ascii-eye.log`.

<details>
<summary><b>It doesn't start at login on macOS</b></summary>

If you moved the folder, turn Start at Login off and on again. If the folder is on your Desktop or in Documents, macOS may
be blocking access to it: move it somewhere like `~/ascii-eye`.

</details>
