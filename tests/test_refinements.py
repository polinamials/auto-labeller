import copy
from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QInputDevice, QMouseEvent, QNativeGestureEvent, QPointingDevice, QWheelEvent
from PySide6.QtTest import QTest

from auto_labeller.app import create_app
from auto_labeller.backend import Backend
from auto_labeller.collection import collect
from auto_labeller.inference import StubInference, label
from auto_labeller.storage import Dataset, Registry, atomic_json
from tests.fixtures import FixtureOpenverse


class ManyImages(FixtureOpenverse):
    def page(self, query, page):
        return ([{'url': f'https://fixture.invalid/{i}/shared', 'id': f'item-{i}', 'title': f'Apple {i}'} for i in range(40)], False)


def ui(qtbot, backend):
    app, engine, backend = create_app(backend=backend)
    window = engine.rootObjects()[0]
    qtbot.waitUntil(window.isVisible)
    errors = []
    engine.warnings.connect(lambda warnings: errors.extend(w.toString() for w in warnings))

    def item(name):
        target = window.findChild(QObject, name)
        if target is None:
            def visual_find(parent):
                for child in parent.childItems():
                    if child.objectName() == name:
                        return child
                    found = visual_find(child)
                    if found is not None:
                        return found
            target = visual_find(window.contentItem())
        assert target is not None, name
        return target

    def click(name, modifiers=Qt.NoModifier, double=False):
        target = item(name)
        assert target.property('visible') and target.property('enabled'), name
        point = target.mapToScene(QPointF(target.property('width')/2, target.property('height')/2)).toPoint()
        method = QTest.mouseDClick if double else QTest.mouseClick
        method(window, Qt.LeftButton, modifiers, point)
        app.processEvents()

    return app, engine, window, item, click, errors


def test_general_category_colors_and_card_dates(tmp_path):
    collect(tmp_path, 'Apples', ['apple', 'fruit'], 8, FixtureOpenverse())
    original = Dataset(tmp_path).metadata
    label(tmp_path, ['apple', 'red apple'], factory=StubInference, class_name='apple')
    ds = Dataset(tmp_path)
    assert ds.coco['categories'] == [{'id': 1, 'name': 'apple'}]
    image_id = ds.metadata['images'][0]['id']
    first = ds.edit_box(image_id, -1, [1, 2, 10, 20])
    second = ds.edit_box(image_id, -1, [50, 50, 20, 30])
    colors = {a['id']: a['color'] for a in ds.boxes(image_id)}
    assert len(set(colors.values())) == len(colors)
    before = ds.coco['updated_at']
    ds.edit_box(image_id, first, [2, 3, 10, 20])
    assert next(a for a in ds.boxes(image_id) if a['id'] == first)['color'] == colors[first]
    ds.history()
    assert next(a for a in ds.boxes(image_id) if a['id'] == first)['color'] == colors[first]
    assert datetime.fromisoformat(ds.coco['updated_at']) > datetime.fromisoformat(before)
    registry = Registry(tmp_path / 'registry.json')
    registry.register(ds)
    card = registry.cards()[0]
    assert card['created_at'] == original['created_at']
    assert datetime.fromisoformat(card['updated_at']) >= datetime.fromisoformat(ds.coco['updated_at'])
    assert len(card['previews']) == 3
    ds.delete_images([i['id'] for i in ds.metadata['images'][2:]])
    assert len(registry.cards()[0]['previews']) == 2
    assert Dataset(tmp_path).coco['categories'][0]['name'] == 'apple'
    # Legacy datasets without date fields also display usable dates.
    ds.metadata.pop('created_at'); ds.metadata.pop('updated_at')
    atomic_json(tmp_path / 'metadata.json', ds.metadata)
    legacy = registry.cards()[0]
    assert datetime.fromisoformat(legacy['created_at'])
    assert datetime.fromisoformat(legacy['updated_at'])


