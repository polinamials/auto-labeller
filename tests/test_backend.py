from threading import Event

from PySide6.QtCore import QTimer

from auto_labeller.backend import Backend
from auto_labeller.inference import StubInference


def test_worker_keeps_event_loop_responsive_and_allows_retry(qtbot, tmp_path):
    backend = Backend(tmp_path / "registry.json", inference_factory=StubInference)
    started, release = Event(), Event()
    ticks = []
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start()
    def operation(progress):
        progress("Controlled background operation")
        started.set()
        if not release.wait(5):
            raise RuntimeError("test worker release timeout")
        raise RuntimeError("Test inference error")
    backend.start("label", tmp_path, operation)
    try:
        qtbot.waitUntil(started.is_set)
        qtbot.waitUntil(lambda: len(ticks) >= 3)
        assert backend.state["busy"]
        assert backend.state["status"] == "Controlled background operation"
        backend.navigate("manage")
        assert backend.state["page"] == "main"
    finally:
        release.set()
    qtbot.waitUntil(lambda: not backend.state["busy"])
    assert "Test inference error" in backend.state["error"]
    # Another operation can start and finish after the first worker is cleaned up.
    backend.start("label", tmp_path, lambda _: (_ for _ in ()).throw(RuntimeError("Retried")))
    qtbot.waitUntil(lambda: not backend.state["busy"])
    assert backend.state["error"] == "Retried"
    timer.stop()


def test_missing_dataset_error_includes_path(qtbot, tmp_path):
    backend = Backend(tmp_path / "registry.json")
    backend.openDataset(str(tmp_path / "missing"))
    assert str(tmp_path / "missing") in backend.state["error"]
    assert backend.state["page"] == "main"
