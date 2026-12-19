import json

import pytest

from alfred.cli.commands import handle_command
from alfred.exceptions import AlfredError
from alfred.presence.owner import (ALWAYS_ALLOWED, MODEL_URLS, NO_FACE, OWNER, OWNER_WITH_OTHERS, STRANGER,
                                   Face, ModelStore, OwnerGuard, cosine)

ME = [1.0, 0.0, 0.0, 0.0]
YOU = [0.0, 1.0, 0.0, 0.0]


class Camera:
    """frames() returns tokens; the fake backend turns a token into faces."""
    def __init__(self, *scenes):
        self.scenes, self.opened = list(scenes), 0

    def frames(self, count=3, gap=0.25):
        self.opened += 1
        scene = self.scenes[min(self.opened - 1, len(self.scenes) - 1)]
        if isinstance(scene, Exception):
            raise scene
        return [scene] * count


class Backend:
    def faces(self, frame):
        return [Face(list(v), 0.95) for v in frame]


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def guard(tmp_path, *scenes, enrolled=True, **kw):
    clock = Clock()
    tmp_path.mkdir(parents=True, exist_ok=True)
    g = OwnerGuard(tmp_path, backend_factory=Backend, camera=Camera(*scenes), clock=clock, locker=lambda: kw.get("locked", []).append(1) or True, **{k: v for k, v in kw.items() if k != "locked"})
    if enrolled:
        (tmp_path / "owner_face.json").write_text(json.dumps({"embeddings": [ME, [0.98, 0.1, 0, 0], [0.97, 0.0, 0.1, 0]]}))
    return g, clock


def test_cosine():
    assert cosine(ME, ME) == pytest.approx(1.0) and cosine(ME, YOU) == 0.0 and cosine([0, 0], ME) == 0.0


@pytest.mark.parametrize("scene,state", [
    ([ME], OWNER), ([ME, YOU], OWNER_WITH_OTHERS), ([YOU], STRANGER), ([], NO_FACE), ([YOU, YOU], STRANGER),
])
def test_what_the_camera_sees_becomes_a_verdict(tmp_path, scene, state):
    g, _ = guard(tmp_path, scene)
    assert g.verify().state == state


def test_a_face_in_a_single_frame_is_noise(tmp_path):
    class Flicker(Camera):
        def frames(self, count=3, gap=0.25):
            return [[YOU], [], []]
    g, _ = guard(tmp_path)
    g.camera = Flicker()
    assert g.verify().state == NO_FACE


def test_gate_rules(tmp_path):
    g, _ = guard(tmp_path, [YOU])
    assert g.gate("open github") is None                                    # switched off: no effect at all
    g._save(enabled=True)
    assert "do not recognise you" in g.gate("open github")
    assert g.gate("stop") is None and g.gate("help") is None and "vision" in ALWAYS_ALLOWED
    g2, _ = guard(tmp_path / "x", [ME], enrolled=False)
    g2._save(enabled=True)
    assert "No face is enrolled" in g2.gate("open github")                 # fails closed, with a way out


def test_owner_passes_and_the_check_is_cached_briefly(tmp_path):
    g, clock = guard(tmp_path, [ME], [YOU])
    g._save(enabled=True)
    assert g.gate("open github") is None and g.gate("today") is None
    assert g.camera.opened == 1                                               # camera opened once, not per command
    clock.t += 11                                                             # cache expired: someone else sat down
    assert "do not recognise" in g.gate("open github") and g.camera.opened == 2


def test_strict_blocks_when_others_are_in_view_and_relaxed_allows(tmp_path):
    g, clock = guard(tmp_path, [ME, YOU])
    g._save(enabled=True)
    assert "Someone else is in view" in g.gate("today")
    g._save(strict=False)
    clock.t += 11
    assert g.gate("today") is None


def test_stranger_can_lock_windows_and_camera_problems_fail_closed(tmp_path):
    locked = []
    g, clock = guard(tmp_path, [YOU], locked=locked)
    g._save(enabled=True, lock=True)
    assert "I locked the screen" in g.gate("today") and locked == [1]
    g2, _ = guard(tmp_path / "y", AlfredError("camera covered"))
    g2._save(enabled=True)
    out = g2.gate("today")
    assert "cannot check who you are" in out and "delete data/presence.json" in out


def test_changing_the_feature_needs_the_owner(tmp_path):
    g, _ = guard(tmp_path, [YOU])
    g._save(enabled=True)
    assert "do not recognise" in g.turn_off() and g.enabled
    assert "do not recognise" in g.forget() and g.enrolled()
    assert "only they can enroll" in g.enroll()
    g3, _ = guard(tmp_path / "z", [ME])
    g3._save(enabled=True)
    assert "off" in g3.turn_off() and not g3.enabled
    assert "deleted" in g3.forget() and not g3.enrolled()


