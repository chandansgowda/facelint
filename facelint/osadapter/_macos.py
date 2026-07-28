"""macOS backend: Application Support, ioreg idle, afplay/say cues, AppKit window."""

from __future__ import annotations

import io
import os
import re
import subprocess
from pathlib import Path
from typing import Optional

NAME = "macos"
DEFAULT_SOUND = "/System/Library/Sounds/Funk.aiff"
FONT_PATHS = ("/System/Library/Fonts/SFNS.ttf", "/System/Library/Fonts/Helvetica.ttc")


def config_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "facelint"


def prepare_camera_env() -> None:
    """OpenCV's AVFoundation backend asks for camera authorization on whatever
    thread first opens the device. That request needs the main run loop, so it
    fails from our background thread. Skipping it lets us open the device
    directly; macOS' TCC still shows the normal system permission prompt.
    """
    os.environ.setdefault("OPENCV_AVFOUNDATION_SKIP_AUTH", "1")


def camera_backend(cv2) -> Optional[int]:
    return None  # AVFoundation is already the sensible default here


def idle_seconds() -> float:
    out = subprocess.run(
        ["ioreg", "-c", "IOHIDSystem"], capture_output=True, text=True, timeout=2
    ).stdout
    m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', out)
    return int(m.group(1)) / 1_000_000_000.0 if m else 0.0


# Cue processes are fire-and-forget, but we still poll the previous ones so
# finished children get reaped instead of lingering as zombies all day.
_children: list[subprocess.Popen] = []


def _spawn(cmd: list[str]) -> None:
    global _children
    _children = [p for p in _children if p.poll() is None]
    _children.append(subprocess.Popen(cmd))


def play_cue(cue: str, sound: str) -> None:
    if cue in ("sound", "both"):
        if sound and os.path.exists(sound):
            _spawn(["afplay", sound])
        else:
            _spawn(["osascript", "-e", "beep"])
    if cue in ("voice", "both"):
        from facelint.osadapter import VOICE_LINE

        _spawn(["say", VOICE_LINE])


def pil_to_nsimage(img):
    from AppKit import NSImage
    from Foundation import NSData

    buf = io.BytesIO()
    img.save(buf, "PNG")
    data = NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
    return NSImage.alloc().initWithData_(data)


class PreviewWindow:
    """A lightweight AppKit window that displays the dashboard image."""

    def __init__(self) -> None:
        self._window = None
        self._imageview = None
        self._size = None

    def _ensure(self, w: int, h: int) -> None:
        from AppKit import (
            NSWindow, NSImageView, NSMakeRect, NSBackingStoreBuffered,
            NSWindowStyleMaskTitled, NSWindowStyleMaskClosable,
            NSWindowStyleMaskMiniaturizable, NSImageScaleAxesIndependently,
            NSColor,
        )

        if self._window is not None:
            if self._size != (w, h):
                from AppKit import NSSize
                self._window.setContentSize_(NSSize(w, h))
                self._imageview.setFrame_(NSMakeRect(0, 0, w, h))
                self._size = (w, h)
            return

        style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable
        win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, w, h), style, NSBackingStoreBuffered, False)
        win.setTitle_("facelint - preview")
        # Without this AppKit can release the window when the user closes it,
        # so reopening the preview would crash.
        win.setReleasedWhenClosed_(False)
        win.setBackgroundColor_(NSColor.colorWithCalibratedRed_green_blue_alpha_(0.05, 0.06, 0.086, 1.0))
        iv = NSImageView.alloc().initWithFrame_(NSMakeRect(0, 0, w, h))
        iv.setImageScaling_(NSImageScaleAxesIndependently)
        win.setContentView_(iv)
        win.center()
        self._window, self._imageview, self._size = win, iv, (w, h)

    def show(self, img) -> None:
        self._ensure(img.width, img.height)
        self._imageview.setImage_(pil_to_nsimage(img))
        self._window.makeKeyAndOrderFront_(None)

    def update(self, img) -> None:
        if self._window is not None and self._window.isVisible():
            self._ensure(img.width, img.height)
            self._imageview.setImage_(pil_to_nsimage(img))

    def is_visible(self) -> bool:
        return self._window is not None and bool(self._window.isVisible())

    def hide(self) -> None:
        if self._window is not None:
            self._window.orderOut_(None)