def test_review_multiselection_zoom_and_scroll(qtbot, tmp_path):
    root = tmp_path / 'images'
    collect(root, 'Apples', ['apple'], 40, ManyImages())
    backend = Backend(tmp_path / 'registry.json', inference_factory=StubInference)
    backend.dataset = Dataset(root)
    backend.index = 0
    backend.navigate('review')
    app, engine, window, item, click, errors = ui(qtbot, backend)
    qtbot.wait(100)
    click('reviewTile_0')
    click('reviewTile_2', Qt.ControlModifier)
    click('reviewTile_5', Qt.ControlModifier | Qt.ShiftModifier)
    assert backend.state['selectedIndices'] == [0, 2, 3, 4, 5]
    click('reviewTile_3', Qt.ControlModifier)
    assert backend.state['selectedIndices'] == [0, 2, 4, 5]
    click('reviewTile_1')
    click('reviewTile_4', Qt.ShiftModifier)
    assert backend.state['selectedIndices'] == [1, 2, 3, 4]
    click('reviewTile_4', double=True)
    qtbot.waitUntil(lambda: window.property('reviewDetail'))
    qtbot.waitUntil(lambda: item('editorImage').property('ready'))
    viewer = item('imageViewer')
    assert viewer.property('annotationMode')
    assert item('addBox').property('visible')
    assert item('boxPointer').property('enabled') is True
    click('zoomIn')
    assert viewer.property('zoom') == pytest.approx(1.25)
    position = viewer.mapToScene(QPointF(viewer.property('width')/2, viewer.property('height')/2))
    def wheel(modifiers):
        event = QWheelEvent(position, position, QPoint(), QPoint(0, 120), Qt.NoButton, modifiers, Qt.ScrollUpdate, False)
        QCoreApplication.sendEvent(window, event)
        app.processEvents()
    wheel(Qt.ControlModifier)
    assert viewer.property('zoom') > 1.25
    zoom = viewer.property('zoom')
    wheel(Qt.NoModifier)
    assert viewer.property('zoom') == zoom
    # Native two-finger touchpad pinch events must reach the shared PinchHandler.
    touchpad = QPointingDevice('test touchpad', 42, QInputDevice.DeviceType.TouchPad,
                              QPointingDevice.PointerType.Finger, QInputDevice.Capability.Position,
                              2, 0)
    for kind, value in [(Qt.BeginNativeGesture, 0), (Qt.ZoomNativeGesture, .3), (Qt.EndNativeGesture, 0)]:
        event = QNativeGestureEvent(kind, touchpad, 2, position, position, position, value, QPointF())
        QCoreApplication.sendEvent(window, event)
        app.processEvents()
    assert viewer.property('zoom') > zoom
    click('zoomFit')
    assert viewer.property('zoom') == 1
    click('reviewBack')
    assert not window.property('reviewDetail')
    qtbot.wait(100)
    grid = item('reviewGrid')
    assert grid.property('contentHeight') > grid.property('height')
    grid.setProperty('contentY', 400.0)
    QMetaObject.invokeMethod(grid, 'forceLayout')
    qtbot.wait(50)
    click('reviewTile_18')
    click('reviewTile_19', Qt.ControlModifier)
    removed = [backend.state['images'][i] for i in (18,19)]
    before = grid.property('contentY')
    assert before > 0
    click('reviewDelete')
    qtbot.waitUntil(lambda: len(backend.state['images']) == 38)
    qtbot.wait(100)
    assert grid.property('contentY') == pytest.approx(before, abs=1)
    for image in removed:
        assert not (root / image['filename']).exists()
        assert image['id'] not in [i['id'] for i in Dataset(root).metadata['images']]
    # Removing images above the viewport must also preserve the normalized scroll offset.
    qtbot.wait(250)
    backend.reviewSelect(0, False, False)
    backend.reviewSelect(18, True, False)
    before_offset = grid.property('contentY') - grid.property('originY')
    click('reviewDelete')
    qtbot.waitUntil(lambda: len(backend.state['images']) == 36)
    qtbot.wait(100)
    assert grid.property('contentY') - grid.property('originY') == pytest.approx(before_offset, abs=1)
    assert not errors, errors
    window.close(); engine.deleteLater(); app.processEvents()


