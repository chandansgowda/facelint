# facelint

Menu bar (macOS) and system tray (Windows) app that watches the webcam and
nudges the user when they touch their face, to build the habit of keeping hands
off for healthier skin. Everything runs locally; no video leaves the machine.

## Commands

```sh
# dev setup (3.9-3.13; see Gotchas if MediaPipe misbehaves on 3.13)
uv venv
uv pip install -e .

python -m pytest tests/         # pure-logic tests, no camera needed
facelint                        # run the app (or: python -m facelint)

# regenerate icons after editing the generator
python -m facelint.resources.make_icons

# build a release
uv build                        # -> dist/facelint-<v>.tar.gz + .whl
```

There is no separate lint/format config; match the surrounding style (type
hints, module docstrings, `from __future__ import annotations`).

## Tech stack

- `rumps` for the macOS menu bar (pulls in pyobjc / AppKit).
- `pystray` for the Windows tray icon; `tkinter` (stdlib) for its preview window.
- MediaPipe **Tasks API** (`FaceDetector` + `HandLandmarker`) for detection.
- OpenCV (`opencv-contrib-python`, comes via MediaPipe) for camera capture.
- Pillow for the dashboard composite (declared explicitly, not relied on
  transitively via MediaPipe).
- Cues: `afplay`/`say` on macOS, `winsound` + SAPI via PowerShell on Windows.
  No extra audio deps on either platform.
- Idle detection via `ioreg` (macOS) and `GetLastInputInfo` (Windows). No Quartz.

## Module map

- `facelint/app.py` - thin entry point. Dispatches to the platform shell and
  exits with a message on unsupported platforms.
- `facelint/app_macos.py` - `rumps.App` subclass. Owns the menu, state icons,
  two `rumps.Timer`s (UI refresh + preview refresh), and the preview window.
  All UI/AppKit work happens here on the main thread.
- `facelint/app_windows.py` - `pystray` tray icon + Tk. **Inverted threading vs
  macOS**: Tk owns the main thread (it is not thread-safe and the preview lives
  on it) and pystray's Win32 loop runs on a worker. Menu callbacks therefore
  arrive off-main and bounce Tk work through a `queue.Queue` drained by
  `update_ui`. Periodic work uses `root.after`, not `rumps.Timer`.
- `facelint/osadapter/` - the platform boundary. `_macos.py`, `_windows.py`,
  `_generic.py` each expose `config_dir`, `prepare_camera_env`,
  `camera_backend`, `idle_seconds`, `play_cue`, `PreviewWindow`,
  `DEFAULT_SOUND`, `FONT_PATHS`. Add a platform here, not with `sys.platform`
  branches in the detector.
- `facelint/uitext.py` - labels plus `status_for()` / `preview_info()`, shared by
  both shells so they cannot drift apart. Unit-tested.
- `facelint/detector.py` - `FaceTouchDetector`. Runs the camera + MediaPipe
  loop on a background thread. Also holds the pure geometry helpers
  (`BBox`, `touch_region`, `hands_touch_face`, `draw_overlays`) which have no
  camera/MediaPipe dependency and are unit-tested.
- `facelint/config.py` - `Config`, a thread-safe JSON store under
  `osadapter.config_dir()`, plus daily stats.
- `facelint/models.py` - downloads + caches the two MediaPipe `.task`/`.tflite`
  model files on first run (the wheels ship no models).
- `facelint/preview.py` - `render_dashboard()` (pure Pillow, portable) and a
  re-export of the platform `PreviewWindow`.
- `facelint/resources/` - generated icons + `make_icons.py` generator.

## Detection design

Per frame: run `FaceDetector` (cheap) to get the face box + the mouth keypoint
(BlazeFace keypoint index 3). Run `HandLandmarker` only when a face is present.
A "touch" is any selected hand landmark falling inside the active region.

- **Sensitivity is a signed margin** around the face box (`SENSITIVITY_PROFILES`):
  - low `-0.10` (inset, fingertips only): hand must be clearly inside.
  - medium `0.0` (exact box, fingertips + joints).
  - high `+0.12` (grown, all 21 points): reacts to near/edge touches.
  Negative margin shrinks the box so edge grazes do not count. Do not flip the
  sign; growing the box on "low" was the original accuracy bug.
