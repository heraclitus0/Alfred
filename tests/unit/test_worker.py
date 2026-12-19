import threading

from alfred.core.worker import PeriodicWorker


def test_worker_runs_repeatedly_and_survives_errors():
    calls = []
    done = threading.Event()

    def fn():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        if len(calls) >= 3:
            done.set()

    worker = PeriodicWorker("t", 0.01, fn)
    worker.start()
    assert done.wait(2)
    worker.stop()
    assert not worker.running
