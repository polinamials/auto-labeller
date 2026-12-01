from __future__ import annotations

import math
import copy
import os
import sys
from functools import lru_cache
from PIL import Image

from .storage import Dataset, box_color, coco_image, timestamp


def iou(a, b):
    intersection = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    union = (a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - intersection
    return intersection / union if union > 0 else 0


def suppress(candidates, width, height, score_threshold=.5, nms_threshold=.5):
    if not 0 <= score_threshold <= 1 or not 0 <= nms_threshold <= 1:
        raise ValueError("Thresholds must be between zero and one")
    valid = []
    for box, score in candidates:
        if len(box) != 4 or not all(math.isfinite(float(x)) for x in [*box, score]) or score < score_threshold:
            continue
        x1, y1, x2, y2 = box
        box = [max(0, min(width, x1)), max(0, min(height, y1)), max(0, min(width, x2)), max(0, min(height, y2))]
        if box[2] > box[0] and box[3] > box[1]:
            valid.append((box, float(score)))
    kept = []
    for candidate in sorted(valid, key=lambda x: x[1], reverse=True):
        if all(iou(candidate[0], b) <= nms_threshold for b, _ in kept):
            kept.append(candidate)
    return kept


def sam3_stage(message):
    print(f"[SAM 3] {message}", file=sys.stderr, flush=True)


@lru_cache(maxsize=1)
def load_sam3_dependencies():
    """Initialize native imports before Qt starts; model weights remain lazy.

    The CLI calls this on the main thread before importing PySide6. Workers reuse
    the same classes, avoiding first-time Triton loading inside a live QThread.
    """
    sam3_stage("Importing PyTorch")
    import torch
    sam3_stage("Importing SAM 3 from Transformers")
    from transformers import Sam3Model, Sam3Processor
    # Preload point-prompt native dependencies before the GUI starts as well.
    from transformers import Sam3TrackerModel, Sam3TrackerProcessor
    return torch, Sam3Model, Sam3Processor


class Sam3:
    """Load once per run; credentials stay in Hugging Face's cache or HF_TOKEN."""
    def __init__(self, device=None, model_id="facebook/sam3", dtype=None):
        torch, Sam3Model, Sam3Processor = load_sam3_dependencies()
        self.torch = torch
        self.device = device or os.environ.get("AUTO_LABELER_DEVICE") or os.environ.get("SCREW_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
        # Keep CUDA memory use practical; retain full precision for CPU inference.
        dtype = dtype or os.environ.get("AUTO_LABELER_DTYPE") or os.environ.get("SCREW_DTYPE") or ("float16" if self.device.startswith("cuda") else "float32")
        self.stage(f"Loading processor for {model_id}")
        self.processor = Sam3Processor.from_pretrained(model_id)
        self.stage(f"Loading model weights ({dtype}); downloads may occur if not cached")
        self.model = Sam3Model.from_pretrained(model_id, dtype=getattr(torch, dtype))
        self.stage(f"Moving model to {self.device}")
        self.model = self.model.to(self.device).eval()
        self.stage("Model ready")

    stage = staticmethod(sam3_stage)

    def predict(self, image, prompt=None, example=None):
        self.stage("Preprocessing image and text")
        geometry = {"input_boxes": [[example]], "input_boxes_labels": [[1]]} if example else {}
        inputs = self.processor(images=image, text=prompt or None, return_tensors="pt", **geometry).to(self.device)
        # Geometry inputs default to float32 too. They must match a half-precision
        # geometry encoder, while integer token IDs and labels keep their dtype.
        for key, value in inputs.items():
            if self.torch.is_tensor(value) and value.is_floating_point():
                inputs[key] = value.to(self.model.dtype)
        with self.torch.inference_mode():
            self.stage("Running model forward pass")
            outputs = self.model(**inputs)
        self.stage("Postprocessing detections")
        result = self.processor.post_process_object_detection(
            outputs, threshold=0.0, target_sizes=inputs["original_sizes"].tolist())[0]
        candidates = list(zip(result["boxes"].detach().cpu().tolist(), result["scores"].detach().cpu().tolist()))
        self.stage("Prediction complete")
        return candidates


class Sam3Point:
    """The SAM 3 tracker selects one object from an actual positive point prompt."""
    def __init__(self, device=None, model_id="facebook/sam3", dtype=None):
        torch, _, _ = load_sam3_dependencies()
        from transformers import Sam3TrackerModel, Sam3TrackerProcessor
        self.torch = torch
        self.device = device or os.environ.get("AUTO_LABELER_DEVICE") or os.environ.get("SCREW_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
        dtype = dtype or os.environ.get("AUTO_LABELER_DTYPE") or os.environ.get("SCREW_DTYPE") or ("float16" if self.device.startswith("cuda") else "float32")
        sam3_stage("Loading SAM 3 click-selection processor and weights")
        self.processor = Sam3TrackerProcessor.from_pretrained(model_id)
        self.model = Sam3TrackerModel.from_pretrained(model_id, dtype=getattr(torch, dtype)).to(self.device).eval()

    def predict_point(self, image, point):
        inputs = self.processor(images=image, input_points=[[[point]]], input_labels=[[[1]]], return_tensors="pt").to(self.device)
        inputs["pixel_values"] = inputs["pixel_values"].to(self.model.dtype)
        sam3_stage("Selecting object from a positive click")
        with self.torch.inference_mode():
            outputs = self.model(**inputs)
        masks = self.processor.post_process_masks(outputs.pred_masks.float().cpu(), inputs["original_sizes"])[0][0]
        scores = outputs.iou_scores[0, 0].detach().float().cpu()
        x, y = min(image.width-1, int(point[0])), min(image.height-1, int(point[1]))
        # Prefer a high-quality mask that contains the positive click.
        for index in scores.argsort(descending=True).tolist():
            mask = masks[index]
            if not mask[y, x]:
                continue
            positions = mask.nonzero()
            if not positions.numel():
                continue
            y1, x1 = positions.min(dim=0).values.tolist()
            y2, x2 = positions.max(dim=0).values.tolist()
            return [([x1, y1, x2+1, y2+1], max(0., float(scores[index])))]
        return []


class StubInference:
    """Deterministic test backend; never selected by default."""
    def __init__(self):
        self.calls = []

    def predict(self, image, prompt=None, example=None):
        self.calls.append((image.size, prompt))
        if example:
            return [(example, .95)]
        if image.getpixel((0, 0))[0] < 30:
            return []
        w, h = image.size
        return [([w*.1, h*.1, w*.6, h*.7], .95), ([w*.11, h*.11, w*.61, h*.71], .7)]

    def predict_point(self, image, point):
        x, y = point
        return [([max(0, x-10), max(0, y-10), min(image.width, x+10), min(image.height, y+10)], .95)]


def label(root, prompts, factory=Sam3, score_threshold=.5, nms_threshold=.5, progress=lambda _: None, class_name="object", image_ids=None):
    if not prompts:
        raise ValueError("Enter at least one SAM 3 prompt")
    class_name = class_name.strip()
    if not class_name:
        raise ValueError("Enter an object class name")
    dataset = Dataset(root)
    if not dataset.metadata["images"]:
        raise ValueError("At least one image is required")
    selected = {image["id"] for image in dataset.metadata["images"]} if image_ids is None else set(image_ids)
    known = {image["id"] for image in dataset.metadata["images"]}
    if not selected or not selected <= known:
        raise ValueError("Select at least one valid image to auto-label")
    progress("Loading SAM 3…")
    model = factory()
    coco = copy.deepcopy(dataset.coco) if dataset.coco else {"images": [coco_image(i) for i in dataset.metadata["images"]], "annotations": []}
    next_id = max(coco.get("next_annotation_id", 1), max((a["id"] for a in coco["annotations"]), default=0)+1)
    coco.update(categories=[{"id": 1, "name": class_name}], labeling={"prompts": prompts, "image_ids": sorted(selected), "score_threshold": score_threshold, "nms_threshold": nms_threshold})
    coco["annotations"] = [a for a in coco["annotations"] if a["image_id"] not in selected]
    targets = [image for image in dataset.metadata["images"] if image["id"] in selected]
    for index, image in enumerate(targets, 1):
        candidates = []
        with Image.open(dataset.root / image["filename"]) as pil:
            pil = pil.convert("RGB")
            for prompt_index, prompt in enumerate(prompts, 1):
                progress(f"Labeling image {index}/{len(targets)} · prompt {prompt_index}/{len(prompts)}")
                candidates.extend(model.predict(pil, prompt))
        for (x1, y1, x2, y2), score in suppress(candidates, image["width"], image["height"], score_threshold, nms_threshold):
            w, h = x2-x1, y2-y1
            coco["annotations"].append({"id": next_id, "image_id": image["id"], "category_id": 1,
                                        "bbox": [x1, y1, w, h], "area": w*h, "iscrowd": 0, "score": score,
                                        "color": box_color([a for a in coco["annotations"] if a["image_id"] == image["id"]])})
            next_id += 1
    coco["next_annotation_id"] = next_id
    progress("Saving annotations…")
    coco["updated_at"] = timestamp()
    return dataset.save_coco(coco)


def visual_label(root, image_id, geometry, kind, factory, prompt="", class_name="object", progress=lambda _: None):
    dataset = Dataset(root)
    image = next(i for i in dataset.metadata["images"] if i["id"] == image_id)
    if kind not in ("point", "example") or not all(math.isfinite(float(v)) for v in geometry):
        raise ValueError("Invalid visual prompt")
    if kind == "point":
        if len(geometry) != 2 or not (0 <= geometry[0] < image["width"] and 0 <= geometry[1] < image["height"]):
            raise ValueError("Click inside the image")
    elif len(geometry) != 4 or not (0 <= geometry[0] < geometry[2] <= image["width"] and 0 <= geometry[1] < geometry[3] <= image["height"]):
        raise ValueError("Draw an example box inside the image")
    progress("Loading SAM 3 click selection…" if kind == "point" else "Loading SAM 3 visual examples…")
    model = factory()
    with Image.open(dataset.root / image["filename"]) as source:
        source = source.convert("RGB")
        progress("Selecting object…" if kind == "point" else "Finding objects matching the example…")
        candidates = model.predict_point(source, geometry) if kind == "point" else model.predict(source, prompt or None, example=geometry)
    candidates = suppress(candidates, image["width"], image["height"], 0. if kind == "point" else .5)
    if not candidates:
        raise ValueError("No object found. Try another click, a tighter example box, or a text prompt.")
    dataset.ensure_annotations(class_name)
    annotations = copy.deepcopy(dataset.coco["annotations"])
    next_id = max(dataset.coco.get("next_annotation_id", 1), max((a["id"] for a in annotations), default=0)+1)
    for box, score in candidates:
        x1, y1, x2, y2 = box
        # An existing matching box already represents this object.
        if any(iou(box, [a["bbox"][0], a["bbox"][1], a["bbox"][0]+a["bbox"][2], a["bbox"][1]+a["bbox"][3]]) > .95 for a in annotations if a["image_id"] == image_id):
            continue
        annotations.append({"id": next_id, "image_id": image_id, "category_id": 1, "bbox": [x1,y1,x2-x1,y2-y1],
                            "area": (x2-x1)*(y2-y1), "iscrowd": 0, "score": score,
                            "color": box_color([a for a in annotations if a["image_id"] == image_id])})
        next_id += 1
    dataset.coco["next_annotation_id"] = next_id
    dataset.commit(annotations)
    return dataset.coco