- **Chin/beard exclusion** (`ignore_chin`, default on): drop landmarks below the
  mouth line so resting the chin or stroking a beard does not alert. Falls back
  to the bottom `_CHIN_FALLBACK_FRACTION` of the box if no mouth keypoint.
  This is shape-based, not colour-based, so it is beard/skin-colour agnostic.
- **Hold + interval**: a touch must persist `hold_seconds` before it counts, and
  two alerts are always at least `nudge_interval_seconds` apart (no nagging).
- **Face memory**: a vanished face stays valid for `FACE_MEMORY_SECONDS` so a
  hand covering the face still counts even when detection briefly loses it.
- The frame is mirrored (`cv2.flip`) for a natural selfie view; detection is
  symmetric so this does not affect results.

## Performance and power

Designed to be light enough to run all day:

- **Adaptive frame rate**: `IDLE_FPS` (4) while nothing happens, `ACTIVE_FPS`
  (13) for `ACTIVE_LINGER_SECONDS` after a hand appears, `PREVIEW_FPS` (15)
  while the preview is open.
- **Skip the hand model when no face is present** (nothing to touch).
- **Downscale** frames to `PROCESS_WIDTH` (480) before inference.
- **Release the camera** (and its LED) entirely when paused or when the user is
  idle. Steady state is roughly 9% of one core active, near zero idle.

Measured CPU regressed badly at 30 fps (about 41%); keep the adaptive caps.

## Threading model

Shared by both platforms:

- The detector runs one background thread. It publishes plain state through a
  lock (`_State`) and exposes thread-safe properties.
- `update_ui` (every 0.2s) reads detector state and updates icon/menu, and
  pulls one-shot alerts via `detector.consume_alert()` so the notification fires
  on the UI thread.
- The detector plays the sound/voice cue itself (thread-safe on both platforms)
  for low latency; only the desktop notification is deferred to the UI thread.
- `_stop.wait(...)` is used for pacing so shutdown is immediate.

Platform differences, and they are the mirror image of each other:

- **macOS**: the `rumps` run loop owns the main thread. Never touch AppKit
  (icon, menu, notifications, the preview window) off the main thread.
- **Windows**: **Tk owns the main thread** and pystray's Win32 loop runs on a
  worker, because Tk is not thread-safe and the preview window lives on it.
  Menu callbacks arrive on the pystray thread, so anything touching Tk is queued
  (`self._calls`) and drained by `update_ui` on the main thread. Config writes
  are safe from either thread (`Config` holds an `RLock`).

## Preview window

Optional calibration view (menu: "Show camera preview"). The detector annotates
the frame (`draw_overlays`: face box, translucent touch zone, hand skeletons)
only while `_preview` is set, and stores the latest frame. `update_preview`
composites the premium dashboard with Pillow (`render_dashboard`: header, camera
card, status pill, stat chips) and hands it to the platform `PreviewWindow`
(`NSImage` in an `NSImageView`, or an `ImageTk.PhotoImage` in a Tk label).
Opening the preview forces the camera on (overrides pause/idle); closing it is
detected via `is_visible()` and turns preview mode back off. The preview is
heavier (about 26% CPU on macOS); it is a tool, not a default.

`render_dashboard` is pure Pillow and unit-tested on every platform; keep it
that way and keep window code in `osadapter`.

## Config schema (`config.json`)

`monitoring` (bool), `sensitivity` (low|medium|high), `hold_seconds`,
`nudge_interval_seconds`, `ignore_chin` (bool), `pause_when_idle` (bool),
`idle_timeout_seconds` (0 = never), `cue` (sound|voice|both), `sound` (path),
`camera_index`, and `stats` {date, today, total}. Defaults live in
`config.py:DEFAULTS`; unknown keys are ignored on load and the file is written on
first run.

`sound` defaults to `osadapter.DEFAULT_SOUND`, so it differs per platform
(`/System/Library/Sounds/Funk.aiff` vs `C:\Windows\Media\Windows Notify System
Generic.wav`). A missing file falls back to a system beep rather than failing.
Values are not type-validated on load, so a hand-edited non-numeric
`hold_seconds` still raises at startup.

