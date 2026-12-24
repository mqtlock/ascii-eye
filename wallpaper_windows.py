"""Puts the eye on the Windows desktop: one window per monitor, under the icons, plus a tray icon."""
import ctypes
import sys
import time
import winreg
from ctypes import POINTER, WINFUNCTYPE, Structure, byref, c_int, c_size_t, c_ssize_t, c_void_p, sizeof
from ctypes.wintypes import (BOOL, BYTE, DWORD, HANDLE, HDC, HWND, INT, LPARAM, LPCWSTR, LPVOID, MSG, POINT, RECT, UINT,
                             WCHAR, WORD, WPARAM)
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from eye import Eye
from motion import Gaze, Mood
from settings import FPS

NAME = "ASCII Eye"
HERE = Path(__file__).resolve().parent
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
IDLE_FPS = 15                       # cursor checks per second while nothing moves
SHARPEST = 1.6                      # characters never get smaller than 8x14 pixels, or they turn to mush
PAUSE, LOGIN, QUIT = 1, 2, 3
TICK, REBUILD = 1, 2                # timers
WM_DESTROY, WM_PAINT, WM_ERASEBKGND, WM_DISPLAYCHANGE = 0x02, 0x0F, 0x14, 0x7E
WM_TIMER, WM_POWERBROADCAST, WM_SESSION, WM_TRAY = 0x113, 0x218, 0x2B1, 0x8001
WNDPROC = WINFUNCTYPE(c_ssize_t, HWND, UINT, WPARAM, LPARAM)
ENUMPROC = WINFUNCTYPE(BOOL, HWND, LPARAM)
MONITORPROC = WINFUNCTYPE(BOOL, HANDLE, HDC, POINTER(RECT), LPARAM)


class GUID(Structure):
    _fields_ = [("a", DWORD), ("b", WORD), ("c", WORD), ("d", BYTE * 8)]


class WNDCLASS(Structure):
    _fields_ = [("style", UINT), ("proc", WNDPROC), ("clsExtra", INT), ("wndExtra", INT), ("instance", HANDLE),
                ("icon", HANDLE), ("cursor", HANDLE), ("brush", HANDLE), ("menu", LPCWSTR), ("name", LPCWSTR)]


class NOTIFYICONDATA(Structure):
    _fields_ = [("size", DWORD), ("hwnd", HWND), ("id", UINT), ("flags", UINT), ("message", UINT), ("icon", HANDLE),
                ("tip", WCHAR * 128), ("state", DWORD), ("stateMask", DWORD), ("info", WCHAR * 256),
                ("version", UINT), ("title", WCHAR * 64), ("infoFlags", DWORD), ("guid", GUID), ("balloon", HANDLE)]


class BITMAPINFO(Structure):
    _fields_ = [("size", DWORD), ("width", c_int), ("height", c_int), ("planes", WORD), ("bits", WORD),
                ("compression", DWORD), ("imageSize", DWORD), ("xppm", c_int), ("yppm", c_int), ("used", DWORD),
                ("important", DWORD), ("palette", DWORD * 256)]


class PAINTSTRUCT(Structure):
    _fields_ = [("dc", HDC), ("erase", BOOL), ("rect", RECT), ("restore", BOOL), ("inc", BOOL), ("reserved", BYTE * 32)]


user32, gdi32, shell32, kernel32, shcore, dwmapi, wtsapi32 = (
    ctypes.WinDLL(n, use_last_error=True)
    for n in ("user32", "gdi32", "shell32", "kernel32", "shcore", "dwmapi", "wtsapi32"))


def declare(dll, name, result, *args):
    f = getattr(dll, name)
    f.restype, f.argtypes = result, args
    return f


# handles are 64-bit, so every call that takes or returns one is declared
CreateWindowEx = declare(user32, "CreateWindowExW", HWND, DWORD, LPCWSTR, LPCWSTR, DWORD, c_int, c_int, c_int, c_int,
                         HWND, HANDLE, HANDLE, LPVOID)
DefWindowProc = declare(user32, "DefWindowProcW", c_ssize_t, HWND, UINT, WPARAM, LPARAM)
RegisterClass = declare(user32, "RegisterClassW", WORD, POINTER(WNDCLASS))
FindWindow = declare(user32, "FindWindowW", HWND, LPCWSTR, LPCWSTR)
FindWindowEx = declare(user32, "FindWindowExW", HWND, HWND, HWND, LPCWSTR, LPCWSTR)
SendMessageTimeout = declare(user32, "SendMessageTimeoutW", c_ssize_t, HWND, UINT, WPARAM, LPARAM, UINT, UINT,
                             POINTER(c_size_t))
