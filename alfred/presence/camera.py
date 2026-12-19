"""Finding a camera that gives a real picture.

Laptops often list more than one camera: the normal one, and an infrared one used by Windows Hello. The infrared one
(or the wrong video mode) shows up as grey or as static. So instead of trusting index 0, try the cameras and pick the
first that gives a natural, colour picture. ALFRED_CAMERA=<n> and ALFRED_CAMERA_BACKEND=msmf|dshow force a choice.
"""
from __future__ import annotations

import os
import sys

from alfred.exceptions import AlfredError

NOISE_LIMIT = 40.0       # random static averages ~85 between neighbouring pixels; a real picture is usually under 15


def noise_level(frame) -> float:
    import numpy as np
    gray = frame.astype("float32")
    if gray.ndim == 3:
        gray = gray.mean(axis=2)
    return float(np.abs(np.diff(gray, axis=1)).mean())


def is_grayscale(frame) -> bool:
    import numpy as np
    if frame.ndim < 3 or frame.shape[2] < 3:
        return True
    f = frame.astype("float32")
    return float(np.abs(f[..., 0] - f[..., 1]).mean() + np.abs(f[..., 1] - f[..., 2]).mean()) < 1.5


def _backends(cv2):
    forced = os.environ.get("ALFRED_CAMERA_BACKEND", "").strip().lower()
    table = [("msmf", getattr(cv2, "CAP_MSMF", None)), ("dshow", getattr(cv2, "CAP_DSHOW", None))]
    if sys.platform != "win32":
        return [("default", None)]
    if forced:
        return [(n, c) for n, c in table if n == forced] or [("default", None)]
    return [(n, c) for n, c in table if c is not None]


def open_camera(cv2, settle: int = 6):
    """Returns (capture, description). Raises AlfredError, with what was tried, if no camera gave a usable picture."""
    forced = os.environ.get("ALFRED_CAMERA", "").strip()
    indexes = [int(forced)] if forced.isdigit() else [0, 1, 2]
    tried: list[str] = []
    fallback = None
    for idx in indexes:
        for name, api in _backends(cv2):
            cap = cv2.VideoCapture(idx) if api is None else cv2.VideoCapture(idx, api)
            if not cap.isOpened():
                cap.release()
                tried.append(f"camera {idx} ({name}): would not open")
                continue
            try:
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            except Exception:
                pass
            frame = None
            for _ in range(settle):
                ok, got = cap.read()
                frame = got if ok else frame
            if frame is None:
                cap.release()
                tried.append(f"camera {idx} ({name}): no picture")
                continue
            if noise_level(frame) > NOISE_LIMIT:
                cap.release()
                tried.append(f"camera {idx} ({name}): static")
                continue
            if is_grayscale(frame) and not forced.isdigit():
                if fallback is None:
                    fallback = (cap, f"camera {idx} ({name}, grey: probably the infrared one)")
                else:
                    cap.release()
                tried.append(f"camera {idx} ({name}): grey, probably infrared")
                continue
            if fallback is not None:
                fallback[0].release()
            return cap, f"camera {idx} ({name})"
    if fallback is not None:
        return fallback
    raise AlfredError("I could not get a usable picture from any camera (" + "; ".join(tried or ["none found"]) + "). "
                      "Check it is not covered or used by another app and that Windows allows camera access. "
                      "You can force one: set ALFRED_CAMERA=1 (and ALFRED_CAMERA_BACKEND=msmf or dshow).")