def test_annotation_persistent_add_handles_and_zoom(qtbot, tmp_path):
    root = tmp_path / 'images'
    collect(root, 'Apples', ['apple'], 1, FixtureOpenverse())
    label(root, ['apple'], factory=StubInference, class_name='apple')
    backend = Backend(tmp_path / 'registry.json')
    app, engine, window, item, click, errors = ui(qtbot, backend)
    backend.registry.register(Dataset(root))
    backend.openDataset(str(root))
    assert not window.property('reviewDetail')
    qtbot.wait(100)
    click('reviewTile_0', double=True)
    qtbot.waitUntil(lambda: item('editorImage').property('ready'))
    viewer = item('imageViewer')
    rect = item('renderedImageRect')
    def point(x,y):
        return rect.mapToScene(QPointF(x*rect.property('width')/200, y*rect.property('height')/120)).toPoint()
    def drag(start,end):
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, point(*start))
        QTest.mouseMove(window, point(*end), 30)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, point(*end), 30)
        app.processEvents()
    count = len(backend.state['boxes'])
    click('addBox')
    drag((5, 5), (45, 35))
    assert item('addBox').property('checked')
    drag((130, 70), (180, 105))
    assert len(backend.state['boxes']) == count + 2
    assert len({a['color'] for a in backend.state['boxes']}) == len(backend.state['boxes'])
    assert item('addBox').property('checked')
    added = copy.deepcopy(backend.state['boxes'][-1])
    color = added['color']
    click('selectBox')
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point(150,85))
    assert viewer.property('selectedBox') == added['id']
    assert backend.state['boxes'][-1]['color'] == color
    # The right-side midpoint resizes width without moving the other edges.
    drag((180, 87.5), (190, 87.5))
    assert backend.state['boxes'][-1]['bbox'] == pytest.approx([130,70,60,35], abs=1)
    assert backend.state['boxes'][-1]['color'] == color
    click('zoomIn')
    assert viewer.property('zoom') > 1
    pan = item('imagePan')
    pan.setProperty('contentX', pan.property('contentWidth') - pan.property('width'))
    app.processEvents()
    # The same midpoint is editable at zoom; display coordinates still map to original pixels.
    drag((190, 87.5), (180, 87.5))
    assert backend.state['boxes'][-1]['bbox'] == pytest.approx([130,70,50,35], abs=1)
    click('zoomFit')
    history = len(backend.dataset.undo_stack)
    position = viewer.mapToScene(QPointF(viewer.property('width')/2, viewer.property('height')/2))
    event = QWheelEvent(position, position, QPoint(), QPoint(0, 120), Qt.NoButton, Qt.ControlModifier, Qt.ScrollUpdate, False)
    QCoreApplication.sendEvent(window, event)
    app.processEvents()
    assert viewer.property('zoom') > 1
    previous_zoom = viewer.property('zoom')
    touchpad = QPointingDevice('annotation touchpad', 43, QInputDevice.DeviceType.TouchPad,
                              QPointingDevice.PointerType.Finger, QInputDevice.Capability.Position, 2, 0)
    for kind, value in [(Qt.BeginNativeGesture, 0), (Qt.ZoomNativeGesture, .2), (Qt.EndNativeGesture, 0)]:
        QCoreApplication.sendEvent(window, QNativeGestureEvent(kind, touchpad, 2, position, position, position, value, QPointF()))
        app.processEvents()
    assert viewer.property('zoom') > previous_zoom
    assert len(backend.dataset.undo_stack) == history
    # Ensure horizontal overflow at this workspace's current aspect ratio.
    while pan.property('contentWidth') <= pan.property('width'):
        click('zoomIn')
    click('panImage')
    assert viewer.property('panning')
    assert pan.property('interactive')
    before_pan = pan.property('contentX')
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, position.toPoint())
    for offset in (30,60,100):
        moved = position-QPointF(offset,0)
        global_pos = QPointF(window.mapToGlobal(moved.toPoint()))
        QCoreApplication.sendEvent(window, QMouseEvent(QEvent.MouseMove, moved, moved, global_pos, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        qtbot.wait(30)
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, (position-QPointF(100,0)).toPoint(), 30)
    app.processEvents()
    assert pan.property('contentX') > before_pan, (pan.property('contentWidth'), pan.property('width'), pan.property('dragging'), viewer.property('panning'))
    click('selectBox')
    click('zoomFit')
    drag((150,85), (140,80))
    assert backend.state['boxes'][-1]['bbox'] == pytest.approx([120,65,50,35], abs=1)
    final = copy.deepcopy(backend.state['boxes'][-1])
    click('undo'); click('redo')
    assert backend.state['boxes'][-1] == final
    assert Dataset(root).boxes(backend.state['current']['id'])[-1] == final
    click('finished')
    assert backend.state['cards'][0]['created_at'] and backend.state['cards'][0]['updated_at']
    assert len(backend.state['cards'][0]['previews']) == 1
    assert not errors, errors
    window.close(); engine.deleteLater(); app.processEvents()
