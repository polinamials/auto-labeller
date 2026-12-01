from __future__ import annotations

import copy
import colorsys
import json
import math
import os
import random
import re
from pathlib import Path
import tempfile
from datetime import datetime, timezone

SPLITS = ("train", "valid", "test")
ANNOTATIONS = "_annotations.coco.json"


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
    for path in [root / "metadata.json", root / "annotations.coco.json", *[root / s / ANNOTATIONS for s in SPLITS]]:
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
    relative = Path(filename)
    if (not filename or relative.is_absolute() or "\\" in str(filename) or
        len(relative.parts) not in (1, 2) or any(p in (".", "..") or p.startswith(".") for p in relative.parts) or
        (len(relative.parts) == 2 and relative.parts[0] not in SPLITS) or
        relative.name in (ANNOTATIONS, "annotations.coco.json", "metadata.json")):
        raise ValueError(f"Unsafe dataset filename: {filename}")
    path = root / relative
    if path.is_symlink() or path.parent.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError(f"Unsafe dataset filename: {filename}")
    return path


def split_directory(root, split):
    if split not in SPLITS:
        raise ValueError("Choose Train, Valid, or Test")
    path = Path(root).resolve() / split
    if path.is_symlink() or not path.resolve().is_relative_to(Path(root).resolve()):
        raise ValueError(f"Unsafe split directory: {split}")
    return path


def empty_coco(metadata, class_name="object"):
    return {"images": [coco_image(i) for i in metadata["images"]], "annotations": [],
            "categories": [{"id": 1, "name": class_name}], "next_annotation_id": 1, "updated_at": timestamp()}


