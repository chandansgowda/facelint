"""Shared UI strings and state logic for both tray shells.

``app_macos.py`` (rumps/AppKit) and ``app_windows.py`` (pystray/Tk) render very
different menus, but they show the same labels and derive the same status from
the same detector state. That common part lives here so the two shells cannot
drift apart.
"""

from __future__ import annotations

from typing import Optional

SENSITIVITY_LABELS = {
    "low": "Low - only clear touches",
    "medium": "Medium - balanced",
    "high": "High - even light touches",
}
CUE_LABELS = {"sound": "Sound", "voice": "Voice", "both": "Sound + Voice"}

# state -> (icon filename, is a macOS template icon?)
STATE_ICONS = {
    "ok": ("ok.png", True),
    "alert": ("alert.png", False),  # colored, stands out
    "paused": ("paused.png", True),
    "idle": ("idle.png", True),
    "error": ("error.png", True),
}

ABOUT_TEXT = (
    "Keep your hands off your face, for healthier skin.\n\n"
    "facelint watches your webcam and gently nudges you when you touch your "
    "face. Everything runs locally; no video ever leaves your machine, and the "
    "camera turns off when you pause or step away."
)


def secs_label(secs: float) -> str:
    secs = int(secs)
    if secs < 60:
        return f"{secs} seconds"
    minutes, rest = divmod(secs, 60)
    unit = "minute" if minutes == 1 else "minutes"
    if rest:
        # e.g. 90 -> "1 minute 30 seconds" rather than a bare "1 minutes"
        return f"{minutes} {unit} {rest} seconds"
    return f"{minutes} {unit}"


def idle_label(secs: int) -> str:
    return "Always on" if secs == 0 else f"Off after {secs_label(secs)}"


def status_for(detector, config) -> tuple[str, str]:
    """Return ``(icon_state, status_line)`` for the current detector state.

    The order matters: an explicit pause outranks an error, and a live touch
    outranks the ordinary watching state.
    """
    if not config.get("monitoring") and not detector.preview_active:
        return "paused", "Paused"
    if detector.camera_error:
        return "error", detector.camera_error
    if detector.auto_paused:
        return "idle", "Idle - camera off (you stepped away)"
    if detector.touching:
        return "alert", "Hands on your face!"
    if detector.face_present:
        return "ok", f"Watching - {detector.fps:.0f} fps"
    return "ok", "Watching - no face detected"


def preview_info(detector, config) -> dict:
    """Build the ``info`` dict that :func:`preview.render_dashboard` consumes."""
    if detector.camera_error:
        state, status = "error", detector.camera_error
    elif not config.get("monitoring") and not detector.preview_active:
        state, status = "paused", "Paused"
    elif detector.touching:
        state, status = "touching", "Hands on your face!"
    elif detector.face_present:
        state, status = "watching", "Watching you"
    else:
        state, status = "noface", "No face detected"
    return {
        "state": state,
        "status_text": status,
        "today": config.today_count,
        "total": config.total_count,
        "sensitivity": config.get("sensitivity"),
        "hold": float(config.get("hold_seconds")),
        "fps": detector.fps,
    }


def alert_message(today: int, total: int) -> str:
    return f"{today} today, {total} all-time"
