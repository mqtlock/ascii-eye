"""Puts the eye on the desktop: one window per monitor, under the icons, plus a menu bar item."""
import fcntl
import os
import plistlib
import signal
import sys
import time
import zlib
from pathlib import Path

import numpy as np
import objc
import Quartz
from AppKit import (NSApp, NSApplication, NSApplicationActivationPolicyAccessory,
                    NSApplicationDidChangeScreenParametersNotification, NSBackingStoreBuffered, NSColor, NSEvent,
                    NSImage, NSMenu, NSMenuItem, NSScreen, NSStatusBar, NSVariableStatusItemLength, NSView, NSWindow,
                    NSWindowCollectionBehaviorCanJoinAllSpaces, NSWindowCollectionBehaviorIgnoresCycle,
                    NSWindowCollectionBehaviorStationary, NSWindowDidChangeOcclusionStateNotification,
                    NSWindowOcclusionStateVisible, NSWindowStyleMaskBorderless, NSWorkspace,
                    NSWorkspaceActiveSpaceDidChangeNotification,
                    NSWorkspaceScreensDidSleepNotification, NSWorkspaceScreensDidWakeNotification)
from Foundation import (NSActivityUserInitiatedAllowingIdleSystemSleep, NSDate, NSDistributedNotificationCenter,
                        NSNotificationCenter, NSObject, NSProcessInfo, NSRunLoop, NSRunLoopCommonModes, NSTimer, NSURL)
from IOSurface import (IOSurfaceCreate, IOSurfaceGetBaseAddress, IOSurfaceGetBytesPerRow, IOSurfaceLock,
                       IOSurfaceUnlock, kIOSurfaceBytesPerElement, kIOSurfaceHeight, kIOSurfacePixelFormat,
                       kIOSurfaceWidth)

from eye import Eye
from motion import Gaze, Mood
from settings import FPS

LABEL = "local.ascii-eye"
AGENT = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
HERE = Path(__file__).resolve().parent
LOCK = Path.home() / "Library/Caches" / f"{LABEL}.pid"
PICTURES = Path.home() / "Library/Application Support" / LABEL


IDLE_FPS = 15                       # cursor checks per second while nothing moves


def closed_picture(eye):
    """File with the closed eye. Named after its content, because macOS ignores a changed file with an old name."""
    image = eye.image(lid=0)
    path = PICTURES / f"closed-{zlib.crc32(image.tobytes()):08x}.png"
    if not path.exists():
        PICTURES.mkdir(parents=True, exist_ok=True)
        image.save(path.with_suffix(".tmp"), "PNG")
        path.with_suffix(".tmp").rename(path)
    return NSURL.fileURLWithPath_(str(path))


class Canvas:
    """A GPU-visible grey pixel buffer that remembers which characters it shows."""

    def __init__(self, eye):
        w, h = eye.px_w, eye.px_h
        self.surface = IOSurfaceCreate({kIOSurfaceWidth: w, kIOSurfaceHeight: h, kIOSurfaceBytesPerElement: 1,
                                        kIOSurfacePixelFormat: int.from_bytes(b"L008", "big")})
        stride = IOSurfaceGetBytesPerRow(self.surface)
        raw = np.frombuffer(IOSurfaceGetBaseAddress(self.surface).as_buffer(stride * h), np.uint8)
        top, left = (h - eye.rows * eye.ch) // 2, (w - eye.cols * eye.cw) // 2
        self.cells = np.ndarray((eye.rows, eye.cols, eye.ch), f"V{eye.cw}", raw, top * stride + left,
                                (eye.ch * stride, eye.cw, stride))
        self.codes = np.zeros(eye.rows * eye.cols, np.uint16)
        IOSurfaceLock(self.surface, 0, None)
        raw[:] = 0
        IOSurfaceUnlock(self.surface, 0, None)

    def draw(self, codes, atlas):
        changed = np.flatnonzero(codes != self.codes)
        if len(changed):
            r, c = np.divmod(changed, self.cells.shape[1])
            IOSurfaceLock(self.surface, 0, None)
            self.cells[r, c] = atlas[codes[changed]]
            IOSurfaceUnlock(self.surface, 0, None)
            self.codes = codes


