"""Detection diagnostics: find out *why* a touch was or was not flagged.

Run ``python -m facelint.diagnose`` and sit in front of the camera. For every
frame it prints the whole decision chain, so a miss can be attributed to a
specific stage instead of guessed at:

    face   was a face detected, and with what confidence
    mem    whether we are running on remembered face geometry
    hands  how many hands the landmarker returned
    zone   the active touch region after margin + chin clipping
    near   the closest selected landmark to that region (0.00 = inside)

The last column is the important one: if ``hands`` is 0 the hand model is the
problem, if ``near`` never reaches 0 the region or the sensitivity is, and if
``face`` is mostly ``no`` the face model is.
"""

from __future__ import annotations

import argparse
import time
from typing import Optional

from facelint import osadapter
from facelint.config import Config
from facelint.detector import (
    FACE_MEMORY_SECONDS,
    PROCESS_WIDTH,
    SENSITIVITY_PROFILES,
    _CHIN_FALLBACK_FRACTION,
    BBox,
    touch_region,
)

osadapter.prepare_camera_env()


def _distance_to(region: Optional[BBox], px: float, py: float) -> float:
    """0.0 when the point is inside the region, else the gap to its edge."""
    if region is None:
        return float("inf")
    dx = max(region.x - px, 0.0, px - (region.x + region.w))
    dy = max(region.y - py, 0.0, py - (region.y + region.h))
    return (dx * dx + dy * dy) ** 0.5


def main() -> None:
    ap = argparse.ArgumentParser(description="facelint detection diagnostics")
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--fps", type=float, default=6.0)
    ap.add_argument("--sensitivity", default=None, help="override: low|medium|high")
    ap.add_argument("--face-confidence", type=float, default=None)
    ap.add_argument("--no-chin", action="store_true", help="disable chin exclusion")
    args = ap.parse_args()

    import cv2
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision

    from facelint.models import ensure_models

    cfg = Config()
    sensitivity = args.sensitivity or str(cfg.get("sensitivity"))
    ignore_chin = False if args.no_chin else bool(cfg.get("ignore_chin"))
    face_conf = args.face_confidence
    if face_conf is None:
        face_conf = float(cfg.get("face_confidence") or 0.3)
    margin, indices = SENSITIVITY_PROFILES[sensitivity]

    print(f"backend={osadapter.NAME} sensitivity={sensitivity} margin={margin:+.2f} "
          f"points={len(tuple(indices))} ignore_chin={ignore_chin} face_conf={face_conf}")

    models = ensure_models()
    face_opts = vision.FaceDetectorOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(models["face"])),
        running_mode=vision.RunningMode.VIDEO,
        min_detection_confidence=face_conf,
    )
    hand_opts = vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(models["hand"])),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=2,
        min_hand_detection_confidence=0.6,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )

    backend = osadapter.camera_backend(cv2)
    cap = cv2.VideoCapture(0, backend) if backend else cv2.VideoCapture(0)
    if not cap.isOpened():
        raise SystemExit("could not open the camera")

    stats = {"frames": 0, "face": 0, "mem": 0, "hands": 0, "touch": 0}
    last_face: Optional[BBox] = None
    last_mouth: Optional[float] = None
    last_face_time = 0.0
    ts_ms = 0
    deadline = time.monotonic() + args.seconds

    print(f"{'t':>5} {'face':>5} {'conf':>5} {'mem':>4} {'hands':>5} "
          f"{'zone(y0-y1)':>12} {'near':>6}  touch")
    try:
        with vision.FaceDetector.create_from_options(face_opts) as fd, \
             vision.HandLandmarker.create_from_options(hand_opts) as hd:
            start = time.monotonic()
            while time.monotonic() < deadline:
                loop = time.monotonic()
                ok, frame = cap.read()
                if not ok or frame is None:
                    continue
                now = time.monotonic()
                ts_ms = max(ts_ms + 1, int(now * 1000))

                fh, fw = frame.shape[:2]
                if fw > PROCESS_WIDTH:
                    frame = cv2.resize(frame, (PROCESS_WIDTH, int(round(fh * PROCESS_WIDTH / fw))))
                frame = cv2.flip(frame, 1)
                h, w = frame.shape[:2]
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

                res = fd.detect_for_video(image, ts_ms)
                face_now = None
                mouth_y = None
                conf = 0.0
                if res.detections:
                    det = res.detections[0]
                    bb = det.bounding_box
                    face_now = BBox(bb.origin_x / w, bb.origin_y / h, bb.width / w, bb.height / h)
                    if det.categories:
                        conf = float(det.categories[0].score or 0.0)
                    kp = getattr(det, "keypoints", None)
                    if kp and len(kp) > 3:
                        mouth_y = kp[3].y
                    last_face, last_mouth, last_face_time = face_now, mouth_y, now

                face_for_test, mouth_for_test = face_now, mouth_y
                on_memory = False
                if face_for_test is None and last_face is not None and (now - last_face_time) <= FACE_MEMORY_SECONDS:
                    face_for_test, mouth_for_test = last_face, last_mouth
                    on_memory = True

                hands_pts = []
                if face_for_test is not None:
                    hres = hd.detect_for_video(image, ts_ms)
                    hands_pts = [[(lm.x, lm.y) for lm in hand] for hand in hres.hand_landmarks]

                bottom = None
                if face_for_test is not None and ignore_chin:
                    bottom = (mouth_for_test if mouth_for_test is not None
                              else face_for_test.y + face_for_test.h * _CHIN_FALLBACK_FRACTION)

                region = touch_region(face_for_test, margin, bottom)
                near = float("inf")
                for hand in hands_pts:
                    for i in indices:
                        if i < len(hand):
                            near = min(near, _distance_to(region, *hand[i]))
                touching = near == 0.0

                stats["frames"] += 1
                stats["face"] += face_now is not None
                stats["mem"] += on_memory
                stats["hands"] += bool(hands_pts)
                stats["touch"] += touching

                zone = f"{region.y:.2f}-{region.y + region.h:.2f}" if region else "none"
                print(f"{now - start:5.1f} {'yes' if face_now else 'no':>5} {conf:5.2f} "
                      f"{'yes' if on_memory else '-':>4} {len(hands_pts):5d} {zone:>12} "
                      f"{'-' if near == float('inf') else format(near, '.3f'):>6}  "
                      f"{'TOUCH' if touching else ''}")

                wait = (1.0 / args.fps) - (time.monotonic() - loop)
                if wait > 0:
                    time.sleep(wait)
    finally:
        cap.release()

    f = max(stats["frames"], 1)
    print(f"\nframes={stats['frames']}  face={stats['face']} ({100*stats['face']/f:.0f}%)  "
          f"on_memory={stats['mem']}  frames_with_hands={stats['hands']}  touch_frames={stats['touch']}")
    if stats["face"] / f < 0.7:
        print("-> face detection is the bottleneck; try --face-confidence 0.3")
    elif stats["hands"] == 0:
        print("-> the face is found but no hands; get your hand fully in frame")
    elif stats["touch"] == 0 and stats["hands"] > 0:
        print("-> hands seen but never inside the zone; try --sensitivity high or --no-chin")


if __name__ == "__main__":
    main()
