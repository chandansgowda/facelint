# facelint

A menu bar and system tray app that watches your webcam and nudges you when you touch your face, helping you break the habit for healthier skin.

Everything runs locally. No video ever leaves your machine.

![platform](https://img.shields.io/badge/platform-macOS%20%7C%20Windows-black)
![python](https://img.shields.io/badge/python-3.9%20to%203.13-blue)
![license](https://img.shields.io/badge/license-MIT-lightgrey)

## Install

macOS, via Homebrew:

```sh
brew tap chandansgowda/tap
brew install facelint
facelint
```

Windows, or any platform with Python 3.9 to 3.13:

```sh
pip install facelint
facelint
```

On first launch the app asks for camera access. On macOS, approve it under System Settings > Privacy and Security > Camera, then relaunch. On Windows, allow camera access for desktop apps under Settings > Privacy and security > Camera.

## Features

- Real time face and hand tracking with MediaPipe.
- Configurable sensitivity, hold time, and minimum time between nudges.
- Ignores the chin and beard area, so resting your chin or stroking your beard while thinking does not raise a false alert. Detection is shape based, not colour based, so it works for any skin or beard colour.
- Sound and optional spoken cues, plus a desktop notification and a daily counter.
- Live preview window with on screen detection overlays for the face box, hand skeletons, and the active touch zone.
- Turns the camera off, including the indicator light, when you pause or step away from the keyboard.
- Light on resources: the capture loop idles at a few frames per second and speeds up only when a hand is in frame.

## Usage

Click the menu bar icon on macOS, or the tray icon on Windows, to open the menu.

| Section | Options |
| --- | --- |
| Top | Show camera preview, Pause or resume monitoring |
| Detection | Sensitivity, Hold time, Ignore chin and beard area |
| Alerts | Time between nudges, Alert cue (sound, voice, or both) |
| Privacy and power | Turn the camera off after a chosen period of inactivity |

Settings and your daily count are stored in:

- macOS: `~/Library/Application Support/facelint/config.json`
- Windows: `%APPDATA%\facelint\config.json`

## How it works

MediaPipe locates your face and hands in each frame. A touch is flagged when a hand stays inside the face region for longer than the hold time. Sensitivity adjusts that region: Low requires a clear touch, High also reacts to hands near the edge. The chin and beard zone below the mouth can be excluded to avoid common thinking poses.

To stay light, the capture loop runs at a few frames per second while idle, speeds up only when a hand is in frame, skips the hand model when no face is present, and releases the camera when you pause or step away.

The detection core, the geometry, and the preview dashboard are shared across platforms. Only the tray shell and a handful of OS calls (config location, idle timer, alert cue, preview window) differ, and those live behind `facelint/osadapter`.

## Privacy

facelint never records, stores, or transmits anything. Frames are processed in memory and discarded immediately. The only network access is a one time download of the MediaPipe model files, about 8 MB, into the `models` folder next to your config file on first run.

## Development

```sh
git clone https://github.com/chandansgowda/facelint
cd facelint
uv venv
uv pip install -e .
python -m pytest tests/     # pure logic tests, no camera needed
facelint
```

MediaPipe 1.0.0 publishes platform wheels for macOS arm64, Windows x64 and arm64, and Linux. Its classifiers advertise Python 3.9 to 3.12, but the wheels are built as `py3-none` and work on 3.13; facelint allows up to 3.13. If you hit a MediaPipe issue on 3.13, pin 3.12 with `uv venv --python 3.12`.

The tray shell is macOS and Windows only. On Linux the detection modules and the tests import and run, but `facelint` itself exits with a message.

## License

MIT. See [LICENSE](LICENSE).