class EyeWindow:
    def __init__(self, screen, eye):
        f = screen.frame()
        self.eye, self.state = eye, None
        self.shown = np.full(len(eye.at), -99, np.float32)
        self.gaze = Gaze((f.origin.x + f.size.width / 2, f.origin.y + f.size.height / 2),
                         (f.size.width, f.size.height), eye.unit)
        self.atlas = eye.glyphs.tiles.view(f"V{eye.cw}")[..., 0]
        self.canvases = [Canvas(eye), Canvas(eye)]

        w = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            f, NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False)
        w.setReleasedWhenClosed_(False)
        w.setLevel_(Quartz.CGWindowLevelForKey(Quartz.kCGDesktopWindowLevelKey))
        w.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorStationary
                                 | NSWindowCollectionBehaviorIgnoresCycle)
        w.setIgnoresMouseEvents_(True)
        w.setBackgroundColor_(NSColor.blackColor())
        w.setHasShadow_(False)
        view = NSView.alloc().initWithFrame_(((0, 0), f.size))
        self.layer = Quartz.CALayer.layer()
        self.layer.setContentsScale_(screen.backingScaleFactor())
        self.layer.setMagnificationFilter_(Quartz.kCAFilterNearest)
        self.layer.setOpaque_(True)
        view.setLayer_(self.layer)
        view.setWantsLayer_(True)
        w.setContentView_(view)
        w.setFrame_display_(f, True)
        w.orderFrontRegardless()
        self.window = w

    def visible(self):
        return bool(self.window.occlusionState() & NSWindowOcclusionStateVisible)

    def tick(self, mood, now, dt):
        state = self.gaze.step(mood, now, dt)
        if state == self.state:
            return False
        self.state = state
        self.canvases.reverse()                          # never draw into the buffer on screen
        self.canvases[0].draw(self.eye.cells(**state, shown=self.shown), self.atlas)
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)
        self.layer.setContents_(self.canvases[0].surface)
        Quartz.CATransaction.commit()
        return True


