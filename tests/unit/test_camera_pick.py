import pytest

np = pytest.importorskip("numpy")

from alfred.exceptions import AlfredError  # noqa: E402
from alfred.presence.camera import is_grayscale, noise_level, open_camera  # noqa: E402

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