SetParent = declare(user32, "SetParent", HWND, HWND, HWND)
SetWindowPos = declare(user32, "SetWindowPos", BOOL, HWND, HWND, c_int, c_int, c_int, c_int, UINT)
SetLayered = declare(user32, "SetLayeredWindowAttributes", BOOL, HWND, DWORD, BYTE, DWORD)
MapWindowPoints = declare(user32, "MapWindowPoints", c_int, HWND, HWND, c_void_p, UINT)
DestroyWindow = declare(user32, "DestroyWindow", BOOL, HWND)
IsZoomed = declare(user32, "IsZoomed", BOOL, HWND)
IsWindowVisible = declare(user32, "IsWindowVisible", BOOL, HWND)
GetWindowRect = declare(user32, "GetWindowRect", BOOL, HWND, POINTER(RECT))
GetClassName = declare(user32, "GetClassNameW", c_int, HWND, ctypes.c_wchar_p, c_int)
GetForegroundWindow = declare(user32, "GetForegroundWindow", HWND)
SetForegroundWindow = declare(user32, "SetForegroundWindow", BOOL, HWND)
EnumWindows = declare(user32, "EnumWindows", BOOL, ENUMPROC, LPARAM)
EnumDisplayMonitors = declare(user32, "EnumDisplayMonitors", BOOL, HDC, c_void_p, MONITORPROC, LPARAM)
InvalidateRect = declare(user32, "InvalidateRect", BOOL, HWND, c_void_p, BOOL)
GetDC = declare(user32, "GetDC", HDC, HWND)
ReleaseDC = declare(user32, "ReleaseDC", c_int, HWND, HDC)
BeginPaint = declare(user32, "BeginPaint", HDC, HWND, POINTER(PAINTSTRUCT))
EndPaint = declare(user32, "EndPaint", BOOL, HWND, POINTER(PAINTSTRUCT))
SetTimer = declare(user32, "SetTimer", c_size_t, HWND, c_size_t, UINT, c_void_p)
KillTimer = declare(user32, "KillTimer", BOOL, HWND, c_size_t)
LoadImage = declare(user32, "LoadImageW", HANDLE, HANDLE, LPCWSTR, UINT, c_int, c_int, UINT)
CreatePopupMenu = declare(user32, "CreatePopupMenu", HANDLE)
AppendMenu = declare(user32, "AppendMenuW", BOOL, HANDLE, UINT, c_size_t, LPCWSTR)
TrackPopupMenu = declare(user32, "TrackPopupMenu", c_int, HANDLE, UINT, c_int, c_int, c_int, HWND, c_void_p)
DestroyMenu = declare(user32, "DestroyMenu", BOOL, HANDLE)
RegisterPower = declare(user32, "RegisterPowerSettingNotification", HANDLE, HANDLE, POINTER(GUID), DWORD)
GetMessage = declare(user32, "GetMessageW", c_int, POINTER(MSG), HWND, UINT, UINT)
DispatchMessage = declare(user32, "DispatchMessageW", c_ssize_t, POINTER(MSG))
CreateCompatibleDC = declare(gdi32, "CreateCompatibleDC", HDC, HDC)
CreateDIBSection = declare(gdi32, "CreateDIBSection", HANDLE, HDC, POINTER(BITMAPINFO), UINT, POINTER(c_void_p),
                           HANDLE, DWORD)
SelectObject = declare(gdi32, "SelectObject", HANDLE, HDC, HANDLE)
DeleteDC = declare(gdi32, "DeleteDC", BOOL, HDC)
DeleteObject = declare(gdi32, "DeleteObject", BOOL, HANDLE)
BitBlt = declare(gdi32, "BitBlt", BOOL, HDC, c_int, c_int, c_int, c_int, HDC, c_int, c_int, DWORD)
NotifyIcon = declare(shell32, "Shell_NotifyIconW", BOOL, DWORD, POINTER(NOTIFYICONDATA))
CreateMutex = declare(kernel32, "CreateMutexW", HANDLE, c_void_p, BOOL, LPCWSTR)
GetModuleHandle = declare(kernel32, "GetModuleHandleW", HANDLE, LPCWSTR)
GetDpiForMonitor = declare(shcore, "GetDpiForMonitor", c_int, HANDLE, c_int, POINTER(UINT), POINTER(UINT))
GetAttribute = declare(dwmapi, "DwmGetWindowAttribute", c_int, HWND, DWORD, c_void_p, DWORD)
WatchSession = declare(wtsapi32, "WTSRegisterSessionNotification", BOOL, HWND, DWORD)
SetDpiAwareness = declare(user32, "SetProcessDpiAwarenessContext", BOOL, HANDLE)


