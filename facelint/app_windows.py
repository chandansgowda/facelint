"""facelint system-tray application (Windows).

Mirror image of the macOS shell in ``app_macos.py``:

  * Tk owns the process' main thread, because Tk is not thread-safe and the
    preview window lives on it. Periodic work is scheduled with ``root.after``,
    which is this platform's equivalent of ``rumps.Timer``.
  * pystray runs its Win32 message loop on a worker thread. Menu callbacks
    therefore arrive off the main thread, so anything touching Tk is bounced
    back via ``root.after(0, ...)``.
  * The detector keeps its own background thread, unchanged.

Shared labels and status logic come from :mod:`facelint.uitext` so the two
shells cannot drift apart.
"""

from __future__ import annotations

import os
import queue
import threading
from pathlib import Path
from typing import Optional

from PIL import Image

from facelint import __version__
from facelint.config import (
    CUE_CHOICES,
    HOLD_CHOICES,
    IDLE_TIMEOUT_CHOICES,
    NUDGE_INTERVAL_CHOICES,
    SENSITIVITIES,
    Config,
)
from facelint.detector import FaceTouchDetector
from facelint.osadapter import PreviewWindow
from facelint.preview import render_dashboard
from facelint.uitext import (
    ABOUT_TEXT,
    CUE_LABELS,
    SENSITIVITY_LABELS,
    STATE_ICONS,
    alert_message,
    idle_label,
    preview_info,
    secs_label,
    status_for,
)

ICONS = Path(__file__).parent / "resources" / "icons"

UPDATE_INTERVAL_MS = 200  # tray tooltip / menu refresh
PREVIEW_INTERVAL_MS = 70  # ~14 fps preview refresh

# The shipped state icons are black-on-transparent macOS template images, which
# would all but vanish on a dark Windows taskbar. We keep the shapes and tint
# them per state instead: colored glyphs read well on light and dark taskbars.
STATE_TINTS = {
    "ok": (120, 200, 255),
    "alert": (235, 80, 68),
    "paused": (245, 184, 84),
    "idle": (245, 184, 84),
    "error": (235, 80, 68),
}


def _tinted_icon(state: str) -> Image.Image:
    """Load a state icon and recolor its opaque pixels for taskbar contrast."""
    filename, _template = STATE_ICONS[state]
    img = Image.open(ICONS / filename).convert("RGBA")
    tint = STATE_TINTS.get(state, (255, 255, 255))
    solid = Image.new("RGBA", img.size, tint + (255,))
    solid.putalpha(img.getchannel("A"))
    return solid