## Gotchas (read before debugging)

- **Python range is 3.9 to 3.13.** MediaPipe's classifiers claim 3.9-3.12, but
  1.0.0 wheels are `py3-none` with no `requires_python`, and they import and run
  fine on 3.13 (verified on Windows). If MediaPipe misbehaves on 3.13, drop to
  3.12 with `uv venv --python 3.12`.
- **The MediaPipe wheels are Tasks-only.** `mediapipe.solutions` and
  `mediapipe.python` do not exist. Use `mediapipe.tasks.python.vision`. Models
  are not bundled, hence `models.py` downloads them.
- **Camera from a background thread needs** `OPENCV_AVFOUNDATION_SKIP_AUTH=1`
  on macOS (set via `osadapter.prepare_camera_env()`, called at import time in
  `detector.py`). Without it OpenCV tries to request camera auth from a non-main
  thread and fails ("can not spin main run loop"). macOS TCC still shows the
  normal permission prompt.
- **Windows needs `CAP_DSHOW`** (`osadapter.camera_backend`). The default MSMF
  backend is slow to open a webcam and can stall on release, which is very
  visible because we open/close the camera as the user idles. Measured open time
  with DSHOW is about 1.9s.
- **Windows tray icons must be tinted.** The shipped state icons are
  black-on-transparent macOS template images and are near-invisible on a dark
  taskbar, so `app_windows._tinted_icon` recolors the alpha channel per state.
- VIDEO running mode needs **strictly increasing timestamps**; we derive ms from
  `time.monotonic()` and clamp with `max(prev+1, ...)`.
- `FaceDetector` returns the bounding box in **pixels**; normalize by frame size.
  Hand landmarks are already normalized.
- MediaPipe prints chatty native logs and a harmless "clearcut" upload error;
  `GLOG_minloglevel` is set to quiet most of it.
- rumps sizes icons to 20pt, so ship 40px PNGs for crisp Retina. Template icons
  must be black-on-transparent; the alert icon is non-template (colored).

## Packaging and release

Two distribution channels:

- **PyPI** (`pip install facelint`) is the Windows path and works anywhere.
  Platform deps are gated with environment markers (`rumps` on `sys_platform ==
  'darwin'`, `pystray` on `'win32'`), so a Windows install never tries to build
  pyobjc and a macOS install never pulls pystray. Pillow is declared explicitly
  because `render_dashboard` needs it on every platform; do not go back to
  relying on MediaPipe's transitive matplotlib.
- **Homebrew** (macOS) installs an isolated `python@3.12` virtualenv. The formula
  does `pip install` of the package (deps resolve from PyPI) rather than
  vendoring the large MediaPipe tree as brew resources.

- Public repo: `chandansgowda/facelint`.
- Tap: `chandansgowda/homebrew-tap` (install: `brew tap chandansgowda/tap &&
  brew install facelint`). The formula lives there and is mirrored in
  `Formula/facelint.rb` for reference; keep both identical.

Release steps when cutting a new version:

1. Bump `version` in `pyproject.toml` and `__version__` in `facelint/__init__.py`.
2. `uv build` (sdist + wheel), then `twine check dist/*`.
3. Publish to PyPI: `twine upload dist/*`. **PyPI versions are immutable and
   cannot be reused**, so verify on TestPyPI first when unsure.
4. `gh release create v<v> dist/facelint-<v>.tar.gz` on `chandansgowda/facelint`.
5. Update `url` + `sha256` in both formula copies (repo + tap) and push the tap.
   Get the hash with `shasum -a 256 dist/facelint-<v>.tar.gz`.
6. Verify both: `pip install facelint` on Windows, and
   `brew update && brew install chandansgowda/tap/facelint` on macOS.

## Conventions

- README and user-facing text: professional, concise, no emojis, no em-dashes.
- Keep detection geometry pure and unit-tested; keep AppKit on the main thread.
- Prefer config + adaptive behavior over hard-coded constants when user-facing.
- **New OS-specific behavior goes in `osadapter`, not in a `sys.platform` branch
  inside the detector or the renderer.** Shared labels and status logic go in
  `uitext.py` so the two shells cannot drift.
- When touching one shell, check whether the other needs the same change.
