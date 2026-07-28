"""Platform abstraction layer for facelint.

Set ``FACELINT_DEBUG=1`` to log detection and cue decisions to stderr. Cue
failures are always logged, because a silent alert is indistinguishable from a
missed detection otherwise.

Everything OS-specific lives behind this package: where the config file goes,
how the idle timer is read, how the alert cue is played, which OpenCV capture
backend to use, and how the preview window is drawn.

``detector.py``, ``config.py`` and ``preview.py`` import from here so the
detection logic and the dashboard rendering stay single-source across macOS and
Windows. Only the menu-bar/tray shell (``app_macos.py`` / ``app_windows.py``) is
written twice, because AppKit menus and Win32 tray menus share no useful API.

Each backend module exposes the same surface:

    NAME               short platform name, for diagnostics
    DEFAULT_SOUND      default value for the ``sound`` config key
    FONT_PATHS         candidate font files for the dashboard, best first
    config_dir()       -> Path to the per-user config directory
    prepare_camera_env()  set any env vars OpenCV needs before importing cv2
    camera_backend(cv2)   -> OpenCV backend flag, or None for the default
    idle_seconds()     -> seconds since the last keyboard/mouse input
    play_cue(cue, sound)  play the sound and/or voice alert
    PreviewWindow      window class with show/update/is_visible/hide
"""

from __future__ import annotations

import sys

IS_MACOS = sys.platform == "darwin"
IS_WINDOWS = sys.platform == "win32"

if IS_MACOS:
    from facelint.osadapter import _macos as _impl
elif IS_WINDOWS:
    from facelint.osadapter import _windows as _impl
else:
    # Linux and friends are not a supported target for the tray app, but the
    # pure geometry and the dashboard renderer are portable, so importing this
    # package must not explode: the tests rely on it.
    from facelint.osadapter import _generic as _impl

NAME = _impl.NAME
DEFAULT_SOUND = _impl.DEFAULT_SOUND
FONT_PATHS = _impl.FONT_PATHS

config_dir = _impl.config_dir
prepare_camera_env = _impl.prepare_camera_env
camera_backend = _impl.camera_backend
idle_seconds = _impl.idle_seconds
play_cue = _impl.play_cue
PreviewWindow = _impl.PreviewWindow

# What the voice cue says, shared by every backend.
VOICE_LINE = "Hands off your face"

__all__ = [
    "IS_MACOS",
    "IS_WINDOWS",
    "NAME",
    "DEFAULT_SOUND",
    "FONT_PATHS",
    "VOICE_LINE",
    "config_dir",
    "prepare_camera_env",
    "camera_backend",
    "idle_seconds",
    "play_cue",
    "PreviewWindow",
]
