import numpy as np
import pytest

from alfred.cli.commands import handle_command
from alfred.companion.session import SharedCamera
from alfred.exceptions import AlfredError
from alfred.presence.camera import is_grayscale, noise_level, open_camera
from alfred.presence.owner import NO_FACE, OWNER, STRANGER, Verdict

RNG = np.random.default_rng(1)
STATIC = RNG.integers(0, 255, (48, 64, 3), dtype=np.uint8)
GOOD = np.dstack([np.tile(np.linspace(20, 200, 64), (48, 1))] * 3).astype(np.uint8)
GOOD[..., 1] = (GOOD[..., 1] * 0.7).astype(np.uint8)            # a coloured, smooth picture
GREY = np.dstack([np.tile(np.linspace(20, 200, 64), (48, 1))] * 3).astype(np.uint8)


class FakeCap:
    def __init__(self, frame, opens=True):
        self.frame, self.opens, self.released = frame, opens, False

    def isOpened(self):
        return self.opens

    def set(self, *a):
        return True

    def read(self):
        return (self.frame is not None), self.frame

    def release(self):
        self.released = True


class FakeCv2:
    CAP_PROP_FOURCC, CAP_PROP_FRAME_WIDTH, CAP_PROP_FRAME_HEIGHT, CAP_MSMF, CAP_DSHOW = 6, 3, 4, 1400, 700

    class VideoWriter:
        @staticmethod
        def fourcc(*a):
            return 0

    VideoWriter_fourcc = VideoWriter.fourcc

    def __init__(self, cameras):
        self.cameras, self.made = cameras, []

    def VideoCapture(self, idx, api=None):                      # noqa: N802 (mirrors cv2)
        cap = self.cameras.get(idx, FakeCap(None, opens=False))
        self.made.append((idx, cap))
        return cap


@pytest.fixture(autouse=True)
def plain_env(monkeypatch):
    monkeypatch.delenv("ALFRED_CAMERA", raising=False)
    monkeypatch.delenv("ALFRED_CAMERA_BACKEND", raising=False)


def test_static_is_told_apart_from_a_real_picture_and_grey_from_colour():
    assert noise_level(STATIC) > 40 > noise_level(GOOD)
    assert is_grayscale(GREY) and not is_grayscale(GOOD)


def test_it_skips_static_and_the_infrared_camera_and_takes_the_colour_one():
    cv2 = FakeCv2({0: FakeCap(STATIC), 1: FakeCap(GREY), 2: FakeCap(GOOD)})
    cap, what = open_camera(cv2)
    assert cap is cv2.cameras[2] and "camera 2" in what
    assert cv2.cameras[0].released and cv2.cameras[1].released and not cap.released


def test_the_grey_camera_is_used_only_when_nothing_better_exists():
    cv2 = FakeCv2({0: FakeCap(GREY)})
    cap, what = open_camera(cv2)
    assert cap is cv2.cameras[0] and "infrared" in what


def test_when_nothing_works_the_reason_and_the_way_out_are_given():
    with pytest.raises(AlfredError, match="ALFRED_CAMERA=1") as err:
        open_camera(FakeCv2({0: FakeCap(STATIC)}))
    assert "static" in str(err.value) and "would not open" in str(err.value)


def test_a_forced_camera_is_used_as_is(monkeypatch):
    monkeypatch.setenv("ALFRED_CAMERA", "1")
    cv2 = FakeCv2({0: FakeCap(GOOD), 1: FakeCap(GREY)})
    cap, what = open_camera(cv2)
    assert cap is cv2.cameras[1]


class Owner:
    def __init__(self, camera, enabled=True, state=OWNER):
        self.camera, self.enabled, self.state = camera, enabled, state

    def verify(self, fresh=False):
        return Verdict(self.state, "no face enrolled")

    def gate(self, raw):
        return None


def test_can_you_see_me_is_answered_from_real_state_never_by_the_model(runtime):
    owner = Owner(None)
    runtime.registry.register("owner", owner)
    runtime.registry.get("assistant").llm = None                # would crash if the model were asked
    assert "camera is off" in handle_command(runtime, "can you see me?")
    owner.camera = SharedCamera()
    owner.enabled = False
    out = handle_command(runtime, "Alfred, can you see me")
    assert "face check is off" in out and "vision enroll" in out
    owner.enabled = True
    assert handle_command(runtime, "can you see me") == "Yes, I can see you and I recognise you."
    owner.state = NO_FACE
    assert "cannot find a face" in handle_command(runtime, "do you see me")
    owner.state = STRANGER
    assert "do not recognise" in handle_command(runtime, "am i visible?")
    assert "microphone is on" in handle_command(runtime, "can you hear me")
