import copy
from pathlib import Path
import subprocess
import sys

from PySide6.QtCore import QObject, QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from auto_labeller.app import create_app
from auto_labeller.backend import Backend
from auto_labeller.inference import StubInference
from auto_labeller.storage import Dataset
from tests.fixtures import FixtureOpenverse


def test_qml_workflow_and_pointer_edits(qtbot, tmp_path):
    registry = tmp_path / "registry.json"
    backend = Backend(registry, FixtureOpenverse, StubInference)
    app, engine, backend = create_app(backend=backend)
    window = engine.rootObjects()[0]
    warnings = []
    engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
    qtbot.waitUntil(window.isVisible)

    def item(name):
        found = window.findChild(QObject, name)
        assert found is not None, name
        return found

    def click(name):
        target = item(name)
        assert target.property("enabled"), name
        p = target.mapToScene(QPointF(target.property("width")/2, target.property("height")/2)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, p)
        app.processEvents()

    def wait_job():
        qtbot.waitUntil(lambda: not backend.state["busy"], timeout=10000)
        assert not backend.state["error"], backend.state["error"]

    click("newDataset")
    assert backend.state["page"] == "collect"
    assert not item("collectionNext").property("enabled")
    for name, value in [("datasetName", "UI screws"), ("imageCount", "8"), ("saveFolder", str(tmp_path / "dataset")), ("queries", "screw\nfastener")]:
        item(name).setProperty("text", value)
    click("searchButton"); wait_job()
    assert len(backend.state["images"]) == 6
    old = [i["filename"] for i in backend.dataset.metadata["images"]]
    click("searchButton"); wait_job()
    assert not any((backend.dataset.root / p).exists() for p in old)
    click("collectionNext")
    assert backend.state["page"] == "review"
    removed = backend.state["current"]
    click("reviewDelete")
    dialog = item("deleteImageDialog")
    assert dialog.property("visible")
    # Accept the actual confirmation dialog through its QML method.
    from PySide6.QtCore import QMetaObject
    QMetaObject.invokeMethod(dialog, "accept")
    qtbot.waitUntil(lambda: len(backend.state["images"]) == 5)
    assert not (backend.dataset.root / removed["filename"]).exists()
    qtbot.wait(300)
    item("samPrompts").setProperty("text", "screw\nmetal screw")
    item("objectClass").setProperty("text", "fastener")
    click("autoLabel"); wait_job()
    assert backend.state["labeled"]
    assert backend.dataset.coco["categories"] == [{"id": 1, "name": "fastener"}]
    click("labelNext")
    assert backend.state["page"] == "editor"
    black = next(n for n, i in enumerate(backend.state["images"]) if i["openverse_id"] == "black")
    backend.select(black)
    qtbot.waitUntil(lambda: item("editorImage").property("ready"))
    qtbot.wait(200)
    assert backend.state["boxes"] == []
    rect = item("renderedImageRect")
    assert rect.property("width") > 0

    def point(x, y):
        return rect.mapToScene(QPointF(x*rect.property("width")/200, y*rect.property("height")/120)).toPoint()

    def drag(a, b):
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, point(*a))
        QTest.mouseMove(window, point(*b), 30)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, point(*b), 30)
        app.processEvents()

    click("addBox")
    drag((20, 15), (90, 75))
    assert len(backend.state["boxes"]) == 1
    box = backend.state["boxes"][0]
    assert box["bbox"] == pytest.approx([20, 15, 70, 60], abs=1)
    assert item("addBox").property("checked")
    click("selectBox")
    # Select then resize by the bottom-right handle. One completed drag is one edit.
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point(50, 40))
    drag((90, 75), (120, 90))
    resized = copy.deepcopy(backend.state["boxes"])
    assert resized[0]["bbox"] == pytest.approx([20, 15, 100, 75], abs=1)
    assert len(backend.dataset.undo_stack) == 2
    click("deleteBox")
    assert backend.state["boxes"] == []
    click("undo"); assert backend.state["boxes"] == resized
    click("undo"); assert backend.state["boxes"][0]["bbox"] == box["bbox"]
    click("redo"); assert backend.state["boxes"] == resized
    assert Dataset(backend.dataset.root).boxes(backend.state["current"]["id"]) == resized
    # Letterboxing and resize must keep the image-coordinate boxes unchanged.
    window.setWidth(1100); window.setHeight(760)
    qtbot.wait(150)
    assert backend.state["boxes"] == resized
    screenshot = Path("verification/stub-editor.png")
    assert window.grabWindow().save(str(screenshot))
    removed = backend.state["current"]
    click("editorDeleteImage"); QMetaObject.invokeMethod(dialog, "accept")
    assert removed["id"] not in [i["id"] for i in backend.dataset.coco["images"]]
    assert not (backend.dataset.root / removed["filename"]).exists()
    qtbot.wait(300)
    click("finished")
    assert backend.state["page"] == "manage"
    assert len(backend.state["cards"]) == 1
    assert backend.state["cards"][0]["count"] == 4
    root = str(backend.dataset.root)
    window.close()
    engine.deleteLater()
    app.processEvents()
    # Start a separate interpreter and QML engine, load the persisted card, and reopen.
    code = '''
import sys
from auto_labeller.app import create_app
from auto_labeller.backend import Backend
from PySide6.QtCore import QTimer
b=Backend(sys.argv[1])
a,e,b=create_app(backend=b)
b.navigate("manage")
assert b.state["cards"][0]["count"] == 4
b.openDataset(b.state["cards"][0]["path"])
assert b.state["page"] == "editor" and len(b.state["images"]) == 4
QTimer.singleShot(100,a.quit)
a.exec()
print("Restart and reopen passed")
'''
    result = subprocess.run([sys.executable, "-c", code, str(registry)], text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert "Restart and reopen passed" in result.stdout
    assert not warnings, warnings


import pytest
