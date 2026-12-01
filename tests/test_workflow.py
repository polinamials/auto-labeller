import copy
from pathlib import Path

import pytest

from auto_labeller.collection import collect, fetch_records
from auto_labeller.inference import StubInference, label, suppress
from auto_labeller.storage import Dataset, Registry, atomic_json, read_json
from tests.fixtures import FixtureOpenverse


def test_entire_stub_workflow(tmp_path):
    root = tmp_path / "dataset"
    root.mkdir()
    unrelated = root / "notes.txt"
    unrelated.write_text("keep me")
    client = FixtureOpenverse()
    summary = collect(root, "Small screws", ["screw", "fastener"], 8, client)
    assert summary == dict(requested=8, fetched=8, duplicates=1, saved=6, failed=1, shortfall=0)
    first = Dataset(root)
    shared = next(i for i in first.metadata["images"] if i["openverse_id"] == "shared")
    assert shared["queries"] == ["screw", "fastener"]
    assert shared["primary_query"] == "screw"
    old_files = [root / i["filename"] for i in first.metadata["images"]]
    old_ids = [i["id"] for i in first.metadata["images"]]
    failed = FixtureOpenverse(); failed.fail_all = True; failed.generation = 1
    failed_summary = collect(root, "Failed", ["screw"], 2, failed)
    assert failed_summary["saved"] == 0 and failed_summary["failed"] == 2
    assert Dataset(root).metadata == first.metadata
    assert all(p.exists() for p in old_files)
    assert not list(root.glob(".collection-*"))
    # Existing links retain both IDs and files when adding images again.
    collect(root, "Small screws", ["screw", "fastener"], 8, client)
    dataset = Dataset(root)
    assert [i["id"] for i in dataset.metadata["images"]] == old_ids
    assert all(p.exists() for p in old_files)
    assert unrelated.read_text() == "keep me"
    # Review deletion.
    removed = next(i for i in dataset.metadata["images"] if i["openverse_id"] == "extra")
    dataset.delete_image(removed["id"])
    assert not (root / removed["filename"]).exists()
    assert removed["id"] not in [i["id"] for i in Dataset(root).metadata["images"]]
    stub = StubInference()
    prompts = ["screw", "metal screw", "wood screw"]
    coco = label(root, prompts, factory=lambda: stub)
    assert len(stub.calls) == 5*3
    assert [p for _, p in stub.calls] == prompts*5
    assert len(coco["images"]) == 5
    dataset = Dataset(root)
    shared = next(i for i in dataset.metadata["images"] if i["openverse_id"] == "shared")
    black = next(i for i in dataset.metadata["images"] if i["openverse_id"] == "black")
    assert dataset.boxes(black["id"]) == []
    assert len(dataset.boxes(shared["id"])) == 1  # Six overlapping candidates collapse.
    assert coco["categories"] == [{"id": 1, "name": "object"}]
    assert collect(root, "No replacement", ["screw"], 1, client)["saved"] == 0
    original = copy.deepcopy(dataset.coco["annotations"])
    box_id = dataset.edit_box(shared["id"], -1, [120, 60, 70, 50])
    created = copy.deepcopy(dataset.coco["annotations"])
    dataset.edit_box(shared["id"], box_id, [110, 55, 85, 60])
    resized = copy.deepcopy(dataset.coco["annotations"])
    dataset.delete_box(box_id)
    dataset.history(); assert dataset.coco["annotations"] == resized
    dataset.history(); assert dataset.coco["annotations"] == created
    dataset.history(); assert dataset.coco["annotations"] == original
    dataset.history(True); dataset.history(True)
    assert dataset.coco["annotations"] == resized
    assert Dataset(root).coco["annotations"] == resized
    dataset.history(True)
    assert all(a["id"] != box_id for a in Dataset(root).coco["annotations"])
    dataset.history()
    dataset.delete_image(shared["id"])
    reopened = Dataset(root)
    assert not (root / shared["filename"]).exists()
    assert shared["id"] not in [i["id"] for i in reopened.metadata["images"]]
    assert shared["id"] not in [i["id"] for i in reopened.coco["images"]]
    assert all(a["image_id"] != shared["id"] for a in reopened.coco["annotations"])
    registry = Registry(tmp_path / "registry.json")
    registry.register(reopened)
    assert Registry(registry.path).cards()[0]["count"] == 4
    assert Dataset(Registry(registry.path).cards()[0]["path"]).coco == reopened.coco
    for a in reopened.coco["annotations"]:
        assert a["area"] == a["bbox"][2]*a["bbox"][3] and a["iscrowd"] == 0


