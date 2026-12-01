import copy

import pytest
from PIL import Image
from PySide6.QtCore import QMetaObject, QPointF, Qt
from PySide6.QtTest import QTest

from auto_labeller import storage
from auto_labeller.backend import Backend
from auto_labeller.collection import add_images, prompts
from auto_labeller.inference import Sam3, StubInference, label
from auto_labeller.storage import Dataset
from tests.fixtures import FixtureOpenverse
from tests.test_refinements import ui


def local_images(folder, count=3):
    folder.mkdir(parents=True)
    for index in range(count):
        Image.new('RGB', (200, 120), (60+index*30, 100, 150)).save(folder / f'local-{index}.png')


def test_mixed_import_and_append_preserve_annotations_and_source_files(tmp_path):
    source, root = tmp_path / 'originals', tmp_path / 'dataset'
    local_images(source)
    originals = {p.name: p.read_bytes() for p in source.iterdir()}
    (source / 'bad.jpg').write_bytes(b'bad image')
    result = add_images(root, 'Mixed', ['screw', 'fastener'], 8, source, FixtureOpenverse())
    assert result['saved'] == 9
    assert result['failed'] == 2
    assert result['duplicates'] == 1
    label(root, ['object'], factory=StubInference)
    before = Dataset(root)
    coco = copy.deepcopy(before.coco)
    files = [root / i['filename'] for i in before.metadata['images']]
    nested = source / 'nested'
    nested.mkdir()
    Image.new('RGB', (80, 100), 'orange').save(nested / 'new.png')
    result = add_images(root, 'Ignored existing name', ['screw', 'fastener'], 8, source, FixtureOpenverse())
    assert result['saved'] == 1
    after = Dataset(root)
    assert after.metadata['name'] == 'Mixed'
    assert after.metadata['created_at'] == before.metadata['created_at']
    assert len(after.metadata['images']) == len(coco['images'])+1
    assert after.coco['annotations'] == coco['annotations']
    assert after.coco['images'][:-1] == coco['images']
    assert after.coco['next_annotation_id'] == coco['next_annotation_id']
    assert all(path.exists() for path in files)
    added_id = result['added_ids'][0]
    after.delete_images([added_id])
    assert (nested / 'new.png').exists()
    assert {name: (source / name).read_bytes() for name in originals} == originals


def test_selected_relabel_is_atomic_preserves_other_boxes_and_monotonic_ids(tmp_path):
    source, root = tmp_path / 'originals', tmp_path / 'dataset'
    local_images(source)
    add_images(root, 'Local', local_folder=source)
    label(root, ['object'], factory=StubInference)
    before = Dataset(root)
    selected = before.metadata['images'][1]['id']
    keep = [a for a in before.coco['annotations'] if a['image_id'] != selected]
    model = StubInference()
    assert prompts('object, red object\n object, metal') == ['object', 'red object', 'metal']
    result = label(root, prompts('object, red object'), factory=lambda: model, image_ids=[selected])
    assert len(model.calls) == 2
    assert [a for a in result['annotations'] if a['image_id'] != selected] == keep
    replaced = [a for a in result['annotations'] if a['image_id'] == selected]
    assert min(a['id'] for a in replaced) >= before.coco['next_annotation_id']
    saved = (root / 'train' / '_annotations.coco.json').read_bytes()
    class Failing(StubInference):
        def predict(self, image, prompt):
            raise RuntimeError('inference failed')
    with pytest.raises(RuntimeError, match='inference failed'):
        label(root, ['object'], factory=Failing, image_ids=[selected])
    assert (root / 'train' / '_annotations.coco.json').read_bytes() == saved
    with pytest.raises(ValueError, match='valid image'):
        label(root, ['object'], factory=StubInference, image_ids=[])


def test_append_journal_recovers_both_metadata_and_coco(tmp_path, monkeypatch):
    source, root = tmp_path / 'originals', tmp_path / 'dataset'
    local_images(source, 1)
    add_images(root, 'Recovery', local_folder=source)
    label(root, ['object'], factory=StubInference)
    original = Dataset(root).coco
    Image.new('RGB', (120, 80), 'lime').save(source / 'second.png')
    atomic_json = storage.atomic_json
    def fail_coco(path, data):
        if path.name == '_annotations.coco.json':
            raise OSError('disk interrupted')
        atomic_json(path, data)
    monkeypatch.setattr(storage, 'atomic_json', fail_coco)
    with pytest.raises(OSError, match='disk interrupted'):
        add_images(root, 'Recovery', local_folder=source)
    assert (root / '.update-journal.json').exists()
    monkeypatch.setattr(storage, 'atomic_json', atomic_json)
    recovered = Dataset(root)
    assert len(recovered.metadata['images']) == len(recovered.coco['images']) == 2
    assert recovered.coco['annotations'] == original['annotations']
    assert all((root / i['filename']).exists() for i in recovered.metadata['images'])
    assert not (root / '.update-journal.json').exists()


def test_manual_annotation_before_auto_label_can_be_reopened_and_undone(qtbot, tmp_path):
    source, root = tmp_path / 'originals', tmp_path / 'dataset'
    local_images(source, 1)
    add_images(root, 'Manual', local_folder=source)
    backend = Backend(tmp_path / 'registry.json', inference_factory=StubInference)
    backend.registry.register(Dataset(root))
    assert backend.registry.cards()[0]['available']
    backend.openDataset(str(root))
    assert backend.state['page'] == 'workspace'
    backend.saveBox(-1, 5, 10, 20, 30, '#ff0000', 'part')
    assert len(backend.state['boxes']) == 1
    assert Dataset(root).coco['categories'] == [{'id': 1, 'name': 'part'}]
    backend.undo()
    assert backend.state['boxes'] == []
    backend.redo()
    assert len(backend.state['boxes']) == 1


