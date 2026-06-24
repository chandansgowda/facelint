# facelint

macOS menu bar app that watches the webcam and nudges the user when they touch
their face, to build the habit of keeping hands off for healthier skin.
Everything runs locally; no video leaves the machine.

## Commands

```sh
# dev setup (Python 3.12 is required, see Gotchas)
uv venv --python 3.12
uv pip install -e .

python -m tests.test_geometry   # pure-logic tests, no camera needed
facelint                        # run the app (or: python -m facelint)

# regenerate icons after editing the generator
python -m facelint.resources.make_icons

# build a release tarball
uv build --sdist                # -> dist/facelint-<v>.tar.gz
```

There is no separate lint/format config; match the surrounding style (type
hints, module docstrings, `from __future__ import annotations`).

## Tech stack

- `rumps` for the menu bar (pulls in pyobjc / AppKit).
- MediaPipe **Tasks API** (`FaceDetector` + `HandLandmarker`) for detection.
- OpenCV (`opencv-contrib-python`, comes via MediaPipe) for camera capture.
- Pillow + AppKit `NSWindow` for the live preview window.
- macOS `afplay` (sound) and `say` (voice) for the cue. No extra audio deps.
- Idle detection via `ioreg` (no Quartz dependency).

## Module map

- `facelint/app.py` - `rumps.App` subclass. Owns the menu, state icons,
  two `rumps.Timer`s (UI refresh + preview refresh), and the preview window.
  All UI/AppKit work happens here on the main thread.
- `facelint/detector.py` - `FaceTouchDetector`. Runs the camera + MediaPipe
  loop on a background thread. Also holds the pure geometry helpers
  (`BBox`, `touch_region`, `hands_touch_face`, `draw_overlays`) which have no
  camera/MediaPipe dependency and are unit-tested.
- `facelint/config.py` - `Config`, a thread-safe JSON store at
  `~/Library/Application Support/facelint/config.json`, plus daily stats.
- `facelint/models.py` - downloads + caches the two MediaPipe `.task`/`.tflite`
  model files on first run (the arm64 wheel ships no models).
- `facelint/preview.py` - `render_dashboard()` (Pillow composite) and
  `PreviewWindow` (AppKit window).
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

- The `rumps` run loop owns the main thread. Never touch AppKit (icon, menu,
  notifications, the preview window) off the main thread.
- The detector runs one background thread. It publishes plain state through a
  lock (`_State`) and exposes thread-safe properties.
- `app.update_ui` (every 0.2s) reads detector state and updates icon/menu, and
  pulls one-shot alerts via `detector.consume_alert()` so the notification fires
  on the main thread.
- The detector plays the sound/voice cue itself (subprocess, thread-safe) for
  low latency; only the desktop notification is deferred to the main thread.
- `_stop.wait(...)` is used for pacing so shutdown is immediate.

## Preview window

Optional calibration view (menu: "Show camera preview"). The detector annotates
the frame (`draw_overlays`: face box, translucent touch zone, hand skeletons)
only while `_preview` is set, and stores the latest frame. `app.update_preview`
composites the premium dashboard with Pillow (`render_dashboard`: header, camera
card, status pill, stat chips), converts to `NSImage`, and shows it in
`PreviewWindow`. Opening the preview forces the camera on (overrides
pause/idle); closing it (red button) is detected via `isVisible()` and turns
preview mode back off. The preview is heavier (about 26% CPU); it is a tool, not
a default.

## Config schema (`config.json`)

`monitoring` (bool), `sensitivity` (low|medium|high), `hold_seconds`,
`nudge_interval_seconds`, `ignore_chin` (bool), `pause_when_idle` (bool),
`idle_timeout_seconds` (0 = never), `cue` (sound|voice|both), `sound` (path),
`camera_index`, and `stats` {date, today, total}. Defaults live in
`config.py:DEFAULTS`; unknown keys are ignored on load and the file is written on
first run.

## Gotchas (read before debugging)

- **Python 3.12 only.** The machine default may be 3.13/3.14. MediaPipe ships
  wheels for 3.9 to 3.12; pin 3.12 via `uv` or `python@3.12`.
- **The arm64 MediaPipe wheel is Tasks-only.** `mediapipe.solutions` and
  `mediapipe.python` do not exist. Use `mediapipe.tasks.python.vision`. Models
  are not bundled, hence `models.py` downloads them.
- **Camera from a background thread needs** `OPENCV_AVFOUNDATION_SKIP_AUTH=1`
  (set at import time in `detector.py`). Without it OpenCV tries to request
  camera auth from a non-main thread and fails ("can not spin main run loop").
  macOS TCC still shows the normal permission prompt.
- VIDEO running mode needs **strictly increasing timestamps**; we derive ms from
  `time.monotonic()` and clamp with `max(prev+1, ...)`.
- `FaceDetector` returns the bounding box in **pixels**; normalize by frame size.
  Hand landmarks are already normalized.
- MediaPipe prints chatty native logs and a harmless "clearcut" upload error;
  `GLOG_minloglevel` is set to quiet most of it.
- rumps sizes icons to 20pt, so ship 40px PNGs for crisp Retina. Template icons
  must be black-on-transparent; the alert icon is non-template (colored).

## Packaging and release

Installed as an isolated `python@3.12` virtualenv via Homebrew. The formula does
`pip install` of the package (deps resolve from PyPI) rather than vendoring the
large MediaPipe tree as brew resources.

- Public repo: `chandansgowda/facelint`.
- Tap: `chandansgowda/homebrew-tap` (install: `brew tap chandansgowda/tap &&
  brew install facelint`). The formula lives there and is mirrored in
  `Formula/facelint.rb` for reference; keep both identical.

Release steps when cutting a new version:

1. Bump `version` in `pyproject.toml` and `__version__` in `facelint/__init__.py`.
2. `uv build --sdist` and note `shasum -a 256 dist/facelint-<v>.tar.gz`.
3. `gh release create v<v> dist/facelint-<v>.tar.gz` on `chandansgowda/facelint`.
4. Update `url` + `sha256` in both formula copies (repo + tap) and push the tap.
5. Verify: `brew update && brew install chandansgowda/tap/facelint`.

## Conventions

- README and user-facing text: professional, concise, no emojis, no em-dashes.
- Keep detection geometry pure and unit-tested; keep AppKit on the main thread.
- Prefer config + adaptive behavior over hard-coded constants when user-facing.
