import copy
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QMetaObject, QObject, QPointF, Qt
from PySide6.QtTest import QTest

from auto_labeller import storage
from auto_labeller.backend import Backend
from auto_labeller.collection import add_images
from auto_labeller.inference import StubInference, label
from auto_labeller.storage import ANNOTATIONS, SPLITS, Dataset, Registry, atomic_json, owned_path, read_json
from tests.fixtures import FixtureOpenverse
from tests.test_refinements import ui


def dataset(tmp_path, count=10):
    source = tmp_path / 'source'
    source.mkdir()
    for i in range(count):
        Image.new('RGB', (200, 120), (70+i, 90, 110)).save(source / f'{i}.png')
    root = tmp_path / 'dataset'
    add_images(root, 'Split test', local_folder=source)
    return Dataset(root)


def assert_exports(ds):
    all_ids, annotation_ids = set(), set()
    for split in SPLITS:
        directory = ds.root / split
        if not directory.exists():
            assert ds.split_counts[split] == 0
            continue
        coco = read_json(directory / ANNOTATIONS)
        ids = {i['id'] for i in coco['images']}
        assert ids == {i['id'] for i in ds.metadata['images'] if i['split'] == split}
        assert not ids & all_ids
        all_ids |= ids
        for image in coco['images']:
            assert Path(image['file_name']).name == image['file_name']
            assert (directory / image['file_name']).is_file()
        assert all(a['image_id'] in ids for a in coco['annotations'])
        assert coco['categories'] == ds.coco['categories']
        assert not annotation_ids & {a['id'] for a in coco['annotations']}
        annotation_ids |= {a['id'] for a in coco['annotations']}
    assert all_ids == {i['id'] for i in ds.metadata['images']}
    assert annotation_ids == {a['id'] for a in ds.coco['annotations']}
    assert not (ds.root / 'annotations.coco.json').exists()
    assert not (ds.root / ANNOTATIONS).exists()


def test_default_train_moves_annotations_append_and_reopen(tmp_path):
    ds = dataset(tmp_path, 4)
    assert ds.split_counts == {'train': 4, 'valid': 0, 'test': 0}
    assert not (ds.root / 'valid').exists() and not (ds.root / 'test').exists()
    assert_exports(ds)
    label(ds.root, ['part'], factory=StubInference, class_name='part')
    ds = Dataset(ds.root)
    before = copy.deepcopy(ds.coco['annotations'])
    ids = [i['id'] for i in ds.metadata['images']]
    ds.set_splits({ids[0]: 'valid', ids[1]: 'test'})
    assert ds.coco['annotations'] == before
    assert_exports(ds)
    assert Dataset(ds.root).coco == ds.coco
    Image.new('RGB', (200, 120), 'orange').save(tmp_path / 'source' / 'extra.png')
    summary = add_images(ds.root, 'Ignored name', local_folder=tmp_path / 'source')
    ds = Dataset(ds.root)
    assert summary['saved'] == 1
    assert next(i for i in ds.metadata['images'] if i['id'] == summary['added_ids'][0])['split'] == 'train'
    assert ds.coco['annotations'] == before
    # Relabel across splits, then edit/delete and undo: each export stays current.
    label(ds.root, ['part'], factory=StubInference, image_ids=[ids[0], ids[1]], class_name='part')
    ds = Dataset(ds.root)
    original = copy.deepcopy(ds.coco['annotations'])
    ds.edit_box(ids[0], -1, [5, 6, 7, 8])
    ds.history()
    assert ds.coco['annotations'] == original
    ds.delete_images([ids[1]])
    assert ds.split_counts['test'] == 0
    assert read_json(ds.root / 'test' / ANNOTATIONS)['images'] == []
    assert_exports(ds)