class FacelintTrayApp:
    def __init__(self) -> None:
        import tkinter as tk

        self.config = Config()
        self.detector = FaceTouchDetector(get_setting=self.config.get)

        self._root = tk.Tk()
        self._root.withdraw()
        self._root.title("facelint")

        self._preview_win: Optional[PreviewWindow] = None
        self._auto_preview_done = False
        self._icon_state: Optional[str] = None
        self._status_text = "Starting..."
        self._icon_images = {s: _tinted_icon(s) for s in STATE_ICONS}
        # Menu callbacks fire on the pystray thread; Tk work is queued here.
        self._calls: queue.Queue = queue.Queue()

        self._icon = self._build_icon()

    # -- menu ---------------------------------------------------------------
    def _build_icon(self):
        from pystray import Icon, Menu, MenuItem

        def radio(label, key, value, current):
            return MenuItem(
                label,
                self._set_setting(key, value),
                checked=lambda _item, v=value, k=key: current(k) == v,
                radio=True,
            )

        get = self.config.get

        sensitivity = Menu(*[
            radio(SENSITIVITY_LABELS[l], "sensitivity", l, get) for l in SENSITIVITIES
        ])
        hold = Menu(*[
            MenuItem(f"{s:g} seconds", self._set_setting("hold_seconds", s),
                     checked=lambda _i, s=s: abs(float(get("hold_seconds")) - s) < 1e-6,
                     radio=True)
            for s in HOLD_CHOICES
        ])
        nudge = Menu(*[
            MenuItem(secs_label(s), self._set_setting("nudge_interval_seconds", s),
                     checked=lambda _i, s=s: int(get("nudge_interval_seconds")) == s,
                     radio=True)
            for s in NUDGE_INTERVAL_CHOICES
        ])
        cues = Menu(*[
            MenuItem(CUE_LABELS[c], self._set_cue(c),
                     checked=lambda _i, c=c: get("cue") == c, radio=True)
            for c in CUE_CHOICES
        ])
        idle = Menu(*[
            MenuItem(idle_label(s), self._set_idle(s),
                     checked=lambda _i, s=s: self._current_idle() == s, radio=True)
            for s in IDLE_TIMEOUT_CHOICES
        ])

        menu = Menu(
            MenuItem(lambda _i: self._status_text, None, enabled=False),
            MenuItem(lambda _i: f"Touches today: {self.config.today_count}", None, enabled=False),
            Menu.SEPARATOR,
            MenuItem(lambda _i: ("Hide camera preview" if self.detector.preview_active
                                 else "Show camera preview"),
                     self._toggle_preview,
                     checked=lambda _i: self.detector.preview_active),
            MenuItem(lambda _i: ("Resume monitoring" if not self.config.get("monitoring")
                                 else "Pause monitoring"),
                     self._toggle_pause),
            Menu.SEPARATOR,
            MenuItem("Sensitivity", sensitivity),
            MenuItem("Hold time before alert", hold),
            MenuItem("Ignore chin and beard area", self._toggle_chin,
                     checked=lambda _i: bool(self.config.get("ignore_chin"))),
            Menu.SEPARATOR,
            MenuItem("Time between nudges", nudge),
            MenuItem("Alert cue", cues),
            MenuItem("Camera when idle", idle),
            Menu.SEPARATOR,
            MenuItem("Reset today's count", self._reset_count),
            MenuItem("About facelint", self._about),
            MenuItem("Quit facelint", self._quit),
        )
        return Icon("facelint", self._icon_images["ok"], "facelint", menu)

    def _current_idle(self) -> int:
        if not self.config.get("pause_when_idle"):
            return 0
        return int(self.config.get("idle_timeout_seconds"))

    # -- callbacks (pystray thread) -----------------------------------------
    def _set_setting(self, key: str, value):
        def cb(_icon=None, _item=None):
            self.config.set(key, value)
            self._refresh_menu()
        return cb

    def _set_cue(self, cue: str):
        def cb(_icon=None, _item=None):
            self.config.set("cue", cue)
            self._refresh_menu()
            self.detector.play_cue()  # preview the chosen cue
        return cb

    def _set_idle(self, secs: int):
        def cb(_icon=None, _item=None):
            self.config.set("pause_when_idle", secs != 0)
            if secs != 0:
                self.config.set("idle_timeout_seconds", secs)
            self._refresh_menu()
        return cb

    def _toggle_pause(self, _icon=None, _item=None) -> None:
        monitoring = not self.config.get("monitoring")
        self.config.set("monitoring", monitoring)
        self.detector.set_paused(not monitoring)
        self._refresh_menu()

    def _toggle_chin(self, _icon=None, _item=None) -> None:
        self.config.set("ignore_chin", not self.config.get("ignore_chin"))
        self._refresh_menu()

    def _reset_count(self, _icon=None, _item=None) -> None:
        self.config.reset_today()
        self._refresh_menu()

    def _about(self, _icon=None, _item=None) -> None:
        self._icon.notify(ABOUT_TEXT, f"facelint {__version__}")

    def _toggle_preview(self, _icon=None, _item=None) -> None:
        # Tk must only be touched from the main thread.
        self._calls.put(self._toggle_preview_main)

    def _quit(self, _icon=None, _item=None) -> None:
        self._calls.put(self._quit_main)

    def _refresh_menu(self) -> None:
        try:
            self._icon.update_menu()
        except Exception:
            pass

    # -- main-thread work ---------------------------------------------------
    def _toggle_preview_main(self) -> None:
        d = self.detector
        if d.preview_active:
            self._close_preview()
            return
        try:
            if self._preview_win is None:
                self._preview_win = PreviewWindow(self._root)
            d.set_preview(True)
            self._preview_win.show(
                render_dashboard(d.get_preview_frame(), preview_info(d, self.config))
            )
        except Exception as exc:
            d.set_preview(False)
            self._icon.notify(f"Could not open the preview window: {exc}", "facelint")
        self._refresh_menu()

    def _close_preview(self) -> None:
        self.detector.set_preview(False)
        if self._preview_win is not None:
            self._preview_win.hide()
        self._refresh_menu()

    def _quit_main(self) -> None:
        try:
            self._close_preview()
            self.detector.stop()
            self._icon.stop()
        finally:
            self._root.quit()

    def _pump_calls(self) -> None:
        """Run whatever the tray thread queued for the main thread."""
        while True:
            try:
                fn = self._calls.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                pass

    def update_ui(self) -> None:
        self._pump_calls()
        d = self.detector
        state, status = status_for(d, self.config)
        self._status_text = status
        if state != self._icon_state:
            self._icon_state = state
            self._icon.icon = self._icon_images[state]
        self._icon.title = f"facelint - {status}"

        if d.consume_alert():
            today, total = self.config.record_touch()
            try:
                self._icon.notify(alert_message(today, total), "Hands off your face!")
            except Exception:
                pass

        self._refresh_menu()

        if not self._auto_preview_done and os.environ.get("FACELINT_OPEN_PREVIEW"):
            self._auto_preview_done = True
            self._toggle_preview_main()

        self._root.after(UPDATE_INTERVAL_MS, self.update_ui)

    def update_preview(self) -> None:
        d = self.detector
        if d.preview_active and self._preview_win is not None:
            if not self._preview_win.is_visible():
                self._close_preview()
            else:
                try:
                    self._preview_win.update(
                        render_dashboard(d.get_preview_frame(), preview_info(d, self.config))
                    )
                except Exception:
                    pass
        self._root.after(PREVIEW_INTERVAL_MS, self.update_preview)

    # -- run ----------------------------------------------------------------
    def run(self) -> None:
        self.detector.set_paused(not self.config.get("monitoring"))
        self.detector.start()

        threading.Thread(target=self._icon.run, name="facelint-tray", daemon=True).start()

        self._root.after(UPDATE_INTERVAL_MS, self.update_ui)
        self._root.after(PREVIEW_INTERVAL_MS, self.update_preview)
        try:
            self._root.mainloop()
        finally:
            self.detector.stop()


def main() -> None:
    FacelintTrayApp().run()


if __name__ == "__main__":
    main()
