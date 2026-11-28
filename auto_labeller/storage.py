from __future__ import annotations

import copy
import colorsys
import json
import os
import random
import re
from pathlib import Path
import tempfile
from datetime import datetime, timezone


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def box_color(annotations):
    hues = []
    for annotation in annotations:
        color = annotation.get("color", "")
        if re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            hues.append(colorsys.rgb_to_hsv(*(int(color[i:i+2], 16) / 255 for i in (1, 3, 5)))[0])
        else:
            hues.append((annotation["id"] * .61803398875) % 1)
    hues.sort()
    if hues:
        start, end = max(zip(hues, hues[1:] + [hues[0] + 1]), key=lambda pair: pair[1] - pair[0])
        hue = (start + (end - start) * random.uniform(.4, .6)) % 1
    else:
        hue = random.random()
    return "#" + "".join(f"{round(c * 255):02x}" for c in colorsys.hsv_to_rgb(hue, .65, 1.0))


def dataset_dates(root, metadata, coco=None):
    """Older datasets use the earliest surviving file time as a creation estimate."""
    root = Path(root)
    created = metadata.get("created_at")
    if not created:
        paths = [root / "metadata.json"] + [owned_path(root, i["filename"]) for i in metadata["images"]]
        times = [p.stat().st_mtime for p in paths if p.exists()]
        created = datetime.fromtimestamp(min(times), timezone.utc).isoformat()
    modified = [metadata.get("updated_at", created), (coco or {}).get("updated_at", created)]
    for path in [root / "metadata.json", root / "annotations.coco.json"]:
        if path.exists():
            modified.append(datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat())
    return created, max(modified, key=datetime.fromisoformat)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".json-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def owned_path(root, filename):
    root = Path(root).resolve()
    path = root / filename
    if path.parent != root or path.is_symlink():
        raise ValueError(f"Unsafe dataset filename: {filename}")
    return path