def test_remote_links_are_deduplicated_across_all_splits(tmp_path):
    class Links(FixtureOpenverse):
        def __init__(self):
            self.downloads = []
        def page(self, query, page):
            return ([{'url': 'https://fixture.invalid/' + name, 'id': name} for name in ('shared', 'red', 'green')], False)
        def download(self, url):
            self.downloads.append(url)
            return super().download(url)
    root = tmp_path / 'dataset'
    client = Links()
    add_images(root, 'Links', ['object'], 2, client=client)
    ds = Dataset(root)
    ids = [i['id'] for i in ds.metadata['images']]
    ds.set_splits({ids[0]: 'valid', ids[1]: 'test'})
    # Simulate a legacy record that lacks source_key, but still has its link.
    ds.metadata['images'][0].pop('source_key')
    atomic_json(root / 'metadata.json', ds.metadata)
    client.downloads.clear()
    summary = add_images(root, 'Links', ['object'], 3, client=client)
    assert summary['saved'] == 1 and summary['duplicates'] == 2
    assert client.downloads == ['https://fixture.invalid/green']
    ds = Dataset(root)
    assert ds.split_counts == {'train': 1, 'valid': 1, 'test': 1}
    assert_exports(ds)


def test_auto_split_ratios_counts_reproducibility_and_rounding(tmp_path):
    ds = dataset(tmp_path)
    assert ds.auto_split('ratios', [80, 10, 10], seed=17) == {'train': 8, 'valid': 1, 'test': 1}
    first = {i['id']: i['split'] for i in ds.metadata['images']}
    ds.auto_split('ratios', [.8, .1, .1], seed=17)
    assert {i['id']: i['split'] for i in ds.metadata['images']} == first
    assert ds.auto_split('counts', [4, 3, 3]) == {'train': 4, 'valid': 3, 'test': 3}
    assert_exports(ds)
    ds.delete_images([i['id'] for i in ds.metadata['images'][3:]])
    assert sum(ds.auto_split('ratios', [1, 1, 1]).values()) == 3
    assert ds.split_counts == {'train': 1, 'valid': 1, 'test': 1}
    assert_exports(ds)


@pytest.mark.parametrize('mode,values', [('counts', [1, 1, 1]), ('counts', [8.5, .5, 1]), ('ratios', [0, 0, 0]),
                                         ('ratios', [-1, 1, 1]), ('ratios', [float('nan'), 1, 1])])
def test_invalid_splits_leave_files_unchanged(tmp_path, mode, values):
    ds = dataset(tmp_path)
    before = {p.relative_to(ds.root): p.read_bytes() for p in ds.root.rglob('*') if p.is_file()}
    with pytest.raises(ValueError):
        ds.auto_split(mode, values)
    assert {p.relative_to(ds.root): p.read_bytes() for p in ds.root.rglob('*') if p.is_file()} == before


def test_split_move_and_exports_recover_after_interruption(tmp_path, monkeypatch):
    ds = dataset(tmp_path, 3)
    label(ds.root, ['part'], factory=StubInference)
    ds = Dataset(ds.root)
    before = copy.deepcopy(ds.coco['annotations'])
    real = storage.atomic_json
    def interrupted(path, data):
        if path.parent.name == 'valid' and path.name == ANNOTATIONS:
            raise OSError('interrupted export')
        return real(path, data)
    monkeypatch.setattr(storage, 'atomic_json', interrupted)
    ids = [i['id'] for i in ds.metadata['images'][:2]]
    with pytest.raises(OSError, match='interrupted export'):
        ds.set_splits({i: 'valid' for i in ids})
    assert (ds.root / '.update-journal.json').exists()
    monkeypatch.setattr(storage, 'atomic_json', real)
    ds = Dataset(ds.root)
    assert ds.split_counts == {'train': 1, 'valid': 2, 'test': 0}
    assert ds.coco['annotations'] == before
    assert_exports(ds)
    assert not (ds.root / '.update-journal.json').exists()