class Controller(NSObject):
    def applicationDidFinishLaunching_(self, _):
        self.windows, self.eyes, self.closed, self.timer = [], {}, {}, None
        self.paused = self.asleep = self.locked = False
        self.last = self.busy = time.monotonic()
        self.mood = Mood(self.last)
        # without this, App Nap slows the timer because we never have a normal window
        self.activity = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
            NSActivityUserInitiatedAllowingIdleSystemSleep, "animating the wallpaper")
        self.buildMenu()
        self.rebuild()
        local, shared = NSNotificationCenter.defaultCenter(), NSWorkspace.sharedWorkspace().notificationCenter()
        lock = NSDistributedNotificationCenter.defaultCenter()
        for centre, name, action in (
                (local, NSApplicationDidChangeScreenParametersNotification, "screensChanged:"),
                (local, NSWindowDidChangeOcclusionStateNotification, "wake:"),
                (shared, NSWorkspaceScreensDidSleepNotification, "displaySlept:"),
                (shared, NSWorkspaceScreensDidWakeNotification, "displayWoke:"),
                (shared, NSWorkspaceActiveSpaceDidChangeNotification, "closeUnderneath:"),
                (lock, "com.apple.screenIsLocked", "screenLocked:"),
                (lock, "com.apple.screenIsUnlocked", "screenUnlocked:")):
            centre.addObserver_selector_name_object_(self, action, name, None)

    @objc.python_method
    def buildMenu(self):
        self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        self.item.button().setImage_(NSImage.imageWithSystemSymbolName_accessibilityDescription_("eye", "ASCII Eye"))
        menu = NSMenu.alloc().init()
        for title, action in (("Pause", "togglePause:"), ("Start at Login", "toggleLogin:"), ("Quit", "quit:")):
            entry = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, "")
            entry.setTarget_(self)
            menu.addItem_(entry)
            if action == "toggleLogin:":
                entry.setState_(AGENT.exists())
        self.item.setMenu_(menu)

    # -------- displays

    def screensChanged_(self, _):                        # arrives in bursts; act once it settles
        NSObject.cancelPreviousPerformRequestsWithTarget_selector_object_(self, "rebuild", None)
        self.performSelector_withObject_afterDelay_("rebuild", None, 0.7)

    def rebuild(self):
        for w in self.windows:
            w.window.close()
        screens = NSScreen.screens()
        keys = [(s.frame().size.width, s.frame().size.height, s.backingScaleFactor()) for s in screens]
        self.eyes = {k: self.eyes.get(k) or Eye(*k) for k in set(keys)}
        self.windows = [EyeWindow(s, self.eyes[k]) for s, k in zip(screens, keys)]
        self.closed = {k: self.closed.get(k) or closed_picture(e) for k, e in self.eyes.items()}
        self.closeUnderneath_(None)
        self.wake_(None)

    def closeUnderneath_(self, _):
        """The lock screen shows the system wallpaper, so that is a closed eye. macOS keeps one per space."""
        desk = NSWorkspace.sharedWorkspace()
        for s in NSScreen.screens():
            url = self.closed.get((s.frame().size.width, s.frame().size.height, s.backingScaleFactor()))
            if url and desk.desktopImageURLForScreen_(s) != url:
                ok, error = desk.setDesktopImageURL_forScreen_options_error_(url, s, {}, None)
                if not ok:
                    print("could not set the lock screen picture:", error, flush=True)

    # -------- running only when someone can see it

    def wake_(self, _):
        run = not (self.paused or self.asleep or self.locked) and any(w.visible() for w in self.windows)
        if run and not self.timer:
            self.last = time.monotonic()
            self.timer = NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(
                1 / FPS, self, "tick:", None, True)
            self.timer.setTolerance_(.1 / FPS)
            NSRunLoop.mainRunLoop().addTimer_forMode_(self.timer, NSRunLoopCommonModes)
        elif not run and self.timer:
            self.timer.invalidate()
            self.timer = None

    def tick_(self, _):
        now = time.monotonic()
        dt, self.last = min(now - self.last, .1), now
        p = NSEvent.mouseLocation()
        self.mood.update(now, (p.x, p.y))
        for w in self.windows:
            if w.visible() and w.tick(self.mood, now, dt):
                self.busy = now
        if now - self.busy > .3:                         # nothing is moving: look around less often
            self.timer.setFireDate_(NSDate.dateWithTimeIntervalSinceNow_(1 / IDLE_FPS))

    def displaySlept_(self, _):
        self.asleep = True
        self.wake_(None)

    def displayWoke_(self, _):
        self.asleep = False
        self.wake_(None)

    def screenLocked_(self, _):
        self.locked = True
        self.wake_(None)

    def screenUnlocked_(self, _):
        self.locked = False
        self.wake_(None)

    # -------- menu

    def togglePause_(self, sender):
        self.paused = not self.paused
        sender.setState_(self.paused)
        self.wake_(None)

    def toggleLogin_(self, sender):
        if AGENT.exists():
            AGENT.unlink()
        else:
            AGENT.parent.mkdir(exist_ok=True)
            AGENT.write_bytes(plistlib.dumps({
                "Label": LABEL, "RunAtLoad": True, "ProcessType": "Interactive",
                "ProgramArguments": [sys.executable, str(HERE / "wallpaper.py")]}))
        sender.setState_(AGENT.exists())

    def quit_(self, _):
        NSApp.terminate_(None)


def main():
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    lock = open(LOCK, "a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("ASCII Eye is already running.")
    lock.truncate(0)
    lock.write(str(os.getpid()))
    lock.flush()
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    controller = Controller.alloc().init()
    app.setDelegate_(controller)
    app.run()


if __name__ == "__main__":
    main()