def test_enrollment_saves_only_numbers_and_needs_one_clear_face(tmp_path):
    g, _ = guard(tmp_path, [ME], enrolled=False)
    assert "no pictures" in g.enroll()
    saved = json.loads((tmp_path / "owner_face.json").read_text())
    assert set(saved) == {"version", "created", "embeddings"} and all(len(e) == 4 for e in saved["embeddings"])
    for scene in ([], [ME, YOU]):
        g2, _ = guard(tmp_path / str(len(scene)), scene, enrolled=False)
        with pytest.raises(AlfredError):
            g2.enroll()


def test_turn_on_needs_enrollment(tmp_path):
    g, _ = guard(tmp_path, [ME], enrolled=False)
    assert "Enroll your face first" in g.turn_on()


# ---------- models ----------
def test_models_are_downloaded_once_fingerprinted_and_tampering_is_caught(tmp_path):
    blob = b"A" * 200_000
    store = ModelStore(tmp_path, fetch=lambda url: blob)
    hashes = store.ensure()
    assert set(hashes) == set(MODEL_URLS) and store.ready()
    name = next(iter(MODEL_URLS))
    assert store.path(name).endswith(name)
    (tmp_path / name).write_bytes(b"B" * 200_000)
    with pytest.raises(AlfredError) as err:
        store.path(name)
    assert "has changed" in str(err.value)


@pytest.mark.parametrize("data", [b"version https://git-lfs.github.com/spec/v1\noid sha256:abc", b"x" * 10])
def test_a_bad_download_is_refused(tmp_path, data):
    with pytest.raises(AlfredError):
        ModelStore(tmp_path, fetch=lambda url: data).ensure()
    assert not any(p.suffix == ".onnx" for p in tmp_path.iterdir())


def test_missing_models_give_a_clear_instruction(tmp_path):
    with pytest.raises(AlfredError) as err:
        ModelStore(tmp_path).path("face_detection_yunet_2023mar.onnx")
    assert "vision setup" in str(err.value)


# ---------- the command and the gate in front of every command ----------
def test_vision_command_and_gate_in_front_of_everything(runtime, tmp_path):
    owner = runtime.registry.get("owner")
    owner.backend_factory, owner.camera = Backend, Camera([ME])
    assert "Enroll your face first" in handle_command(runtime, "vision on")
    assert "no pictures" in handle_command(runtime, "vision enroll")
    assert "only you" in handle_command(runtime, "vision test")
    assert "only act for the person I recognise" in handle_command(runtime, "vision on")
    assert "Face check is ON" in handle_command(runtime, "vision")
    runtime.registry.get("web")._open = lambda url: True
    owner.forget_check()
    assert "Opened github" in handle_command(runtime, "open github")
    owner.camera, owner._last = Camera([YOU]), None                           # a stranger sits down
    assert "do not recognise you" in handle_command(runtime, "open github")
    assert "do not recognise you" in handle_command(runtime, "what did I do today")
    assert "do not recognise" in handle_command(runtime, "vision off") and owner.enabled
    assert "halted" in handle_command(runtime, "stop").lower()                  # stop always works
    owner.camera, owner._last = Camera([ME]), None
    assert "Face check is off" in handle_command(runtime, "vision off")


def test_an_unexpected_error_blocks_instead_of_letting_anyone_in(tmp_path):
    class Boom:
        def faces(self, frame):
            raise ZeroDivisionError("bug")
    g, _ = guard(tmp_path, [ME])
    g.backend_factory = Boom
    g._save(enabled=True)
    assert "the face check failed (ZeroDivisionError)" in g.gate("open github")


def test_real_opencv_loader_reports_missing_and_broken_models_clearly(tmp_path):
    pytest.importorskip("cv2")
    from alfred.presence.owner import OpenCvFaces
    with pytest.raises(AlfredError) as err:
        OpenCvFaces(ModelStore(tmp_path))
    assert "vision setup" in str(err.value)
    for name in MODEL_URLS:
        (tmp_path / name).write_bytes(b"not an onnx model " * 10000)
    with pytest.raises(AlfredError) as err:
        OpenCvFaces(ModelStore(tmp_path))
    assert "could not be loaded" in str(err.value)


def test_quickstart_sets_up_tests_and_switches_on_in_one_go(tmp_path):
    g, _ = guard(tmp_path, [ME], enrolled=False)
    msg = g.quickstart(pause=0)
    assert "set up and ON" in msg and g.enrolled() and g.enabled
    assert "set up and ON" in g.quickstart(pause=0)                          # the owner may redo it
    g.camera = Camera([YOU])                                                 # but someone else may not take over
    again = g.quickstart(pause=0)
    assert "already set up" in again and "do not recognise" in again


def test_quickstart_does_not_switch_on_when_it_cannot_recognise_you_afterwards(tmp_path):
    class Changing(Camera):
        def frames(self, count=3, gap=0.25):
            self.opened += 1
            scene = [ME] if self.opened <= 3 else [YOU]                     # enrolment sees the owner, the test sees someone else
            return [scene] * count
    g, _ = guard(tmp_path, enrolled=False)
    g.camera = Changing()
    msg = g.quickstart(pause=0)
    assert "not on yet" in msg and not g.enabled and g.enrolled()