def test_legacy_migration_preserves_ids_boxes_and_unrelated_files(tmp_path):
    root = tmp_path / 'legacy'
    root.mkdir()
    Image.new('RGB', (100, 80), 'orange').save(root / 'old.jpg')
    original = (root / 'old.jpg').read_bytes()
    (root / 'notes.txt').write_text('keep')
    metadata = {'name': 'Legacy', 'images': [{'id': 7, 'filename': 'old.jpg', 'width': 100, 'height': 80, 'queries': []}]}
    annotation = {'id': 12, 'image_id': 7, 'category_id': 1, 'bbox': [1, 2, 3, 4], 'area': 12, 'iscrowd': 0, 'color': '#ff0000'}
    coco = {'images': [{'id': 7, 'file_name': 'old.jpg', 'width': 100, 'height': 80}], 'annotations': [annotation],
            'categories': [{'id': 1, 'name': 'part'}], 'next_annotation_id': 20}
    atomic_json(root / 'metadata.json', metadata)
    atomic_json(root / 'annotations.coco.json', coco)
    registry = Registry(tmp_path / 'registry.json')
    registry.register(Dataset(root, migrate=False))
    assert registry.cards()[0]['available']
    assert (root / 'old.jpg').exists()  # Listing cards doesn't migrate other datasets.
    ds = Dataset(root)
    assert ds.coco['annotations'] == [annotation]
    assert ds.coco['next_annotation_id'] == 20
    assert (root / 'train' / 'old.jpg').read_bytes() == original
    assert not (root / 'old.jpg').exists()
    assert (root / 'notes.txt').read_text() == 'keep'
    assert_exports(ds)


def test_migration_recovers_after_one_image_has_moved(tmp_path, monkeypatch):
    root = tmp_path / 'legacy'
    root.mkdir()
    images, originals = [], {}
    for index in range(2):
        name = f'{index}.jpg'
        Image.new('RGB', (20, 20), (80+index, 100, 120)).save(root / name)
        originals[name] = (root / name).read_bytes()
        images.append({'id': index+1, 'filename': name, 'width': 20, 'height': 20})
    atomic_json(root / 'metadata.json', {'name': 'Interrupted migration', 'images': images})
    real = storage.os.replace
    moved = []
    def interrupted(source, target):
        if Path(source).suffix == '.jpg':
            if moved:
                raise OSError('interrupted move')
            moved.append(source)
        return real(source, target)
    monkeypatch.setattr(storage.os, 'replace', interrupted)
    with pytest.raises(OSError, match='interrupted move'):
        Dataset(root)
    assert (root / '.update-journal.json').exists()
    monkeypatch.setattr(storage.os, 'replace', real)
    ds = Dataset(root)
    assert_exports(ds)
    for name, content in originals.items():
        assert (root / 'train' / name).read_bytes() == content
        assert not (root / name).exists()


def test_moving_equal_basenames_does_not_overwrite_images(tmp_path):
    root = tmp_path / 'dataset'
    for split, color in [('train', 'orange'), ('valid', 'green')]:
        (root / split).mkdir(parents=True)
        Image.new('RGB', (20, 20), color).save(root / split / 'image.jpg')
    before = {s: (root / s / 'image.jpg').read_bytes() for s in ('train', 'valid')}
    images = [{'id': n, 'filename': f'{s}/image.jpg', 'split': s, 'width': 20, 'height': 20}
              for n, s in enumerate(('train', 'valid'), 1)]
    Dataset.write_state(root, {'name': 'Same basename', 'images': images, 'has_annotations': False})
    ds = Dataset(root)
    ds.set_splits({1: 'valid'})
    assert (root / 'valid' / 'image.jpg').read_bytes() == before['valid']
    moved = next(i for i in ds.metadata['images'] if i['id'] == 1)
    assert moved['filename'] != 'valid/image.jpg'
    assert (root / moved['filename']).read_bytes() == before['train']
    assert_exports(ds)


def test_new_import_does_not_overwrite_unrelated_coco_exports(tmp_path):
    source, root = tmp_path / 'source', tmp_path / 'existing-export'
    source.mkdir()
    Image.new('RGB', (20, 20), 'orange').save(source / 'original.png')
    (root / 'train').mkdir(parents=True)
    protected = root / 'train' / ANNOTATIONS
    protected.write_text('{"external": true}')
    with pytest.raises(ValueError, match='new dataset save folder'):
        add_images(root, 'New', local_folder=source)
    assert protected.read_text() == '{"external": true}'
    assert not (root / 'metadata.json').exists()


def test_new_import_cannot_write_through_a_split_directory_symlink(tmp_path):
    source, root, external = tmp_path / 'source', tmp_path / 'dataset', tmp_path / 'external'
    source.mkdir(); root.mkdir(); external.mkdir()
    Image.new('RGB', (20, 20), 'orange').save(source / 'original.png')
    (root / 'train').symlink_to(external, target_is_directory=True)
    with pytest.raises(ValueError, match='Unsafe dataset filename'):
        add_images(root, 'New', local_folder=source)
    assert list(external.iterdir()) == []
    assert not (root / 'metadata.json').exists()


