"""Alfred only takes orders from you.

How it works: when you give Alfred a command and this is switched on, it briefly opens the camera, looks for
faces, and compares them with the face template you enrolled. The camera is NOT watching continuously, no
picture is ever saved, and only a short list of numbers (the template) is stored on this laptop. Other people's
faces are counted and thrown away, never stored.

Honest limits, please read:
  * This protects ALFRED. It is not Windows sign-in security. A plain webcam can be fooled by a photo or video
    of you, because it cannot tell a flat picture from a real face. For real protection of the laptop itself, turn
    on Windows Hello Face (needs an infrared camera) or a PIN in Windows Settings.
  * What Alfred CAN do on top: lock Windows when it sees a stranger ('vision lock on').
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from alfred.exceptions import AlfredError

OWNER, OWNER_WITH_OTHERS, STRANGER, NO_FACE, UNAVAILABLE = "owner", "owner_with_others", "stranger", "no_face", "unavailable"
ALWAYS_ALLOWED = {"stop", "exit", "quit", "help", "vision"}      # stop must always work; 'vision' checks for itself

MODEL_URLS = {
    "face_detection_yunet_2023mar.onnx":
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "face_recognition_sface_2021dec.onnx":
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
}


@dataclass(frozen=True)
class Face:
    embedding: list[float]
    score: float = 1.0


@dataclass(frozen=True)
class Verdict:
    state: str
    detail: str = ""
    at: float = 0.0


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def lock_workstation() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes
    return bool(ctypes.windll.user32.LockWorkStation())          # type: ignore[attr-defined]


# ---- models: downloaded once from the official OpenCV model zoo, then checked against their own fingerprint ----
class ModelStore:
    def __init__(self, directory: Path, fetch: Callable[[str], bytes] | None = None) -> None:
        self.dir, self._fetch = Path(directory), fetch or self._download

    @staticmethod
    def _download(url: str) -> bytes:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "alfred"}), timeout=60) as r:
            return r.read(60_000_000)

    @property
    def manifest(self) -> Path:
        return self.dir / "manifest.json"

    def _known(self) -> dict:
        try:
            return json.loads(self.manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def ready(self) -> bool:
        return all((self.dir / n).is_file() for n in MODEL_URLS)

    def ensure(self) -> dict[str, str]:
        """Download what is missing. Returns name -> sha256 so you can compare with the OpenCV zoo page."""
        self.dir.mkdir(parents=True, exist_ok=True)
        known = self._known()
        for name, url in MODEL_URLS.items():
            path = self.dir / name
            if not path.is_file():
                data = self._fetch(url)
                if len(data) < 100_000 or data.startswith(b"version https://git-lfs"):
                    raise AlfredError(f"The download of {name} was not a model file (got {len(data)} bytes).")
                path.write_bytes(data)
                known[name] = hashlib.sha256(data).hexdigest()
        self.manifest.write_text(json.dumps(known, indent=1), encoding="utf-8")
        return known

    def path(self, name: str) -> str:
        path = self.dir / name
        if not path.is_file():
            raise AlfredError("The face models are not downloaded yet. Say: vision setup")
        recorded = self._known().get(name)
        if recorded and hashlib.sha256(path.read_bytes()).hexdigest() != recorded:
            raise AlfredError(f"{name} has changed since it was downloaded, so I will not use it. "
                              "Delete the file and run 'vision setup' again.")
        return str(path)


# ---- the real camera and face model (OpenCV). Everything above and below this can be tested without them ----
class OpenCvFaces:
    def __init__(self, models: ModelStore) -> None:
        try:
            import cv2
        except ImportError:
            raise AlfredError("Face recognition needs OpenCV. In Command Prompt run:  pip install opencv-python numpy") from None
        self.cv2 = cv2
        detector = getattr(cv2.FaceDetectorYN, "create", None) or cv2.FaceDetectorYN_create
        recognizer = getattr(cv2.FaceRecognizerSF, "create", None) or cv2.FaceRecognizerSF_create
        det_path, rec_path = models.path("face_detection_yunet_2023mar.onnx"), models.path("face_recognition_sface_2021dec.onnx")
        try:
            self.detector = detector(det_path, "", (320, 320), 0.85, 0.3, 5000)
            self.recognizer = recognizer(rec_path, "")
        except Exception as exc:
            raise AlfredError(f"The face models could not be loaded ({type(exc).__name__}). "
                              "Delete data/models and run 'vision setup' again.") from None

    def faces(self, frame) -> list[Face]:
        height, width = frame.shape[:2]
        self.detector.setInputSize((width, height))
        _, rows = self.detector.detect(frame)
        found = []
        for row in (rows if rows is not None else []):
            feature = self.recognizer.feature(self.recognizer.alignCrop(frame, row))
            found.append(Face([float(x) for x in feature.flatten()], float(row[-1])))
        return found


class WebCamera:
    """Opens the camera only for the moment of a check, reads a few frames, and closes it again."""

    def __init__(self, index: int | None = None) -> None:
        self.index = int(os.environ.get("ALFRED_CAMERA", "0")) if index is None else index

    def frames(self, count: int = 3, gap: float = 0.25):
        try:
            import cv2
        except ImportError:
            raise AlfredError("The camera needs OpenCV:  pip install opencv-python numpy") from None
        from alfred.presence.camera import open_camera
        cap, _ = open_camera(cv2)
        try:
            for _ in range(5):                         # let the exposure settle
                cap.read()
            out = []
            for i in range(count):
                ok, frame = cap.read()
                if ok:
                    out.append(frame)
                if i < count - 1:
                    time.sleep(gap)
            return out
        finally:
            cap.release()


@dataclass
class OwnerGuard:
    data_dir: Path
    backend_factory: Callable[[], object] | None = None      # builds the face model lazily (so tests inject fakes)
    camera: object = None
    clock: Callable[[], float] = time.time
    locker: Callable[[], bool] = lock_workstation
    threshold: float = 0.363                                  # OpenCV's recommended cosine threshold for SFace
    ttl: float = 10.0                                         # re-check at most this often
    _backend: object = field(default=None, repr=False)
    _last: Verdict | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.camera = self.camera or WebCamera()
        self.models = ModelStore(self.data_dir / "models")
        self.threshold = float(os.environ.get("ALFRED_FACE_THRESHOLD", self.threshold))

    # ---- settings kept on disk ---------------------------------------------
    @property
    def _flag(self) -> Path:
        return self.data_dir / "presence.json"

    @property
    def _template(self) -> Path:
        return self.data_dir / "owner_face.json"

    def settings(self) -> dict:
        try:
            return {"enabled": False, "lock": False, "strict": True, **json.loads(self._flag.read_text(encoding="utf-8"))}
        except (OSError, ValueError):
            return {"enabled": False, "lock": False, "strict": True}

    def _save(self, **changes) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._flag.write_text(json.dumps({**self.settings(), **changes}), encoding="utf-8")

    @property
    def enabled(self) -> bool:
        return bool(self.settings()["enabled"])

    def enrolled(self) -> bool:
        return self._template.is_file()

    def _templates(self) -> list[list[float]]:
        try:
            return json.loads(self._template.read_text(encoding="utf-8"))["embeddings"]
        except (OSError, ValueError, KeyError):
            return []

    # ---- looking -----------------------------------------------------------
    def _faces_per_frame(self) -> list[list[Face]]:
        if self._backend is None:
            self._backend = self.backend_factory() if self.backend_factory else OpenCvFaces(self.models)
        return [self._backend.faces(frame) for frame in self.camera.frames()]

    def _similarity(self, face: Face, templates: list[list[float]]) -> float:
        best = sorted((cosine(face.embedding, t) for t in templates), reverse=True)[:3]
        return sum(best) / len(best) if best else 0.0

    def verify(self, fresh: bool = False) -> Verdict:
        now = self.clock()
        if not fresh and self._last and now - self._last.at < self.ttl:
            return self._last
        templates = self._templates()
        if not templates:
            return self._remember(Verdict(UNAVAILABLE, "No face is enrolled yet. Say: vision enroll", now))
        try:
            frames = self._faces_per_frame()
        except AlfredError as exc:
            return self._remember(Verdict(UNAVAILABLE, str(exc), now))
        except Exception as exc:                               # anything unexpected must block, never let someone through
            return self._remember(Verdict(UNAVAILABLE, f"the face check failed ({type(exc).__name__})", now))
        owner_frames = other_frames = face_frames = 0
        for faces in frames:
            if faces:
                face_frames += 1
            sims = [self._similarity(f, templates) for f in faces]
            owner_frames += any(s >= self.threshold for s in sims)
            other_frames += any(s < self.threshold for s in sims)
        need = 2 if len(frames) >= 2 else 1                    # a face that shows up in one frame only is noise
        if owner_frames >= need:
            state = OWNER_WITH_OTHERS if other_frames >= need else OWNER
        elif face_frames >= need:
            state = STRANGER
        else:
            state = NO_FACE
        return self._remember(Verdict(state, "", now))

    def _remember(self, verdict: Verdict) -> Verdict:
        self._last = verdict
        return verdict

    def forget_check(self) -> None:
        self._last = None

    # ---- the rule ------------------------------------------------------------
    def permits(self, verdict: Verdict) -> bool:
        return verdict.state == OWNER or (verdict.state == OWNER_WITH_OTHERS and not self.settings()["strict"])

    def refusal(self, verdict: Verdict) -> str:
        if verdict.state == STRANGER:
            locked = self.settings()["lock"] and self.locker()
            return "I only take orders from my owner, and I do not recognise you." + (" I locked the screen." if locked else "")
        if verdict.state == OWNER_WITH_OTHERS:
            return "Someone else is in view, so I will not act. (Strict mode: 'vision relaxed' lets me act with others in view.)"
        if verdict.state == NO_FACE:
            return "I cannot see you, so I will not act. Face the camera, or say 'stop' any time."
        return f"I cannot check who you are: {verdict.detail} (If you are stuck, delete data/presence.json to switch this off.)"

    def gate(self, raw: str) -> str | None:
        """None = go ahead. Otherwise the text to show instead of running the command."""
        if not self.enabled:
            return None
        if raw.strip().split(" ")[0].lower() in ALWAYS_ALLOWED:
            return None
        verdict = self.verify()
        return None if self.permits(verdict) else self.refusal(verdict)

    # ---- enrolling and switching ---------------------------------------------
    def require_owner(self) -> str | None:
        """For changes to this very feature: if a face is enrolled, only that face may change it."""
        if not self.enrolled():
            return None
        verdict = self.verify(fresh=True)
        return None if verdict.state == OWNER else self.refusal(verdict)

    def enroll(self, samples: int = 6, pause: float = 0.0) -> str:
        blocked = self.require_owner()
        if blocked:
            return "I already know someone, so only they can enroll a new face. " + blocked
        if self._backend is None:
            self._backend = self.backend_factory() if self.backend_factory else OpenCvFaces(self.models)
        taken: list[list[float]] = []
        for burst in range(3):                                  # up to three bursts of frames
            if burst and pause:
                time.sleep(pause)                               # a moment to turn the head a little: better templates
            for faces in [self._backend.faces(f) for f in self.camera.frames(count=samples, gap=0.4)]:
                if len(faces) == 1 and faces[0].score >= 0.9:
                    taken.append(faces[0].embedding)
        if len(taken) < 4:
            raise AlfredError("I need to see exactly one face, clearly, in good light. Try again, alone, facing the camera.")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._template.write_text(json.dumps({"version": 1, "created": self.clock(), "embeddings": taken}), encoding="utf-8")
        self._last = None
        return (f"Enrolled from {len(taken)} frames. Only a list of numbers was saved on this laptop, no pictures. "
                "Say 'vision test', then 'vision on' to make me obey only you.")

    def quickstart(self, pause: float = 1.0) -> str:
        """Everything in one go: get the face models, enrol from the camera, test that it recognises you, switch the check on."""
        blocked = self.require_owner()
        if blocked:
            return "Face recognition is already set up. " + blocked
        if self.backend_factory is None:
            self.models.ensure()
        self.enroll(pause=pause)
        verdict = self.verify(fresh=True)
        if verdict.state != OWNER:
            return ("I saved your face but my test could not recognise you, so the check is not on yet. "
                    "Try again in better light, facing the camera.")
        self._save(enabled=True)
        return "Face recognition is set up and ON. From now on I act only for you."

    def turn_on(self) -> str:
        if not self.enrolled():
            return "Enroll your face first: vision enroll"
        if self.backend_factory is None and not self.models.ready():
            return "Download the face models first: vision setup"
        self._save(enabled=True)
        return "Now I only act for the person I recognise. Say 'vision off' (I must see you) to switch it off."

    def turn_off(self) -> str:
        blocked = self.require_owner()
        if blocked:
            return blocked
        self._save(enabled=False)
        return "Face check is off."

    def forget(self) -> str:
        blocked = self.require_owner()
        if blocked:
            return blocked
        self._template.unlink(missing_ok=True)
        self._save(enabled=False)
        self._last = None
        return "Your face template is deleted and the face check is off."
