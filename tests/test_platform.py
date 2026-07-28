"""Platform-adapter and shared-UI tests (no camera, no MediaPipe, no tray).

Everything here runs on macOS, Windows and Linux: the assertions cover the
contract each backend must satisfy plus the shared status logic, not any
particular OS behaviour. Run with:

    python -m tests.test_platform    (or pytest)
"""

from __future__ import annotations

from pathlib import Path

from facelint import osadapter
from facelint.uitext import (
    CUE_LABELS,
    SENSITIVITY_LABELS,
    STATE_ICONS,
    alert_message,
    idle_label,
    preview_info,
    secs_label,
    status_for,
)


class _FakeDetector:
    """Stands in for FaceTouchDetector with plain attributes."""

    def __init__(self, **kw):
        self.camera_error = None
        self.auto_paused = False
        self.touching = False
        self.face_present = False
        self.preview_active = False
        self.fps = 0.0
        self.__dict__.update(kw)


class _FakeConfig:
    def __init__(self, **kw):
        self._d = {
            "monitoring": True,
            "sensitivity": "medium",
            "hold_seconds": 1.2,
        }
        self._d.update(kw)
        self.today_count = 3
        self.total_count = 42

    def get(self, key):
        return self._d.get(key)


def test_adapter_surface():
    """Every backend must expose the same names with the right shapes."""
    assert osadapter.NAME in ("macos", "windows", "generic")
    assert isinstance(osadapter.config_dir(), Path)
    assert osadapter.config_dir().name == "facelint"
    assert isinstance(osadapter.DEFAULT_SOUND, str)
    assert len(osadapter.FONT_PATHS) >= 1

    # idle_seconds must return a non-negative float and never raise
    idle = osadapter.idle_seconds()
    assert isinstance(idle, float) and idle >= 0.0

    # prepare_camera_env is idempotent
    osadapter.prepare_camera_env()
    osadapter.prepare_camera_env()

    # the window class satisfies the interface the app polls
    for name in ("show", "update", "is_visible", "hide"):
        assert hasattr(osadapter.PreviewWindow, name), name


def test_secs_label():
    assert secs_label(10) == "10 seconds"
    assert secs_label(30) == "30 seconds"
    assert secs_label(60) == "1 minute"
    assert secs_label(120) == "2 minutes"
    assert secs_label(300) == "5 minutes"
    # 90 is the default idle timeout, so it must not read "1 minutes"
    assert secs_label(90) == "1 minute 30 seconds"


def test_idle_label():
    assert idle_label(0) == "Always on"
    assert idle_label(30) == "Off after 30 seconds"
    assert idle_label(120) == "Off after 2 minutes"


def test_status_precedence():
    """Pause outranks an error; a touch outranks plain watching."""
    cfg = _FakeConfig(monitoring=False)
    state, text = status_for(_FakeDetector(camera_error="boom"), cfg)
    assert state == "paused" and text == "Paused"

    cfg = _FakeConfig()
    state, _ = status_for(_FakeDetector(camera_error="boom"), cfg)
    assert state == "error"

    state, _ = status_for(_FakeDetector(auto_paused=True), cfg)
    assert state == "idle"

    state, _ = status_for(_FakeDetector(touching=True, face_present=True), cfg)
    assert state == "alert"

    state, text = status_for(_FakeDetector(face_present=True, fps=13.0), cfg)
    assert state == "ok" and "13 fps" in text

    state, text = status_for(_FakeDetector(), cfg)
    assert state == "ok" and "no face" in text

    # an open preview keeps the UI live even while monitoring is off
    state, _ = status_for(
        _FakeDetector(preview_active=True, face_present=True), _FakeConfig(monitoring=False)
    )
    assert state == "ok"


def test_status_states_have_icons():
    """Every state status_for can return must map to a shipped icon."""
    cfg = _FakeConfig()
    seen = {
        status_for(_FakeDetector(camera_error="x"), cfg)[0],
        status_for(_FakeDetector(auto_paused=True), cfg)[0],
        status_for(_FakeDetector(touching=True), cfg)[0],
        status_for(_FakeDetector(face_present=True), cfg)[0],
        status_for(_FakeDetector(), cfg)[0],
        status_for(_FakeDetector(), _FakeConfig(monitoring=False))[0],
    }
    assert seen <= set(STATE_ICONS)
    icons = Path(__file__).resolve().parent.parent / "facelint" / "resources" / "icons"
    for state in seen:
        assert (icons / STATE_ICONS[state][0]).exists(), state


def test_preview_info():
    info = preview_info(_FakeDetector(face_present=True, fps=12.0), _FakeConfig())
    assert info["state"] == "watching"
    assert info["today"] == 3 and info["total"] == 42
    assert info["sensitivity"] == "medium"
    assert isinstance(info["hold"], float)

    assert preview_info(_FakeDetector(touching=True), _FakeConfig())["state"] == "touching"
    assert preview_info(_FakeDetector(), _FakeConfig())["state"] == "noface"
    assert preview_info(_FakeDetector(camera_error="e"), _FakeConfig())["state"] == "error"
    assert preview_info(_FakeDetector(), _FakeConfig(monitoring=False))["state"] == "paused"


def test_render_dashboard_is_portable():
    """The dashboard renders on any platform, with and without a frame."""
    import numpy as np

    from facelint.preview import render_dashboard

    info = preview_info(_FakeDetector(face_present=True, fps=14.0), _FakeConfig())
    frame = np.zeros((270, 480, 3), dtype=np.uint8)
    img = render_dashboard(frame, info)
    assert img.size[0] == 480 + 18 * 2
    assert img.mode == "RGB"

    # camera-off path must not raise
    assert render_dashboard(None, info).mode == "RGB"


def test_label_tables_cover_choices():
    from facelint.config import CUE_CHOICES, SENSITIVITIES

    assert set(SENSITIVITY_LABELS) == set(SENSITIVITIES)
    assert set(CUE_LABELS) == set(CUE_CHOICES)


def test_alert_message():
    assert alert_message(1, 9) == "1 today, 9 all-time"


def run() -> None:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"  ok  {name}")
    print("all platform tests passed")


if __name__ == "__main__":
    run()
