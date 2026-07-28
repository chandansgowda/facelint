"""facelint entry point.

Picks the tray shell that matches the platform. The two shells own their own
event loop and UI toolkit but share the detector, the config store, the
dashboard renderer and the strings in :mod:`facelint.uitext`.
"""

from __future__ import annotations

import sys

from facelint import osadapter


def main() -> None:
    if osadapter.IS_MACOS:
        from facelint.app_macos import main as run
    elif osadapter.IS_WINDOWS:
        from facelint.app_windows import main as run
    else:
        sys.exit(
            "facelint's tray app supports macOS and Windows only "
            f"(detected: {sys.platform})."
        )
    run()


if __name__ == "__main__":
    main()