def test_round_robin_paging_and_shortfall():
    class Pages:
        def page(self, q, page):
            return ([{"url": f"{q}{page}"}], page < (2 if q == "a" else 3))
    records = fetch_records(Pages(), ["a", "b"], 20, lambda _: None)
    assert [r["url"] for _, r in records] == ["a1", "b1", "a2", "b2", "b3"]


def test_nms_clamp_score_and_invalid():
    candidates = [([-10, -5, 80, 60], .9), ([0, 0, 80, 60], .7), ([90, 70, 120, 110], .8),
                  ([10, 10, 0, 0], 1), ([0, 0, float("nan"), 5], .9), ([2, 2, 4, 4], .1)]
    assert suppress(candidates, 100, 100) == [([0, 0, 80, 60], .9), ([90, 70, 100, 100], .8)]


def test_label_failure_has_no_partial_output_and_retry(tmp_path):
    collect(tmp_path, "Retry", ["screw"], 2, FixtureOpenverse())
    before = read_json(tmp_path / "train" / "_annotations.coco.json")
    class Fail:
        def predict(self, *_): raise RuntimeError("inference failure")
    with pytest.raises(RuntimeError): label(tmp_path, ["screw"], factory=Fail)
    assert read_json(tmp_path / "train" / "_annotations.coco.json") == before
    assert not Dataset(tmp_path).labeled
    label(tmp_path, ["screw"], factory=StubInference)
    assert Dataset(tmp_path).labeled


def test_save_failure_preserves_edit_and_history(tmp_path, monkeypatch):
    collect(tmp_path, "Save", ["screw"], 1, FixtureOpenverse())
    label(tmp_path, ["screw"], factory=StubInference)
    dataset = Dataset(tmp_path)
    before = copy.deepcopy(dataset.coco)
    def fail(*_): raise OSError("disk full")
    monkeypatch.setattr("auto_labeller.storage.atomic_json", fail)
    with pytest.raises(OSError): dataset.edit_box(before["images"][0]["id"], -1, [1, 2, 3, 4])
    assert dataset.coco == before
    assert not dataset.undo_stack
    assert Dataset(tmp_path).coco == before


@pytest.mark.parametrize("count", [1, 2])
def test_delete_recovery(tmp_path, monkeypatch, count):
    collect(tmp_path, "Recovery", ["screw"], count, FixtureOpenverse())
    label(tmp_path, ["screw"], factory=StubInference)
    dataset = Dataset(tmp_path)
    image = dataset.metadata["images"][0]
    real = Dataset.recover
    monkeypatch.setattr(Dataset, "recover", staticmethod(lambda _: (_ for _ in ()).throw(OSError("interrupted"))))
    removed = list(dataset.metadata["images"])
    with pytest.raises(OSError): dataset.delete_images([i["id"] for i in removed])
    monkeypatch.setattr(Dataset, "recover", staticmethod(real))
    recovered = Dataset(tmp_path)
    assert recovered.metadata["images"] == recovered.coco["images"] == []
    assert recovered.coco["annotations"] == []
    assert all(not (tmp_path / i["filename"]).exists() for i in removed)


def test_collection_commit_failure_preserves_previous(tmp_path, monkeypatch):
    collect(tmp_path, "Original", ["screw"], 2, FixtureOpenverse())
    metadata = read_json(tmp_path / "metadata.json")
    files = set(tmp_path.rglob("*"))
    def fail(*_): raise OSError("disk full")
    monkeypatch.setattr("auto_labeller.storage.atomic_json", fail)
    with pytest.raises(OSError): collect(tmp_path, "Replacement", ["fastener"], 2, FixtureOpenverse())
    assert read_json(tmp_path / "metadata.json") == metadata
    assert set(tmp_path.rglob("*")) == files


def test_zero_images_and_monotonic_annotation_ids(tmp_path):
    collect(tmp_path, "IDs", ["screw"], 1, FixtureOpenverse())
    label(tmp_path, ["screw"], factory=StubInference)
    dataset = Dataset(tmp_path)
    image_id = dataset.metadata["images"][0]["id"]
    first = dataset.edit_box(image_id, -1, [1, 2, 3, 4])
    dataset.delete_box(first)
    dataset = Dataset(tmp_path)
    second = dataset.edit_box(image_id, -1, [5, 6, 7, 8])
    assert second > first
    dataset.delete_image(image_id)
    assert Dataset(tmp_path).metadata["images"] == []
    assert Dataset(tmp_path).coco["annotations"] == []