def test_visual_example_matches_model_precision_without_casting_token_ids():
    torch = pytest.importorskip('torch')
    class Inputs(dict):
        def to(self, device):
            return self
    class Processor:
        def __call__(self, **kwargs):
            assert kwargs['input_boxes'] == [[[10, 20, 60, 80]]]
            assert kwargs['input_boxes_labels'] == [[1]]
            return Inputs(pixel_values=torch.zeros(1, 3, 8, 8), input_boxes=torch.zeros(1, 1, 4),
                          input_ids=torch.ones(1, 2, dtype=torch.int64), input_boxes_labels=torch.ones(1, 1, dtype=torch.int64),
                          original_sizes=torch.tensor([[120, 200]]))
        def post_process_object_detection(self, outputs, **kwargs):
            return [{'boxes': torch.tensor([[10, 20, 60, 80]]), 'scores': torch.tensor([.9])}]
    class Model:
        dtype = torch.float16
        def __call__(self, **inputs):
            assert inputs['pixel_values'].dtype == inputs['input_boxes'].dtype == torch.float16
            assert inputs['input_ids'].dtype == inputs['input_boxes_labels'].dtype == torch.int64
            return None
    model = object.__new__(Sam3)
    model.torch, model.processor, model.model, model.device = torch, Processor(), Model(), 'cpu'
    result = model.predict(Image.new('RGB', (200, 120)), 'part', example=[10, 20, 60, 80])
    assert result[0][0] == [10, 20, 60, 80]


def test_unified_ui_import_scope_visual_prompts_append_and_reopen(qtbot, tmp_path):
    source, root = tmp_path / 'originals', tmp_path / 'dataset'
    local_images(source)
    backend = Backend(tmp_path / 'registry.json', FixtureOpenverse, StubInference)
    app, engine, window, item, click, warnings = ui(qtbot, backend)
    def wait_job():
        qtbot.waitUntil(lambda: not backend.state['busy'], timeout=10000)
        assert not backend.state['error'], backend.state['error']
    try:
        click('headerNewDataset')
        item('datasetName').setProperty('text', 'Local dataset')
        item('saveFolder').setProperty('text', str(root))
        click('useLocalImages')
        click('useOpenverse')
        item('localImageFolder').setProperty('text', str(source))
        click('searchButton'); wait_job()
        assert backend.state['page'] == 'workspace'
        assert not window.property('reviewDetail')
        assert len(backend.state['images']) == 3
        qtbot.wait(100)
        click('reviewTile_0')
        click('reviewTile_2', Qt.ControlModifier)
        assert backend.state['selectedIndices'] == [0, 2]
        assert item('labelScope').property('scope') == 'selected'
        item('samPrompts').setProperty('text', 'object, metal object')
        click('autoLabel'); wait_job()
        assert backend.dataset.boxes(backend.state['images'][0]['id'])
        assert not backend.dataset.boxes(backend.state['images'][1]['id'])
        assert backend.dataset.boxes(backend.state['images'][2]['id'])
        assert not window.property('reviewDetail')
        # All remains explicitly selectable even when a range is selected.
        item('labelScope').setProperty('currentIndex', 1)
        assert item('labelScope').property('scope') == 'all'
        click('autoLabel'); wait_job()
        assert backend.dataset.boxes(backend.state['images'][1]['id'])
        qtbot.wait(100)
        click('reviewTile_1', double=True)
        qtbot.waitUntil(lambda: item('editorImage').property('ready'))
        assert item('labelScope').property('scope') == 'current'
        before = copy.deepcopy(backend.dataset.coco['annotations'])
        click('autoLabel'); wait_job()
        current = backend.state['current']['id']
        assert [a for a in backend.dataset.coco['annotations'] if a['image_id'] != current] == [a for a in before if a['image_id'] != current]
        click('undo')
        assert backend.dataset.coco['annotations'] == before
        rect = item('renderedImageRect')
        def point(x, y):
            return rect.mapToScene(QPointF(x*rect.property('width')/200, y*rect.property('height')/120)).toPoint()
        click('samClick')
        count = len(backend.state['boxes'])
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point(160, 90))
        wait_job()
        assert len(backend.state['boxes']) == count+1
        click('undo')
        assert len(backend.state['boxes']) == count
        click('samExample')
        QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, point(130, 60))
        QTest.mouseMove(window, point(190, 110), 30)
        QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, point(190, 110), 30)
        wait_job()
        assert len(backend.state['boxes']) == count+1
        click('reviewBack')
        assert not window.property('reviewDetail')
        # Append images to a labeled dataset and return straight to the grid.
        old = copy.deepcopy(backend.dataset.coco['annotations'])
        Image.new('RGB', (200, 120), 'orange').save(source / 'added.png')
        click('addMoreImages')
        assert item('saveFolder').property('text') == str(root)
        assert not item('saveFolder').property('enabled')
        click('searchButton'); wait_job()
        assert len(backend.state['images']) == 4
        assert backend.state['page'] == 'workspace'
        assert backend.dataset.coco['annotations'] == old
        assert not window.property('reviewDetail')
        qtbot.wait(100)
        click('reviewTile_0')
        click('reviewTile_2', Qt.ControlModifier | Qt.ShiftModifier)
        assert backend.state['selectedIndices'] == [0, 1, 2]
        click('reviewDelete')
        assert len(backend.state['images']) == 1
        assert all((source / f'local-{i}.png').exists() for i in range(3))
        click('headerManageDatasets')
        assert backend.state['page'] == 'manage'
        backend.openDataset(str(root))
        assert backend.state['page'] == 'workspace'
        assert not window.property('reviewDetail')
        assert not warnings, warnings
    finally:
        window.close(); engine.deleteLater(); app.processEvents()