class Dataset:
    def __init__(self, root, migrate=True):
        self.root = Path(root).resolve()
        self.recover(self.root)
        self.metadata = read_json(self.root / "metadata.json")
        self._legacy_annotations_name = None
        if self.metadata.get("split_storage"):
            self.coco = copy.deepcopy(self.metadata["annotation_info"])
            self.coco["images"] = [coco_image(i) for i in self.metadata["images"]]
            annotations = []
            for split in SPLITS:
                path = split_directory(self.root, split) / ANNOTATIONS
                if path.exists():
                    data = read_json(path)
                    annotations.extend(data["annotations"])
                elif any(i.get("split") == split for i in self.metadata["images"]):
                    raise FileNotFoundError(f"Missing annotations file: {path}")
            order = {image_id: index for index, image_id in enumerate(self.metadata.get("annotation_order", []))}
            self.coco["annotations"] = sorted(annotations, key=lambda a: (order.get(a["id"], len(order)), a["id"]))
        else:
            legacy = next((self.root / name for name in ("annotations.coco.json", ANNOTATIONS) if (self.root / name).exists()), None)
            self.coco = read_json(legacy) if legacy else None
            self._legacy_annotations_name = legacy.name if legacy else None
        for image in self.metadata["images"]:
            owned_path(self.root, image["filename"])
        self.undo_stack = []
        self.redo_stack = []
        if migrate and not self.metadata.get("split_storage"):
            self.migrate()

    @property
    def labeled(self):
        return self.metadata.get("has_annotations", self.coco is not None)

    @property
    def split_counts(self):
        return {split: sum(i.get("split", "train") == split for i in self.metadata["images"]) for split in SPLITS}

    @staticmethod
    def recover(root):
        # Roll forward multi-file updates before exposing either JSON file.
        for name in (".delete-journal.json", ".update-journal.json"):
            journal = Path(root) / name
            if not journal.exists():
                continue
            data = read_json(journal)
            if data.get("format") == "splits-v1":
                Dataset._recover_split_update(Path(root), data)
                journal.unlink()
                continue
            atomic_json(Path(root) / "metadata.json", data["metadata"])
            if data["coco"] is not None:
                atomic_json(Path(root) / "annotations.coco.json", data["coco"])
            for filename in data.get("filenames", [data.get("filename")]):
                if filename:
                    owned_path(root, filename).unlink(missing_ok=True)
            journal.unlink()

    @staticmethod
    def _recover_split_update(root, data):
        for move in data.get("moves", []):
            source, target = owned_path(root, move["from"]), owned_path(root, move["to"])
            if source.exists():
                if target.exists():
                    raise ValueError(f"Cannot overwrite existing image: {move['to']}")
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(source, target)
            elif not target.exists():
                raise FileNotFoundError(f"Missing image during recovery: {move['from']}")
        metadata, coco = data["metadata"], data["coco"]
        by_id = {i["id"]: i for i in coco["images"]}
        for split in SPLITS:
            directory = split_directory(root, split)
            images = [i for i in metadata["images"] if i["split"] == split]
            if split != "train" and not images and not directory.exists():
                continue
            export = {k: copy.deepcopy(v) for k, v in coco.items() if k not in ("images", "annotations")}
            export["images"] = [{**by_id[i["id"]], "file_name": Path(i["filename"]).name} for i in images]
            ids = {i["id"] for i in images}
            export["annotations"] = [a for a in coco["annotations"] if a["image_id"] in ids]
            atomic_json(directory / ANNOTATIONS, export)
        atomic_json(root / "metadata.json", metadata)
        for filename in data.get("filenames", []):
            owned_path(root, filename).unlink(missing_ok=True)
        for name in data.get("legacy_annotations", []):
            if name not in ("annotations.coco.json", ANNOTATIONS):
                raise ValueError("Invalid legacy annotations path")
            (root / name).unlink(missing_ok=True)

    @staticmethod
    def write_state(root, metadata, coco=None, moves=(), filenames=(), legacy_annotations=()):
        root = Path(root).resolve()
        metadata = copy.deepcopy(metadata)
        coco = copy.deepcopy(coco) if coco is not None else empty_coco(metadata)
        for split in SPLITS:
            split_directory(root, split)
        for image in metadata["images"]:
            if image.get("split") not in SPLITS or Path(image["filename"]).parent.as_posix() != image["split"]:
                raise ValueError("Each image must be stored inside its split directory")
            owned_path(root, image["filename"])
        coco["images"] = [coco_image(i) for i in metadata["images"]]
        ids = {image["id"] for image in metadata["images"]}
        if len(ids) != len(metadata["images"]) or len({i["filename"] for i in metadata["images"]}) != len(ids):
            raise ValueError("Each image must have a unique identifier and file")
        if any(a["image_id"] not in ids for a in coco["annotations"]):
            raise ValueError("Annotations refer to missing images")
        metadata.update(version=2, split_storage=True,
                        annotation_info={k: v for k, v in coco.items() if k not in ("images", "annotations")},
                        annotation_order=[a["id"] for a in coco["annotations"]])
        journal = {"format": "splits-v1", "metadata": metadata, "coco": coco, "moves": list(moves), "filenames": list(filenames), "legacy_annotations": list(legacy_annotations)}
        atomic_json(root / ".update-journal.json", journal)
        Dataset.recover(root)
        return metadata, coco

    def migrate(self):
        metadata = copy.deepcopy(self.metadata)
        metadata["created_at"], _ = dataset_dates(self.root, self.metadata, self.coco)
        metadata["has_annotations"] = self.coco is not None
        moves = []
        for image in metadata["images"]:
            split = image.get("split", "train")
            if split not in SPLITS:
                split = "train"
            old = image["filename"]
            target = self._target_filename(old, split, image["id"])
            image.update(filename=target, split=split)
            if old != target:
                moves.append({"from": old, "to": target})
        legacy = [self._legacy_annotations_name] if self._legacy_annotations_name else []
        self.metadata, self.coco = self.write_state(self.root, metadata, self.coco, moves, legacy_annotations=legacy)

    def _target_filename(self, filename, split, image_id):
        target = f"{split}/{Path(filename).name}"
        if target != filename and owned_path(self.root, target).exists():
            name = Path(filename)
            target = f"{split}/{name.stem}-{image_id}{name.suffix}"
            if owned_path(self.root, target).exists():
                raise ValueError(f"Cannot overwrite existing image: {target}")
        return target

    def save_coco(self, coco):
        metadata = copy.deepcopy(self.metadata)
        metadata.update(has_annotations=True, updated_at=coco.get("updated_at", timestamp()))
        self.metadata, self.coco = self.write_state(self.root, metadata, coco)
        return self.coco

    def set_splits(self, assignments, config=None):
        known = {i["id"] for i in self.metadata["images"]}
        if not assignments or not set(assignments) <= known or any(s not in SPLITS for s in assignments.values()):
            raise ValueError("Select valid images and a split")
        metadata = copy.deepcopy(self.metadata)
        moves = []
        for image in metadata["images"]:
            if image["id"] not in assignments:
                continue
            split = assignments[image["id"]]
            old = image["filename"]
            target = self._target_filename(old, split, image["id"])
            if old != target:
                moves.append({"from": old, "to": target})
            image.update(filename=target, split=split)
        metadata["updated_at"] = timestamp()
        if config is not None:
            metadata["split_config"] = config
        coco = copy.deepcopy(self.coco)
        coco["updated_at"] = metadata["updated_at"]
        self.metadata, self.coco = self.write_state(self.root, metadata, coco, moves)
        return self.split_counts

    def auto_split(self, mode, values, seed=42):
        total = len(self.metadata["images"])
        if not total:
            raise ValueError("Add images before splitting the dataset")
        values = [float(value) for value in values]
        if len(values) != 3 or any(not math.isfinite(v) or v < 0 for v in values):
            raise ValueError("Enter three finite, non-negative split values")
        if mode == "counts":
            if any(not v.is_integer() for v in values) or sum(values) != total:
                raise ValueError(f"Image counts must be whole numbers adding up to {total}")
            counts = [int(v) for v in values]
        elif mode == "ratios":
            weight = sum(values)
            if not math.isfinite(weight) or weight <= 0:
                raise ValueError("Split ratios must have a positive total")
            exact = [total*(v/weight) for v in values]
            counts = [math.floor(v) for v in exact]
            for index in sorted(range(3), key=lambda n: (-(exact[n]-counts[n]), n))[:total-sum(counts)]:
                counts[index] += 1
        else:
            raise ValueError("Choose ratios or image counts")
        ids = [i["id"] for i in self.metadata["images"]]
        random.Random(int(seed)).shuffle(ids)
        assignments, offset = {}, 0
        for split, count in zip(SPLITS, counts):
            assignments.update({image_id: split for image_id in ids[offset:offset+count]})
            offset += count
        return self.set_splits(assignments, {"mode": mode, "values": values, "seed": int(seed)})

    def ensure_annotations(self, class_name="object"):
        if self.coco is None or not self.labeled:
            coco = copy.deepcopy(self.coco) if self.coco else empty_coco(self.metadata)
            coco["categories"] = [{"id": 1, "name": class_name.strip() or "object"}]
            self.save_coco(coco)

    def boxes(self, image_id):
        return [a for a in (self.coco or {}).get("annotations", []) if a["image_id"] == image_id]

    def commit(self, annotations):
        new = copy.deepcopy(self.coco)
        new["annotations"] = annotations
        new["updated_at"] = timestamp()
        previous = copy.deepcopy(self.coco["annotations"])
        self.save_coco(new)
        self.undo_stack.append(previous)
        self.redo_stack.clear()

    def edit_box(self, image_id, box_id, bbox, color=None):
        if self.coco is None or not self.labeled:
            self.ensure_annotations()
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
        previous = self.coco["annotations"]
        self.save_coco(new)
        dest.append(previous)
        source.pop()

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
        self.metadata, self.coco = self.write_state(self.root, metadata, coco, filenames=[p.relative_to(self.root).as_posix() for p in paths])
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
                dataset = Dataset(entry["path"], migrate=False)
                from PySide6.QtCore import QUrl
                created, updated = dataset_dates(dataset.root, dataset.metadata, dataset.coco)
                entry.update(name=dataset.metadata["name"], count=len(dataset.metadata["images"]), available=True,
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


def coco_image(image):
    return {"id": image["id"], "file_name": image["filename"], "width": image["width"], "height": image["height"]}
