# ASCII Eye

A live wallpaper for macOS and Windows: one realistic eye, drawn entirely in text characters, that follows your cursor.
It blinks, glances around when you stop moving, and its pupil widens as the cursor gets close.

![The eye on a Mac desktop](screenshot.png)

## Windows 10 and 11

1. Download [install-windows.bat](https://github.com/mqtlock/ascii-eye/releases/latest/download/install-windows.bat).
2. Double-click it. If Windows shows a blue warning, choose **More info > Run anyway**.

That's all. It needs no admin rights and no Python; it brings its own private copy. The eye's icon near the clock has
Pause, Start at Login and Quit. Start it again from the Start menu, and run the file again to update.

**Uninstall:** turn off Start at Login, choose Quit, then delete the folder `%LOCALAPPDATA%\AsciiEye` and the
"ASCII Eye" Start menu shortcut.

## macOS

Needs Python 3.12 or newer (`brew install python`).

```sh
git clone https://github.com/mqtlock/ascii-eye.git
cd ascii-eye
./run.sh
```

The first start sets everything up, then the eye appears after about 3 seconds. The eye icon in the menu bar has Pause,
Start at Login (off by default) and Quit. `./run.sh stop` also stops it.

If you move the folder, turn Start at Login off and on again. If it doesn't start at login, macOS may be blocking access
to the Desktop or Documents folder: move it somewhere like `~/ascii-eye`.

**Uninstall:** turn off Start at Login, choose Quit, then delete the folder, `~/Library/Caches/local.ascii-eye.pid` and
`~/Library/Logs/ascii-eye.log`.

## Settings

Eye size, character size, blink rate and follow speed are at the top of `settings.py`. Restart the eye afterwards.
On Windows it's in `%LOCALAPPDATA%\AsciiEye`; updating resets it.

## How it works

- `eye.py` is the renderer. It measures how much ink each character really has and maps brightness to that. The eyeball
  is a true sphere, so the iris narrows as it looks sideways. `python eye.py` writes stills to `stills/`.
- `motion.py` decides where to look and when to blink.
- `wallpaper.py` (macOS) and `wallpaper_windows.py` put it behind the desktop icons.
- `check.py` is a quick self-check.
