"""Fallback backend for unsupported platforms (mainly Linux).

The tray shell is macOS/Windows only, but the geometry helpers and the dashboard
renderer are portable and unit-tested, so importing ``facelint.osadapter`` must
succeed everywhere. Everything here degrades quietly rather than raising.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

NAME = "generic"
DEFAULT_SOUND = ""
FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "facelint"


def prepare_camera_env() -> None:
    return


def camera_backend(cv2) -> Optional[int]:
    return None


def idle_seconds() -> float:
    return 0.0  # no idle source; effectively "always active"


def play_cue(cue: str, sound: str) -> None:
    print("\a", end="", flush=True)


class PreviewWindow:
    """Stub that reports itself as never visible."""

    def show(self, img) -> None:
        raise NotImplementedError("The preview window needs macOS or Windows.")

    def update(self, img) -> None:
        return

    def is_visible(self) -> bool:
        return False

    def hide(self) -> None:
        return