def monitors():
    """(left, top, width, height, scale) of each display, in real pixels."""
    found = []

    def one(handle, _dc, rect, _):
        dpi = UINT(96)
        GetDpiForMonitor(handle, 0, byref(dpi), byref(UINT()))
        r = rect.contents
        found.append((r.left, r.top, r.right - r.left, r.bottom - r.top, max(dpi.value / 96, SHARPEST)))
        return True
    EnumDisplayMonitors(None, None, MONITORPROC(one), 0)
    return found


def desktop_layer():
    """(parent, sibling): our windows go inside parent, directly below sibling (None = on top)."""
    progman = FindWindow("Progman", None)
    SendMessageTimeout(progman, 0x052C, 0xD, 1, 0, 1000, byref(c_size_t()))   # asks Explorer for a wallpaper layer
    icons = FindWindowEx(progman, None, "SHELLDLL_DefView", None)
    if icons:                                             # Windows 11 24H2 and later: icons live in Progman itself
        return progman, icons
    layer = []

    def one(hwnd, _):
        if FindWindowEx(hwnd, None, "SHELLDLL_DefView", None):
            layer.append(FindWindowEx(None, hwnd, "WorkerW", None))
        return True
    EnumWindows(ENUMPROC(one), 0)
    return (layer[0] if layer and layer[0] else progman), None


def covering_rects():
    """Maximised windows, plus the active one, which may be a full-screen game or video."""
    rects, active = [], GetForegroundWindow()

    def one(hwnd, _):
        if IsWindowVisible(hwnd) and (hwnd == active or IsZoomed(hwnd)):
            name, cloaked, r = ctypes.create_unicode_buffer(64), DWORD(), RECT()
            GetClassName(hwnd, name, 64)
            GetAttribute(hwnd, 14, byref(cloaked), 4)     # on another virtual desktop
            if not cloaked.value and name.value not in ("Progman", "WorkerW"):
                GetWindowRect(hwnd, byref(r))
                rects.append((r.left, r.top, r.right, r.bottom, IsZoomed(hwnd)))
        return True
    EnumWindows(ENUMPROC(one), 0)
    return rects


