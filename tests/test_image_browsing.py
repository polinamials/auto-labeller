from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from auto_labeller.backend import Backend
from tests.test_splits import dataset
from tests.test_refinements import ui


def prepared(tmp_path):
    ds = dataset(tmp_path, 6)
    ds.ensure_annotations('object')
    ids = [i['id'] for i in ds.metadata['images']]
    for n, image_id in enumerate(ids):
        for box in range(n):
            ds.edit_box(image_id, -1, [box*10, 0, 5, 5])
    for n, image in enumerate(ds.metadata['images']):
        image['original_filename'] = ['Zulu', 'apple', 'Pear', 'berry', 'Mango', 'kiwi'][n] + '.png'
        image['added_at'] = f'2026-11-{10+n:02d}T00:00:00+00:00'
        image['width'] = 200 + n * 10
    ds.set_splits({ids[1]: 'valid', ids[3]: 'valid', ids[5]: 'test'})
    backend = Backend(registry_path=tmp_path / 'registry.json')
    backend.openDataset(str(ds.root))
    return backend, ids


def visible(backend):
    return [i['id'] for i in backend.imagesModel.items]


def test_sort_filter_selection_and_delete(qapp, tmp_path):
    backend, ids = prepared(tmp_path)
    for sort, expected in [('added', ids), ('boxes', ids), ('resolution', ids),
                           ('name', [ids[n] for n in (1, 3, 5, 4, 2, 0)])]:
        for descending in (False, True):
            backend.setImageView(sort, descending, 'all', 0, -1, '')
            assert visible(backend) == (expected[::-1] if descending else expected)
    # A range follows the displayed order, not the dataset's storage order.
    backend.setImageView('name', False, 'all', 0, -1, '')
    backend.reviewSelect(1, False, False)
    backend.reviewSelect(3, True, True)
    assert backend._selected_ids == {ids[3], ids[5], ids[4]}
    backend.setImageView('boxes', True, 'valid', 1, 3, '')
    assert visible(backend) == [ids[3], ids[1]]
    assert backend._selected_ids == {ids[3]}
    backend.selectVisible(1)
    assert backend.state['current']['id'] == ids[1]
    assert backend.state['visibleIndex'] == 1
    backend.selectShown()
    backend.deleteSelectedImages()
    assert {i['id'] for i in backend.dataset.metadata['images']} == set(ids) - {ids[1], ids[3]}
    assert backend.state['visibleCount'] == 0
    backend.resetImageView()
    assert backend.state['visibleCount'] == 4
    backend.setImageView('added', False, 'all', 0, -1, 'MANGO')
    assert visible(backend) == [ids[4]]
    backend.setImageView('added', False, 'all', 2, 4, '')
    assert visible(backend) == [ids[2], ids[4]]


def test_browse_controls_badges_and_sorted_detail(qtbot, tmp_path):
    backend, ids = prepared(tmp_path)
    app, engine, window, item, click, errors = ui(qtbot, backend)
    try:
        window.requestActivate()
        qtbot.wait(150)
        assert item('annotationTag_0').property('boxCount') == 0
        # Activate each combo with the keyboard, as a user would.
        click('imageSort')
        QTest.keyClick(window, Qt.Key_End)
        QTest.keyClick(window, Qt.Key_Return)
        assert backend.state['imageView']['sort'] == 'resolution'
        click('imageSortDirection')
        QTest.keyClick(window, Qt.Key_End)
        QTest.keyClick(window, Qt.Key_Return)
        assert visible(backend) == ids[::-1]
        assert item('annotationTag_0').property('boxCount') == 5
        click('reviewTile_0', double=True)
        assert backend.state['current']['id'] == ids[5]
        click('nextImage')
        assert backend.state['current']['id'] == ids[4]
        click('reviewBack')
        qtbot.wait(100)
        slider = item('annotationRange')
        # Drag both handles inward, verifying that both ends affect the backend.
        left_handle = item('minimumBoxHandle')
        right_handle = item('maximumBoxHandle')
        left = left_handle.mapToScene(QPointF(left_handle.width()/2, left_handle.height()/2)).toPoint()
        right = right_handle.mapToScene(QPointF(right_handle.width()/2, right_handle.height()/2)).toPoint()
        middle_left = slider.mapToScene(QPointF(slider.property('width') * .25, slider.property('height') / 2)).toPoint()
        middle_right = slider.mapToScene(QPointF(slider.property('width') * .75, slider.property('height') / 2)).toPoint()
        for start, end in ((left, middle_left), (right, middle_right)):
            QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
            QTest.mouseMove(window, start + (end-start)/2, 30)
            QTest.mouseMove(window, end, 30)
            QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, end)
            app.processEvents()
        assert backend.state['imageView']['minimum'] > 0
        assert 0 <= backend.state['imageView']['maximum'] < 5
        assert 0 < backend.state['visibleCount'] < 6
        click('imageSplitFilter')
        QTest.keyClick(window, Qt.Key_Home)
        QTest.keyClick(window, Qt.Key_Down)
        QTest.keyClick(window, Qt.Key_Down)
        QTest.keyClick(window, Qt.Key_Return)
        assert visible(backend) == [ids[3], ids[1]]
        click('imageSearch')
        for character in 'nothing-matches':
            QTest.keyClick(window, ord(character.upper()))
        assert backend.state['visibleCount'] == 0
        assert backend.state['selectedCount'] == 0
        QTest.keyClick(window, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClick(window, Qt.Key_Backspace)
        assert visible(backend) == [ids[3], ids[1]]
        click('selectShownImages')
        assert backend.state['selectedCount'] == backend.state['visibleCount']
        click('resetImageFilters')
        assert backend.state['imageView'] == backend.default_view()
        assert not errors, errors
        window.resize(980, 700)
        qtbot.wait(150)
        window.grabWindow().save(str(Path('verification') / 'image-filters.png'))
    finally:
        window.close()


def test_label_shown_preserves_hidden_images(qtbot, tmp_path):
    from auto_labeller.inference import StubInference

    backend, ids = prepared(tmp_path)
    backend.inference_factory = StubInference
    hidden_before = [dict(a) for a in backend.dataset.coco['annotations'] if a['image_id'] != ids[3]]
    backend.setImageView('boxes', False, 'valid', 2, 4, '')
    assert visible(backend) == [ids[3]]
    backend.autoLabel('object', 'object', 'visible')
    qtbot.waitUntil(lambda: not backend.state['busy'])
    assert not backend.state['error']
    hidden_after = [a for a in backend.dataset.coco['annotations'] if a['image_id'] != ids[3]]
    assert hidden_after == hidden_before
    assert backend.dataset.boxes(ids[3])
    assert backend.state['canUndo']
