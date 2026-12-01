from __future__ import annotations

from pathlib import Path
import copy
import os

from PySide6.QtCore import QObject, Property, QStandardPaths, QThread, QUrl, Signal, Slot

from .collection import add_images, lines, prompts as split_prompts
from .inference import Sam3, Sam3Point, StubInference, label, visual_label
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
        self._view = self.default_view()
        self._visible_images = []
        self._state = {"page": "main", "busy": False, "status": "", "error": "", "images": [], "cards": [],
                       "current": {}, "boxes": [], "labeled": False, "canUndo": False, "canRedo": False,
                       "index": -1, "selectedCount": 0, "selectedIndices": [], "categoryName": "object",
                       "nextBoxColor": "#65e6b4",
                       "appendMode": False, "collectionName": "", "collectionRoot": "", "collectionRevision": 0,
                       "splitCounts": {"train": 0, "valid": 0, "test": 0},
                       "stub": self.inference_factory is StubInference}
        self.thread = None
        self.worker = None
        self.pending = None
        self._history_before = None
        self._split_history = None
        self.refresh()

    @Property("QVariantMap", notify=changed)
    def state(self):
        return self._state

    @Property(QObject, constant=True)
    def imagesModel(self):
        return self._images_model

    @staticmethod
    def default_view():
        return {"sort": "added", "descending": False, "split": "all", "minimum": 0, "maximum": -1, "search": ""}

    @Slot(str, bool, str, int, int, str)
    def setImageView(self, sort, descending, split, minimum, maximum, search):
        if self._state["busy"] or sort not in ("added", "name", "boxes", "resolution") or split not in ("all", "train", "valid", "test"):
            return
        self._view = dict(sort=sort, descending=descending, split=split, minimum=max(0, minimum), maximum=maximum, search=search)
        self.refresh()

    @Slot()
    def resetImageView(self):
        self._view = self.default_view()
        self.refresh()

    @Slot(int)
    def selectVisible(self, index):
        if 0 <= index < len(self._visible_images):
            self.select(self._visible_images[index]["dataset_index"])

    @Slot()
    def selectShown(self):
        if not self._state["busy"]:
            self._selected_ids = {image["id"] for image in self._visible_images}
            self.refresh()

    def refresh(self):
        if self.dataset:
            ids = {item["id"] for item in self.dataset.metadata["images"]}
            self._selected_ids.intersection_update(ids)
            images = []
            for position, item in enumerate(self.dataset.metadata["images"]):
                images.append({**item, "dataset_index": position,
                               "display_name": item.get("original_filename") or item.get("title") or Path(item["filename"]).name,
                               "added_at": item.get("added_at") or self.dataset.metadata.get("created_at", ""), "url": QUrl.fromLocalFile(str(self.dataset.root / item["filename"])).toString(),
                               "box_count": len(self.dataset.boxes(item["id"])), "selected": item["id"] in self._selected_ids})
            view = self._view
            needle = view["search"].strip().casefold()
            visible = [image for image in images
                       if (view["split"] == "all" or image.get("split", "train") == view["split"])
                       and image["box_count"] >= view["minimum"]
                       and (view["maximum"] < 0 or image["box_count"] <= view["maximum"])
                       and (not needle or needle in " ".join(str(image.get(key, "")) for key in
                            ("display_name", "filename", "primary_query", "queries", "creator", "source")).casefold())]
            key = {"added": lambda i: (i["added_at"], i["dataset_index"]),
                   "name": lambda i: (i["display_name"].casefold(), i["dataset_index"]),
                   "boxes": lambda i: (i["box_count"], i["dataset_index"]),
                   "resolution": lambda i: (i["width"] * i["height"], i["dataset_index"])}[view["sort"]]
            visible.sort(key=key, reverse=view["descending"])
            self._selected_ids.intersection_update(image["id"] for image in visible)
            for image in images:
                image["selected"] = image["id"] in self._selected_ids
            self._visible_images = visible
            self.index = min(self.index, len(images)-1)
            current = images[self.index] if self.index >= 0 else {}
            self._state.update(images=images, current=current, index=self.index,
                               boxes=self.dataset.boxes(current["id"]) if current else [],
                               labeled=self.dataset.labeled, canUndo=bool(self.dataset.undo_stack), canRedo=bool(self.dataset.redo_stack),
                               selectedCount=len(self._selected_ids), selectedIndices=[n for n, i in enumerate(images) if i["selected"]],
                               categoryName=self.dataset.coco["categories"][0]["name"] if self.dataset.coco else "object")
            self._state["splitCounts"] = self.dataset.split_counts
            self._state["nextBoxColor"] = box_color(self._state["boxes"])
        else:
            self._selected_ids.clear()
            self._state.update(images=[], current={}, boxes=[], labeled=False, index=-1, canUndo=False, canRedo=False,
                               selectedCount=0, selectedIndices=[], categoryName="object")
            self._state["splitCounts"] = {"train": 0, "valid": 0, "test": 0}
            self._visible_images = []
        current_id = self._state["current"].get("id")
        self._state.update(imageView=dict(self._view), visibleCount=len(self._visible_images),
                           visibleIndex=next((n for n, i in enumerate(self._visible_images) if i["id"] == current_id), -1),
                           maxBoxCount=max((i["box_count"] for i in self._state["images"]), default=0))
        self._images_model.update(self._visible_images)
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
        self._history_before = None
        self._split_history = (copy.deepcopy(self.dataset.undo_stack), copy.deepcopy(self.dataset.redo_stack)) if self.dataset and kind == "split" else None
        if self.dataset and kind in ("label", "visual"):
            self._history_before = (copy.deepcopy((self.dataset.coco or {}).get("annotations", [])),
                                    copy.deepcopy(self.dataset.undo_stack))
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
            previous_ids = set(self._selected_ids)
            current_id = self._state["current"].get("id")
            self.dataset = Dataset(root)
            images = self.dataset.metadata["images"]
            self.index = next((n for n, image in enumerate(images) if image["id"] == current_id), 0 if images else -1)
            self._selected_ids = previous_ids
            self._selection_anchor = next(iter(self._selected_ids), None)
            if kind == "collect":
                self._view = self.default_view()
                self._selected_ids = set(result["added_ids"])
                if result["added_ids"]:
                    self.index = next(n for n, image in enumerate(images) if image["id"] == result["added_ids"][0])
                self._selection_anchor = next(iter(self._selected_ids), None)
                self._state.update(page="workspace", appendMode=False,
                                   status=f"Added {result['saved']} images · {result['duplicates']} duplicates skipped · {result['failed']} failed")
            elif kind == "split":
                if self._split_history:
                    self.dataset.undo_stack, self.dataset.redo_stack = self._split_history
                counts = self.dataset.split_counts
                self._state["status"] = f"Split saved · Train {counts['train']} · Valid {counts['valid']} · Test {counts['test']}"
            else:
                if self._history_before:
                    annotations, history = self._history_before
                    self.dataset.undo_stack = history + [annotations]
                self._state["status"] = "Saved annotations · Undo is available"
            try:
                self.registry.register(self.dataset)
            except Exception as e:
                self._state["error"] = f"Dataset saved, but registration failed: {e}"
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
        if page == "collect":
            self.dataset = None
            self.index = -1
            self._state.update(error="", status="", appendMode=False, collectionName="", collectionRoot="",
                               collectionRevision=self._state["collectionRevision"]+1)
        if page in ("review", "editor", "workspace"):
            page = "workspace"
            if not self.dataset:
                return
            try:
                self.registry.register(self.dataset)
            except Exception as e:
                self.failed(f"Cannot register dataset: {e}")
                return
            self.index = 0 if self.dataset.metadata["images"] else -1
        self._state["page"] = page
        self.refresh()

    @Slot()
    def addMoreImages(self):
        if self.dataset and not self._state["busy"]:
            self._state.update(page="collect", appendMode=True, collectionName=self.dataset.metadata["name"],
                               collectionRoot=str(self.dataset.root), error="", status="",
                               collectionRevision=self._state["collectionRevision"]+1)
            self.refresh()

    @Slot()
    def cancelCollection(self):
        if not self._state["busy"]:
            self._state.update(page="workspace" if self.dataset else "main", appendMode=False)
            self.refresh()

    @Slot(str, str, str, str, str, bool, bool)
    def importImages(self, name, count, root, queries, local_folder, use_web, use_local):
        if self._state["busy"]:
            return
        try:
            if not root.strip():
                raise ValueError("Choose a dataset save folder")
            if not use_web and not use_local:
                raise ValueError("Choose at least one image source")
            if use_local and not local_folder.strip():
                raise ValueError("Choose a local image folder")
            query_list = lines(queries) if use_web else []
            if use_web and not query_list:
                raise ValueError("Enter at least one Openverse query")
            if self._state["appendMode"]:
                root, name = str(self.dataset.root), self.dataset.metadata["name"]
            elif (Path(root).expanduser() / "metadata.json").exists():
                raise ValueError("That folder already contains a dataset. Open it from Manage Datasets and use Add Images.")
            self.start("collect", root, lambda progress: add_images(root, name, query_list, int(count) if use_web else 0,
                       local_folder if use_local else None, self.client_factory() if self.client_factory else None, progress))
        except Exception as e:
            self.failed(str(e))

    @Slot(str, str, str, str)
    def search(self, name, count, root, queries):
        self.importImages(name, count, root, queries, "", True, False)

    @Slot(str)
    @Slot(str, str)
    @Slot(str, str, str)
    def autoLabel(self, prompts, class_name="object", scope="all"):
        if not self.dataset or self._state["busy"]:
            return
        root = str(self.dataset.root)
        try:
            if scope == "selected":
                image_ids = set(self._selected_ids)
            elif scope == "visible":
                image_ids = {image["id"] for image in self._visible_images}
            elif scope == "current":
                image_ids = {self.dataset.metadata["images"][self.index]["id"]} if self.index >= 0 else set()
            elif scope == "all":
                image_ids = {image["id"] for image in self.dataset.metadata["images"]}
            else:
                raise ValueError("Choose a valid auto-label scope")
            if not image_ids:
                raise ValueError("Select at least one image to auto-label")
            if not split_prompts(prompts) or not class_name.strip():
                raise ValueError("Enter SAM 3 prompts and an object class")
        except Exception as e:
            self.failed(str(e))
            return
        self.start("label", root, lambda progress: label(root, split_prompts(prompts), factory=self.inference_factory,
                   score_threshold=float(os.environ.get("AUTO_LABELER_SCORE_THRESHOLD") or os.environ.get("SCREW_SCORE_THRESHOLD", ".5")),
                   nms_threshold=float(os.environ.get("AUTO_LABELER_NMS_THRESHOLD") or os.environ.get("SCREW_NMS_THRESHOLD", ".5")), progress=progress, class_name=class_name, image_ids=image_ids))

    def _visual_label(self, kind, geometry, prompt, class_name):
        if not self.dataset or self.index < 0 or self._state["busy"]:
            return
        if not class_name.strip():
            self.failed("Enter an object class")
            return
        image_id = self.dataset.metadata["images"][self.index]["id"]
        root = str(self.dataset.root)
        factory = (StubInference if self.inference_factory is StubInference else Sam3Point) if kind == "point" else self.inference_factory
        self.start("visual", root, lambda progress: visual_label(root, image_id, geometry, kind, factory,
                   split_prompts(prompt)[0] if split_prompts(prompt) else "", class_name, progress))

    @Slot(float, float, str)
    def samClick(self, x, y, class_name):
        self._visual_label("point", [x, y], "", class_name)

    @Slot(float, float, float, float, str, str)
    def samExample(self, x, y, width, height, prompt, class_name):
        self._visual_label("example", [x, y, x+width, y+height], prompt, class_name)

    @Slot(str, str)
    def setSplit(self, split, scope):
        if not self.dataset or self._state["busy"]:
            return
        ids = {self._state["current"]["id"]} if scope == "current" and self.index >= 0 else set(self._selected_ids) if scope == "selected" else set()
        if not ids:
            self.failed("Select at least one image to change its split")
            return
        root = str(self.dataset.root)
        def operation(progress):
            progress("Moving images and saving split annotations…")
            return Dataset(root).set_splits({image_id: split for image_id in ids})
        self.start("split", root, operation)

    @Slot(str, str, str, str, str)
    def autoSplit(self, mode, train, valid, test, seed):
        if not self.dataset or self._state["busy"]:
            return
        root = str(self.dataset.root)
        def operation(progress):
            progress("Splitting dataset and saving annotations…")
            return Dataset(root).auto_split(mode, [train, valid, test], int(seed))
        self.start("split", root, operation)

    @Slot(int)
    def select(self, index):
        if not self._state["busy"] and self.dataset and 0 <= index < len(self.dataset.metadata["images"]):
            self.index = index
            self._selected_ids = {self.dataset.metadata["images"][index]["id"]}
            self._selection_anchor = next(iter(self._selected_ids))
            self.refresh()

    @Slot(int, bool, bool)
    def reviewSelect(self, index, control, shift):
        if self._state["busy"] or not self.dataset or not 0 <= index < len(self._visible_images):
            return
        images = self._visible_images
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
        self.index = images[index]["dataset_index"]
        self.refresh()

    @Slot(str)
    def openDataset(self, root):
        if self._state["busy"]:
            return
        try:
            dataset = Dataset(root)
            self.dataset = dataset
            self._view = self.default_view()
            self.index = 0 if dataset.metadata["images"] else -1
            self._selected_ids = {dataset.metadata["images"][0]["id"]} if self.index >= 0 else set()
            self._state.update(page="workspace", error="", status="", appendMode=False)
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
    @Slot(int, float, float, float, float, str, str)
    def saveBox(self, box_id, x, y, width, height, color=None, class_name=None):
        if self.index >= 0:
            def operation():
                self.dataset.ensure_annotations(class_name or "object")
                self.dataset.edit_box(self.dataset.metadata["images"][self.index]["id"], box_id, [x, y, width, height], color)
            self.edit(operation)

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