class EyeWindow:
    def __init__(self, monitor, eye, parent, below):
        self.x, self.y, self.w, self.h, scale = monitor
        self.eye, self.state = eye, None
        self.shown = np.full(len(eye.at), -99, np.float32)
        self.gaze = Gaze((self.x + self.w / 2, -self.y - self.h / 2), (self.w, self.h), eye.unit * scale)
        self.atlas = eye.glyphs.tiles.view(f"V{eye.cw}")[..., 0]
        self.codes = np.zeros(eye.rows * eye.cols, np.uint16)

        info = BITMAPINFO(40, self.w, -self.h, 1, 8, palette=(DWORD * 256)(*(i * 0x010101 for i in range(256))))
        bits = c_void_p()
        self.dc = CreateCompatibleDC(None)
        self.bitmap = CreateDIBSection(self.dc, byref(info), 0, byref(bits), None, 0)
        if not self.bitmap:
            raise ctypes.WinError(ctypes.get_last_error())
        self.old = SelectObject(self.dc, self.bitmap)
        stride = (self.w + 3) & ~3
        raw = np.ctypeslib.as_array(ctypes.cast(bits, POINTER(ctypes.c_uint8)), (stride * self.h,))
        self.top, left = (self.h - eye.rows * eye.ch) // 2, (self.w - eye.cols * eye.cw) // 2
        self.cells = np.ndarray((eye.rows, eye.cols, eye.ch), f"V{eye.cw}", raw, self.top * stride + left,
                                (eye.ch * stride, eye.cw, stride))

        # a layered child still shows on 24H2, where Explorer composes the desktop itself
        self.hwnd = CreateWindowEx(0x08080080, "AsciiEye", NAME, 0x80000000, self.x, self.y, self.w, self.h,
                                   None, None, GetModuleHandle(None), None)
        SetLayered(self.hwnd, 0, 255, 2)
        user32.SetWindowLongW(HWND(self.hwnd), -16, 0x40000000)             # popup -> child
        SetParent(self.hwnd, parent)
        at = POINT(self.x, self.y)
        MapWindowPoints(None, parent, byref(at), 1)
        SetWindowPos(self.hwnd, below, at.x, at.y, self.w, self.h, 0x50)    # show, without activating

    def covered(self, rects):
        x, y, r, b = self.x, self.y, self.x + self.w, self.y + self.h
        for left, top, right, bottom, zoomed in rects:
            if left <= x and top <= y and right >= r and bottom >= b:
                return True
            if zoomed and x <= (left + right) / 2 < r and y <= (top + bottom) / 2 < b:   # all but the taskbar
                return True
        return False

    def paint(self, dc, top=0, bottom=None):
        BitBlt(dc, 0, top, self.w, (self.h if bottom is None else bottom) - top, self.dc, 0, top, 0x00CC0020)

    def tick(self, mood, now, dt):
        state = self.gaze.step(mood, now, dt)
        if state == self.state:
            return False
        self.state = state
        codes = self.eye.cells(**state, shown=self.shown)
        changed = np.flatnonzero(codes != self.codes)
        if len(changed):
            r, c = np.divmod(changed, self.eye.cols)
            gdi32.GdiFlush()
            self.cells[r, c] = self.atlas[codes[changed]]
            self.codes = codes
            dc = GetDC(self.hwnd)
            self.paint(dc, self.top + int(r[0]) * self.eye.ch, self.top + (int(r[-1]) + 1) * self.eye.ch)
            ReleaseDC(self.hwnd, dc)
        return True

    def close(self):
        DestroyWindow(self.hwnd)
        SelectObject(self.dc, self.old)
        DeleteObject(self.bitmap)
        DeleteDC(self.dc)


