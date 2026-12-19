import json
from types import SimpleNamespace

from alfred.doctor import run_doctor


def world(model="llama3.2:3b", backend="ollama", enrolled=False, enabled=False, models_ready=True, desktop=False):
    settings = SimpleNamespace(backend=backend, model=model, ollama_url="http://x", context_retention_days=10)
    owner = SimpleNamespace(models=SimpleNamespace(ready=lambda: models_ready), enrolled=lambda: enrolled, enabled=enabled)
    desk = SimpleNamespace(enabled=desktop, allowed_apps=lambda: ["netflix"])
    browser = SimpleNamespace(enabled=False)
    parts = {"settings": settings, "owner": owner, "desktop": desk, "browser": browser}
    return SimpleNamespace(registry=SimpleNamespace(get=lambda n: parts[n], has=lambda n: n in parts))


def tags(*names):
    return lambda url: {"models": [{"name": n} for n in names]}


def everything(module):
    return True


def test_a_missing_model_is_named_with_the_exact_fix():
    out = run_doctor(world(model="qwen3.5:9b"), fetch=tags("llama3.2:3b"), has=everything, mics=lambda: 1, platform="win32")
    assert "[XX] Language model" in out and "ollama pull qwen3.5:9b" in out and "llama3.2:3b" in out
    assert "need fixing" in out


def test_ollama_not_running_is_reported():
    def down(url):
        raise OSError("refused")
    out = run_doctor(world(), fetch=down, has=everything, mics=lambda: 1, platform="win32")
    assert "[XX] Language model: Cannot reach Ollama" in out


def test_everything_ready_says_so():
    out = run_doctor(world(enrolled=True, enabled=True, desktop=True), fetch=tags("llama3.2:3b"), has=everything, mics=lambda: 2, platform="win32")
    assert "[XX]" not in out and "2 microphone(s)" in out and "Allowed apps: netflix" in out and "Everything essential works." in out


def test_each_missing_piece_gets_its_own_instruction():
    nothing = lambda module: False  # noqa: E731
    out = run_doctor(world(), fetch=tags("llama3.2:3b"), has=nothing, mics=lambda: 0, platform="linux")
    assert "pip install sounddevice faster-whisper numpy" in out and "pip install opencv-python numpy" in out
    assert "Only works on Windows" in out
    out = run_doctor(world(models_ready=False), fetch=tags("llama3.2:3b"), has=everything, mics=lambda: 1, platform="win32")
    assert "vision setup" in out
    out = run_doctor(world(enrolled=False), fetch=tags("llama3.2:3b"), has=everything, mics=lambda: 1, platform="win32")
    assert "vision enroll" in out
    out = run_doctor(world(), fetch=tags("llama3.2:3b"), has=everything, mics=lambda: 0, platform="win32")
    assert "No microphone found" in out


def test_ollama_keeps_the_model_loaded_and_can_warm_it_up():
    from alfred.llm.ollama_client import OllamaConsultClient
    sent = []

    class Resp:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self.body

    def opener(request, timeout):
        sent.append(json.loads(request.data))
        return Resp(b'{"response": "hello"}')

    client = OllamaConsultClient("llama3.2:3b", "http://x", opener=opener)
    client.warm()
    assert client.ask("hi") == "hello"
    assert sent[0] == {"model": "llama3.2:3b", "keep_alive": "30m"} and sent[1]["keep_alive"] == "30m"
    broken = OllamaConsultClient("m", "http://x", opener=lambda r, timeout: (_ for _ in ()).throw(OSError("down")))
    broken.warm()                                           # must never raise