class Dataset:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.recover(self.root)
        self.metadata = read_json(self.root / "metadata.json")
        self.coco = read_json(self.root / "annotations.coco.json") if self.labeled else None
        for image in self.metadata["images"]:
            owned_path(self.root, image["filename"])
        self.undo_stack = []
        self.redo_stack = []

    @property
    def labeled(self):
        return (self.root / "annotations.coco.json").exists()

    @staticmethod
    def recover(root):
        # Roll forward an interrupted image deletion before exposing either JSON file.
        journal = Path(root) / ".delete-journal.json"
        if journal.exists():
            data = read_json(journal)
            atomic_json(Path(root) / "metadata.json", data["metadata"])
            if data["coco"] is not None:
                atomic_json(Path(root) / "annotations.coco.json", data["coco"])
            for filename in data.get("filenames", [data.get("filename")]):
                if filename:
                    owned_path(root, filename).unlink(missing_ok=True)
            journal.unlink()

    def boxes(self, image_id):
        return [a for a in (self.coco or {}).get("annotations", []) if a["image_id"] == image_id]

    def commit(self, annotations):
        new = copy.deepcopy(self.coco)
        new["annotations"] = annotations
        new["updated_at"] = timestamp()
        atomic_json(self.root / "annotations.coco.json", new)
        self.undo_stack.append(copy.deepcopy(self.coco["annotations"]))
        self.redo_stack.clear()
        self.coco = new

    def edit_box(self, image_id, box_id, bbox, color=None):
        if self.coco is None:
            raise ValueError("Label the dataset first")
        image = next(i for i in self.metadata["images"] if i["id"] == image_id)
        x, y, w, h = map(float, bbox)
        import math
        if not all(math.isfinite(v) for v in (x, y, w, h)):
            raise ValueError("Box coordinates must be finite")
        x2, y2 = min(image["width"], x + w), min(image["height"], y + h)
        x, y = max(0., x), max(0., y)
        if x2 <= x or y2 <= y:
            raise ValueError("Box must have positive area inside the image")
        annotations = copy.deepcopy(self.coco["annotations"])
        if box_id < 0:
            # Persist a monotonic counter so deleted IDs are never reassigned after reopening.
            box_id = self.coco.get("next_annotation_id", max((a["id"] for a in annotations), default=0) + 1)
            annotation = {"id": box_id, "image_id": image_id, "category_id": 1, "iscrowd": 0}
            annotation["color"] = color if color and re.fullmatch(r"#[0-9a-fA-F]{6}", color) else box_color(self.boxes(image_id))
            annotations.append(annotation)
        else:
            annotation = next(a for a in annotations if a["id"] == box_id and a["image_id"] == image_id)
        annotation.update(bbox=[x, y, x2-x, y2-y], area=(x2-x)*(y2-y))
        annotation.pop("score", None)
        old_counter = self.coco.get("next_annotation_id")
        self.coco["next_annotation_id"] = max(self.coco.get("next_annotation_id", 1), box_id + 1)
        try:
            self.commit(annotations)
        except Exception:
            if old_counter is None:
                self.coco.pop("next_annotation_id", None)
            else:
                self.coco["next_annotation_id"] = old_counter
            raise
        return box_id

    def delete_box(self, box_id):
        self.commit([a for a in self.coco["annotations"] if a["id"] != box_id])

    def history(self, redo=False):
        source, dest = (self.redo_stack, self.undo_stack) if redo else (self.undo_stack, self.redo_stack)
        if not source:
            return
        new = copy.deepcopy(self.coco)
        new["annotations"] = copy.deepcopy(source[-1])
        new["updated_at"] = timestamp()
        atomic_json(self.root / "annotations.coco.json", new)
        dest.append(self.coco["annotations"])
        source.pop()
        self.coco = new

    def delete_image(self, image_id):
        self.delete_images([image_id])

    def delete_images(self, image_ids):
        image_ids = set(image_ids)
        removed = [i for i in self.metadata["images"] if i["id"] in image_ids]
        if not removed:
            return
        paths = [owned_path(self.root, i["filename"]) for i in removed]
        metadata = copy.deepcopy(self.metadata)
        metadata["created_at"], _ = dataset_dates(self.root, self.metadata, self.coco)
        metadata["updated_at"] = timestamp()
        metadata["images"] = [i for i in metadata["images"] if i["id"] not in image_ids]
        coco = copy.deepcopy(self.coco)
        if coco is not None:
            coco["updated_at"] = metadata["updated_at"]
            coco["images"] = [i for i in coco["images"] if i["id"] not in image_ids]
            coco["annotations"] = [a for a in coco["annotations"] if a["image_id"] not in image_ids]
        atomic_json(self.root / ".delete-journal.json", {"metadata": metadata, "coco": coco, "filenames": [p.name for p in paths]})
        self.recover(self.root)
        self.metadata, self.coco = metadata, coco
        self.undo_stack.clear()
        self.redo_stack.clear()


class Registry:
    def __init__(self, path):
        self.path = Path(path)

    def entries(self):
        return read_json(self.path) if self.path.exists() else []

    def register(self, dataset):
        entry = {"path": str(dataset.root), "name": dataset.metadata["name"], "count": len(dataset.metadata["images"])}
        entries = [e for e in self.entries() if e["path"] != entry["path"]]
        atomic_json(self.path, entries + [entry])

    def cards(self):
        cards = []
        for entry in self.entries():
            entry = dict(entry)
            try:
                dataset = Dataset(entry["path"])
                from PySide6.QtCore import QUrl
                created, updated = dataset_dates(dataset.root, dataset.metadata, dataset.coco)
                entry.update(name=dataset.metadata["name"], count=len(dataset.metadata["images"]), available=dataset.labeled,
                             created_at=created, updated_at=updated,
                             previews=[QUrl.fromLocalFile(str(owned_path(dataset.root, i["filename"]))).toString()
                                       for i in dataset.metadata["images"][:3]])
            except (OSError, ValueError, KeyError):
                entry["available"] = False
                entry.setdefault("previews", [])
                entry.setdefault("created_at", "")
                entry.setdefault("updated_at", "")
            cards.append(entry)
        return cards