@pytest.mark.parametrize('filename', ['../escape.jpg', 'valid/../../escape.jpg', '/tmp/escape.jpg', 'wrong/file.jpg'])
def test_image_paths_cannot_escape_split_directories(tmp_path, filename):
    with pytest.raises(ValueError):
        owned_path(tmp_path, filename)


def test_split_ui_badges_controls_immediate_delete_and_keyboard(qtbot, tmp_path):
    ds = dataset(tmp_path, 5)
    label(ds.root, ['part'], factory=StubInference, class_name='part')
    backend = Backend(tmp_path / 'registry.json', inference_factory=StubInference)
    app, engine, window, item, click, warnings = ui(qtbot, backend)
    backend.openDataset(str(ds.root))
    window.requestActivate()
    def wait_job():
        qtbot.waitUntil(lambda: not backend.state['busy'])
        assert not backend.state['error'], backend.state['error']
    try:
        qtbot.wait(100)
        assert item('splitTag_0').property('label') == 'Train'
        assert item('splitTag_0').property('color').name() == '#c62828'
        click('reviewTile_0')
        click('reviewTile_1', Qt.ShiftModifier)
        click('changeSplit')
        qtbot.wait(100)
        click('moveToValid')
        wait_job()
        assert backend.state['splitCounts']['valid'] == 2
        assert item('splitTag_0').property('label') == 'Valid'
        assert item('splitTag_0').property('color').name() == '#7b1fa2'
        qtbot.wait(200)  # Allow the split menu to finish closing.
        click('autoSplit')
        assert item('autoSplitDialog').property('visible')
        item('splitMode').setProperty('currentIndex', 1)
        for name, value in [('splitTrain', '3'), ('splitValid', '1'), ('splitTest', '1')]:
            item(name).setProperty('text', value)
        QMetaObject.invokeMethod(item('autoSplitDialog'), 'accept')
        wait_job()
        assert backend.state['splitCounts'] == {'train': 3, 'valid': 1, 'test': 1}
        qtbot.waitUntil(lambda: not item('autoSplitDialog').property('visible'))
        click('reviewTile_0', double=True)
        qtbot.waitUntil(lambda: item('editorImage').property('ready'))
        split = backend.state['current']['split'].title()
        assert 'Split: ' + split in item('imageMetadata').property('text')
        assert window.findChild(QObject, 'editorDeleteImage') is None
        assert window.findChild(QObject, 'deleteImageDialog') is None
        viewer = item('imageViewer')
        rect = item('renderedImageRect')
        box = backend.state['boxes'][0]
        x, y, w, h = box['bbox']
        point = rect.mapToScene(QPointF((x+w/2)*rect.property('width')/200, (y+h/2)*rect.property('height')/120)).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
        assert viewer.property('selectedBox') == box['id']
        QTest.keyClick(window, Qt.Key_Delete)
        app.processEvents()
        assert backend.state['boxes'] == []
        assert len(backend.state['images']) == 5
        click('undo')
        assert len(backend.state['boxes']) == 1
        # Editing text consumes Del, without deleting an image or box.
        field = item('samPrompts')
        field.setProperty('text', 'abc')
        QMetaObject.invokeMethod(field, 'forceActiveFocus')
        field.setProperty('cursorPosition', 0)
        QTest.keyClick(window, Qt.Key_Delete)
        app.processEvents()
        assert field.property('text') == 'bc'
        assert len(backend.state['images']) == 5
        # With no selected box, Del removes the open image immediately.
        QMetaObject.invokeMethod(viewer, 'forceActiveFocus')
        QTest.keyClick(window, Qt.Key_Delete)
        app.processEvents()
        assert len(backend.state['images']) == 4
        click('reviewBack')
        qtbot.wait(100)
        click('reviewTile_0')
        click('reviewTile_1', Qt.ControlModifier)
        QTest.keyClick(window, Qt.Key_Delete)
        app.processEvents()
        assert len(backend.state['images']) == 2
        assert_exports(backend.dataset)
        assert not warnings, warnings
    finally:
        window.close(); engine.deleteLater(); app.processEvents()