class App:
    def __init__(self):
        self.windows, self.eyes, self.parent = {}, {}, None
        self.paused = self.asleep = self.locked = False
        self.last = self.busy = time.monotonic()
        self.covered, self.next_look = set(), 0
        self.mood = Mood(self.last)
        self.proc = WNDPROC(self.message)                 # must outlive the windows
        module = GetModuleHandle(None)
        RegisterClass(byref(WNDCLASS(proc=self.proc, instance=module, name="AsciiEye")))
        self.hwnd = CreateWindowEx(0x80, "AsciiEye", NAME, 0x80000000, 0, 0, 0, 0, None, None, module, None)
        self.explorer_restarted = user32.RegisterWindowMessageW("TaskbarCreated")
        WatchSession(self.hwnd, 0)
        display_state = GUID(0x6FE69556, 0x704A, 0x47A0, (BYTE * 8)(0x8F, 0x24, 0xC2, 0x8D, 0x93, 0x6F, 0xDA, 0x47))
        RegisterPower(self.hwnd, byref(display_state), 0)
        self.tray = NOTIFYICONDATA(sizeof(NOTIFYICONDATA), self.hwnd, 1, 7, WM_TRAY, self.icon(), NAME)
        NotifyIcon(0, byref(self.tray))
        self.rebuild()

    @staticmethod
    def icon():
        im = Image.new("RGBA", (64, 64))
        d = ImageDraw.Draw(im)
        d.ellipse((2, 14, 62, 50), fill="white", outline="black", width=3)
        d.ellipse((19, 19, 45, 45), fill="black")
        path = HERE / "tray.ico"
        im.save(path, sizes=[(16, 16), (32, 32), (64, 64)])
        return LoadImage(None, str(path), 1, 0, 0, 0x50)

    def rebuild(self):
        for w in self.windows.values():
            w.close()
        self.parent, below = desktop_layer()
        screens = monitors()
        keys = [(w / s, h / s, s) for _, _, w, h, s in screens]
        self.eyes = {k: self.eyes.get(k) or Eye(*k) for k in set(keys)}
        made = [EyeWindow(m, self.eyes[k], self.parent, below) for m, k in zip(screens, keys)]
        self.windows = {w.hwnd: w for w in made}
        self.wake()

    # -------- running only when someone can see it

    def wake(self):
        if self.paused or self.asleep or self.locked:
            KillTimer(self.hwnd, TICK)
        else:
            self.last = time.monotonic()
            self.pace(FPS)

    def pace(self, fps):
        SetTimer(self.hwnd, TICK, int(1000 / fps) - 3, None)      # Windows rounds up to its 15.6 ms clock

    def tick(self):
        now = time.monotonic()
        dt, self.last = min(now - self.last, .1), now
        if now > self.next_look:
            self.next_look = now + .5
            rects = covering_rects()
            self.covered = {h for h, w in self.windows.items() if w.covered(rects)}
        p = POINT()
        if len(self.covered) < len(self.windows) and user32.GetCursorPos(byref(p)):
            self.mood.update(now, (p.x, -p.y))
            for hwnd, w in self.windows.items():
                if hwnd not in self.covered and w.tick(self.mood, now, dt):
                    self.busy = now
        if len(self.covered) == len(self.windows):
            self.pace(2)
        else:
            self.pace(FPS if now - self.busy < .3 else IDLE_FPS)

    # -------- menu

    def menu(self):
        menu, p = CreatePopupMenu(), POINT()
        AppendMenu(menu, 8 * self.paused, PAUSE, "Pause")
        AppendMenu(menu, 8 * (login_command() is not None), LOGIN, "Start at Login")
        AppendMenu(menu, 0, QUIT, "Quit")
        user32.GetCursorPos(byref(p))
        SetForegroundWindow(self.hwnd)                    # or the menu would not close when clicking elsewhere
        choice = TrackPopupMenu(menu, 0x100, p.x, p.y, 0, self.hwnd, None)
        DestroyMenu(menu)
        if choice == PAUSE:
            self.paused = not self.paused
            self.wake()
        elif choice == LOGIN:
            toggle_login()
        elif choice == QUIT:
            DestroyWindow(self.hwnd)

    def quit(self):
        NotifyIcon(2, byref(self.tray))
        for w in self.windows.values():
            w.close()
        InvalidateRect(self.parent, None, True)           # bring the normal wallpaper back
        user32.PostQuitMessage(0)

    def message(self, hwnd, msg, wparam, lparam):
        if hwnd in self.windows:
            if msg == WM_PAINT:
                ps = PAINTSTRUCT()
                self.windows[hwnd].paint(BeginPaint(hwnd, byref(ps)))
                EndPaint(hwnd, byref(ps))
                return 0
            if msg == WM_ERASEBKGND:
                return 1
        elif hwnd == getattr(self, "hwnd", None):
            if msg == WM_TIMER and wparam == TICK:
                self.tick()
            elif msg == WM_TIMER:
                KillTimer(hwnd, REBUILD)
                self.rebuild()
            elif msg == WM_DISPLAYCHANGE:
                SetTimer(hwnd, REBUILD, 700, None)        # these arrive in bursts; act once it settles
            elif msg == self.explorer_restarted:
                NotifyIcon(0, byref(self.tray))
                SetTimer(hwnd, REBUILD, 700, None)
            elif msg == WM_POWERBROADCAST and wparam == 0x8013:
                self.asleep = ctypes.cast(lparam, POINTER(DWORD))[5] == 0     # 16-byte GUID, length, then state
                self.wake()
            elif msg == WM_SESSION and wparam in (7, 8):
                self.locked = wparam == 7
                self.wake()
            elif msg == WM_TRAY and lparam in (0x202, 0x205):                 # left or right click
                self.menu()
            elif msg == WM_DESTROY:
                self.quit()
        return DefWindowProc(hwnd, msg, wparam, lparam)


def login_command():
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        try:
            return winreg.QueryValueEx(key, NAME)[0]
        except FileNotFoundError:
            return None


def toggle_login():
    on = login_command() is not None
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if on:
            winreg.DeleteValue(key, NAME)
        else:
            pythonw = Path(sys.executable).with_name("pythonw.exe")
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, f'"{pythonw}" "{HERE / "wallpaper_windows.py"}"')


def main():
    if sys.stderr is None:                                # pythonw has no console, so keep errors in a file
        sys.stdout = sys.stderr = open(HERE / "ascii-eye.log", "w", buffering=1)
    mutex = CreateMutex(None, False, "AsciiEyeWallpaper")
    if ctypes.get_last_error() == 183:
        sys.exit("ASCII Eye is already running.")
    SetDpiAwareness(HANDLE(-4))
    app, msg = App(), MSG()
    while GetMessage(byref(msg), None, 0, 0) > 0:
        DispatchMessage(byref(msg))
    del app, mutex


if __name__ == "__main__":
    main()
