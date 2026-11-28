from __future__ import annotations

from pathlib import Path
import os

from PySide6.QtCore import QObject, Property, QStandardPaths, QThread, QUrl, Signal, Slot

from .collection import collect, lines
from .inference import Sam3, StubInference, label
from .image_model import ImageListModel
from .storage import Dataset, Registry, box_color


class Worker(QObject):
    progress = Signal(str)
    succeeded = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, operation):
        super().__init__()
        self.operation = operation

    @Slot()
    def run(self):
        try:
            self.succeeded.emit(self.operation(self.progress.emit))
        except Exception as e:
            message = str(e)
            token = os.environ.get("HF_TOKEN")
            if token:
                message = message.replace(token, "[redacted]")
            self.failed.emit(message)
        finally:
            self.finished.emit()


class Backend(QObject):
    changed = Signal()

    def __init__(self, registry_path=None, client_factory=None, inference_factory=None):
        super().__init__()
        default = Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)) / "datasets.json"
        legacy = Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)) / "ScrewAutoLabeller" / "ScrewAutoLabeller" / "datasets.json"
        if not default.exists() and legacy.exists():
            default = legacy
        self.registry = Registry(registry_path or os.environ.get("AUTO_LABELER_REGISTRY") or os.environ.get("SCREW_REGISTRY") or default)
        self.client_factory = client_factory
        self.inference_factory = inference_factory or (StubInference if (os.environ.get("AUTO_LABELER_INFERENCE") or os.environ.get("SCREW_INFERENCE")) == "stub" else Sam3)
        self.dataset = None
        self.index = -1
        self._selected_ids = set()
        self._selection_anchor = None
        self._images_model = ImageListModel(self)
        self._state = {"page": "main", "busy": False, "status": "", "error": "", "images": [], "cards": [],
                       "current": {}, "boxes": [], "labeled": False, "canUndo": False, "canRedo": False,
                       "index": -1, "selectedCount": 0, "selectedIndices": [], "categoryName": "object",
                       "nextBoxColor": "#65e6b4",
                       "stub": self.inference_factory is StubInference}
        self.thread = None
        self.worker = None
        self.pending = None
        self.refresh()

    @Property("QVariantMap", notify=changed)
    def state(self):
        return self._state

    @Property(QObject, constant=True)
    def imagesModel(self):
        return self._images_model

    def refresh(self):
        if self.dataset:
            ids = {item["id"] for item in self.dataset.metadata["images"]}
            self._selected_ids.intersection_update(ids)
            images = []
            for item in self.dataset.metadata["images"]:
                images.append({**item, "url": QUrl.fromLocalFile(str(self.dataset.root / item["filename"])).toString(),
                               "box_count": len(self.dataset.boxes(item["id"])), "selected": item["id"] in self._selected_ids})
            self.index = min(self.index, len(images)-1)
            current = images[self.index] if self.index >= 0 else {}
            self._state.update(images=images, current=current, index=self.index,
                               boxes=self.dataset.boxes(current["id"]) if current else [],
                               labeled=self.dataset.labeled, canUndo=bool(self.dataset.undo_stack), canRedo=bool(self.dataset.redo_stack),
                               selectedCount=len(self._selected_ids), selectedIndices=[n for n, i in enumerate(images) if i["selected"]],
                               categoryName=self.dataset.coco["categories"][0]["name"] if self.dataset.coco else "object")
            self._state["nextBoxColor"] = box_color(self._state["boxes"])
        else:
            self._selected_ids.clear()
            self._state.update(images=[], current={}, boxes=[], labeled=False, index=-1, canUndo=False, canRedo=False,
                               selectedCount=0, selectedIndices=[], categoryName="object")
        self._images_model.update(self._state["images"])
        try:
            self._state["cards"] = self.registry.cards()
        except Exception as e:
            self._state["error"] = f"Cannot read dataset registry: {e}"
        self.changed.emit()

    def start(self, kind, root, operation):
        if self._state["busy"]:
            return
        self._state.update(busy=True, error="", status="Starting…")
        self.pending = (kind, root)
        self.thread = QThread(self)
        self.worker = Worker(operation)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.progress)
        self.worker.succeeded.connect(self.succeeded)
        self.worker.failed.connect(self.failed)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.complete)
        self.thread.start()
        self.changed.emit()

    @Slot(str)
    def progress(self, message):
        self._state["status"] = message
        self.changed.emit()

    @Slot(object)
    def succeeded(self, result):
        kind, root = self.pending
        try:
            self.dataset = Dataset(root)
            self.index = 0 if self.dataset.metadata["images"] else -1
            self._selected_ids = {self.dataset.metadata["images"][0]["id"]} if self.index >= 0 else set()
            self._selection_anchor = next(iter(self._selected_ids), None)
            if kind == "collect":
                self._state["status"] = (f"{result['fetched']} records · {result['duplicates']} duplicate URLs removed · "
                                         f"{result['saved']} saved · {result['failed']} failed · shortfall {result['shortfall']}")
            else:
                self._state["status"] = f"Saved {len(result['annotations'])} boxes across {len(result['images'])} images"
                try:
                    self.registry.register(self.dataset)
                except Exception as e:
                    self._state["error"] = f"Annotations saved, but registration failed. Retry registration: {e}"
        except Exception as e:
            self._state["error"] = str(e)
        self.refresh()

    @Slot(str)
    def failed(self, error):
        self._state.update(error=error, status="Operation failed; correct the problem and retry")
        self.changed.emit()

    @Slot()
    def complete(self):
        self._state["busy"] = False
        self.thread.deleteLater()
        self.thread = self.worker = None
        self.changed.emit()

    @Slot(str)
    def navigate(self, page):
        if self._state["busy"]:
            return
        if page == "collect" and self._state["page"] != "collect":
            self.dataset = None
            self.index = -1
            self._state.update(error="", status="")
        if page == "editor":
            if not self.dataset or not self.dataset.labeled:
                return
            try:
                self.registry.register(self.dataset)
            except Exception as e:
                self.failed(f"Cannot register dataset: {e}")
                return
            self.index = 0 if self.dataset.metadata["images"] else -1
        self._state["page"] = page
        self.refresh()

    @Slot(str, str, str, str)
    def search(self, name, count, root, queries):
        if self._state["busy"]:
            return
        try:
            if not root.strip():
                raise ValueError("Choose a save folder")
            count = int(count)
            queries = lines(queries)
            if count < 1 or not queries or not name.strip():
                raise ValueError("Enter a dataset name, positive count, and queries")
            self.start("collect", root, lambda progress: collect(root, name, queries, count,
                       self.client_factory() if self.client_factory else None, progress))
        except Exception as e:
            self.failed(str(e))

    @Slot(str)
    @Slot(str, str)
    def autoLabel(self, prompts, class_name="object"):
        if not self.dataset or self._state["busy"]:
            return
        root = str(self.dataset.root)
        self.start("label", root, lambda progress: label(root, lines(prompts), factory=self.inference_factory,
                   score_threshold=float(os.environ.get("AUTO_LABELER_SCORE_THRESHOLD") or os.environ.get("SCREW_SCORE_THRESHOLD", ".5")),
                   nms_threshold=float(os.environ.get("AUTO_LABELER_NMS_THRESHOLD") or os.environ.get("SCREW_NMS_THRESHOLD", ".5")), progress=progress, class_name=class_name))

    @Slot(int)
    def select(self, index):
        if not self._state["busy"] and self.dataset and 0 <= index < len(self.dataset.metadata["images"]):
            self.index = index
            self._selected_ids = {self.dataset.metadata["images"][index]["id"]}
            self._selection_anchor = next(iter(self._selected_ids))
            self.refresh()

    @Slot(int, bool, bool)
    def reviewSelect(self, index, control, shift):
        if self._state["busy"] or not self.dataset or not 0 <= index < len(self.dataset.metadata["images"]):
            return
        images = self.dataset.metadata["images"]
        image_id = images[index]["id"]
        if shift:
            anchor = next((n for n, item in enumerate(images) if item["id"] == self._selection_anchor), index)
            interval = {item["id"] for item in images[min(anchor, index):max(anchor, index)+1]}
            self._selected_ids = self._selected_ids | interval if control else interval
        elif control:
            self._selected_ids.symmetric_difference_update({image_id})
            self._selection_anchor = image_id
        else:
            self._selected_ids = {image_id}
            self._selection_anchor = image_id
        self.index = index
        self.refresh()

    @Slot(str)
    def openDataset(self, root):
        if self._state["busy"]:
            return
        try:
            dataset = Dataset(root)
            if not dataset.labeled:
                raise ValueError("No annotations.coco.json found")
            self.dataset = dataset
            self.index = 0 if dataset.metadata["images"] else -1
            self._selected_ids = {dataset.metadata["images"][0]["id"]} if self.index >= 0 else set()
            self._state.update(page="editor", error="", status="")
            self.refresh()
        except Exception as e:
            self.failed(f"Cannot open {root}: {e}")

    def edit(self, operation):
        if not self.dataset or self._state["busy"]:
            return
        try:
            operation()
            self._state.update(error="", status="Saved")
        except Exception as e:
            self._state["error"] = f"Save failed: {e}"
        self.refresh()

    @Slot(int, float, float, float, float)
    @Slot(int, float, float, float, float, str)
    def saveBox(self, box_id, x, y, width, height, color=None):
        if self.index >= 0:
            self.edit(lambda: self.dataset.edit_box(self.dataset.metadata["images"][self.index]["id"], box_id, [x, y, width, height], color))

    @Slot(int)
    def deleteBox(self, box_id):
        self.edit(lambda: self.dataset.delete_box(box_id))

    @Slot()
    def undo(self):
        self.edit(lambda: self.dataset.history())

    @Slot()
    def redo(self):
        self.edit(lambda: self.dataset.history(redo=True))

    @Slot()
    def deleteImage(self):
        if self.index >= 0:
            self.edit(lambda: self.dataset.delete_image(self.dataset.metadata["images"][self.index]["id"]))

    @Slot()
    def deleteSelectedImages(self):
        if self.dataset and self._selected_ids:
            current_id = self.dataset.metadata["images"][self.index]["id"] if self.index >= 0 else None
            self.edit(lambda: self.dataset.delete_images(self._selected_ids))
            remaining = self.dataset.metadata["images"]
            if current_id is not None:
                self.index = next((n for n, image in enumerate(remaining) if image["id"] == current_id), min(self.index, len(remaining)-1))
            self.refresh()

    @Slot(str, result=str)
    def localPath(self, url):
        return QUrl(url).toLocalFile()
