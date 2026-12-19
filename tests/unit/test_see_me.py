from alfred.cli.commands import handle_command
from alfred.companion.session import SharedCamera
from alfred.presence.owner import NO_FACE, OWNER, STRANGER, Verdict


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
