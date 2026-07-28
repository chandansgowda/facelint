"""Windows backend: %APPDATA%, GetLastInputInfo idle, winsound/SAPI cues, Tk window."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Optional

NAME = "windows"
# Shipped with every Windows install; a short, non-alarming chime.
DEFAULT_SOUND = r"C:\Windows\Media\Windows Notify System Generic.wav"
FONT_PATHS = (
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\tahoma.ttf",
    r"C:\Windows\Fonts\arial.ttf",
)


def config_dir() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Roaming"
    return root / "facelint"


def prepare_camera_env() -> None:
    return  # nothing to work around on Windows


def camera_backend(cv2) -> Optional[int]:
    """Prefer DirectShow. The default MSMF backend can take several seconds to
    open a webcam (and sometimes stalls on ``VideoCapture`` release), which is
    very visible here because we open and close the camera as you idle.
    """
    return getattr(cv2, "CAP_DSHOW", None)


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float:
    info = _LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(_LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    # Both values are 32-bit millisecond tick counts that wrap about every 49
    # days; the subtraction stays correct across a wrap if we mask it back.
    now = ctypes.windll.kernel32.GetTickCount()
    return ((now - info.dwTime) & 0xFFFFFFFF) / 1000.0


def _play_sound(sound: str) -> None:
    """Play the alert WAV.

    ``SND_ASYNC`` hands the file to the system mixer and returns, but the
    playback is bound to the calling process *and* is cancelled by the next
    ``PlaySound`` call, so overlapping alerts could cut each other off. We play
    synchronously on a short-lived worker thread instead: the detector loop still
    never blocks, and each cue is heard in full.
    """
    import winsound

    if not (sound and os.path.exists(sound)):
        winsound.MessageBeep(winsound.MB_ICONASTERISK)
        return

    def run() -> None:
        try:
            winsound.PlaySound(sound, winsound.SND_FILENAME)
        except Exception as exc:
            # Never silent: a cue that fails must be visible in the log.
            print(f"facelint: could not play {sound!r}: {exc}", file=sys.stderr, flush=True)
            try:
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            except Exception:
                pass

    threading.Thread(target=run, name="facelint-cue", daemon=True).start()


def _speak(line: str) -> None:
    """Speak via SAPI in a worker thread.

    PowerShell start-up is slow (a few hundred ms) and we do not want that on
    the detector thread, so this runs detached. CREATE_NO_WINDOW keeps a console
    from flashing up on every alert.
    """
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Speak('{line}')"
    )

    def run() -> None:
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass

    threading.Thread(target=run, name="facelint-voice", daemon=True).start()


def play_cue(cue: str, sound: str) -> None:
    if cue in ("sound", "both"):
        _play_sound(sound)
    if cue in ("voice", "both"):
        from facelint.osadapter import VOICE_LINE

        _speak(VOICE_LINE)


class PreviewWindow:
    """A Tk window that displays the dashboard image.

    Tk is not thread-safe, so every method here must be called from the thread
    that owns the Tk root. ``app_windows.py`` runs the Tk main loop on the
    process' main thread and drives the tray icon from a worker, which is the
    mirror image of the macOS arrangement.
    """

    def __init__(self, root=None) -> None:
        self._root = root
        self._owns_root = root is None
        self._toplevel = None
        self._label = None
        self._photo = None  # must be retained or Tk drops the image
        self._closed = False

    def _ensure(self) -> None:
        import tkinter as tk

        if self._toplevel is not None:
            return
        if self._root is None:
            self._root = tk.Tk()
            self._root.withdraw()
        win = tk.Toplevel(self._root)
        win.title("facelint - live preview")
        win.configure(bg="#0d1016")
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", self._on_close)
        label = tk.Label(win, bd=0, bg="#0d1016")
        label.pack()
        self._toplevel, self._label, self._closed = win, label, False

    def _on_close(self) -> None:
        self._closed = True
        if self._toplevel is not None:
            self._toplevel.withdraw()

    def _set_image(self, img) -> None:
        from PIL import ImageTk

        self._photo = ImageTk.PhotoImage(img)
        self._label.configure(image=self._photo)

    def show(self, img) -> None:
        self._ensure()
        self._set_image(img)
        self._closed = False
        self._toplevel.deiconify()
        self._toplevel.lift()

    def update(self, img) -> None:
        if self._toplevel is None or self._closed:
            return
        self._set_image(img)
        # Only needed when we own the root; otherwise the host main loop pumps.
        if self._owns_root:
            self._root.update()

    def is_visible(self) -> bool:
        if self._toplevel is None or self._closed:
            return False
        try:
            return bool(self._toplevel.winfo_viewable())
        except Exception:
            return False

    def hide(self) -> None:
        self._closed = True
        if self._toplevel is not None:
            self._toplevel.withdraw()
