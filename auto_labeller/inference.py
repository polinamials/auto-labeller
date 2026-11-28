from __future__ import annotations

import math
import os
import sys
from functools import lru_cache
from PIL import Image

from .storage import Dataset, atomic_json, box_color, timestamp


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

    def predict(self, image, prompt):
        self.stage("Preprocessing image and text")
        inputs = self.processor(images=image, text=prompt, return_tensors="pt").to(self.device)
        if "pixel_values" in inputs:
            inputs["pixel_values"] = inputs["pixel_values"].to(self.model.dtype)
        with self.torch.inference_mode():
            self.stage("Running model forward pass")
            outputs = self.model(**inputs)
        self.stage("Postprocessing detections")
        result = self.processor.post_process_object_detection(
            outputs, threshold=0.0, target_sizes=inputs["original_sizes"].tolist())[0]
        candidates = list(zip(result["boxes"].detach().cpu().tolist(), result["scores"].detach().cpu().tolist()))
        self.stage("Prediction complete")
        return candidates


class StubInference:
    """Deterministic test backend; never selected by default."""
    def __init__(self):
        self.calls = []

    def predict(self, image, prompt):
        self.calls.append((image.size, prompt))
        if image.getpixel((0, 0))[0] < 30:
            return []
        w, h = image.size
        return [([w*.1, h*.1, w*.6, h*.7], .95), ([w*.11, h*.11, w*.61, h*.71], .7)]


def label(root, prompts, factory=Sam3, score_threshold=.5, nms_threshold=.5, progress=lambda _: None, class_name="object"):
    if not prompts:
        raise ValueError("Enter at least one SAM 3 prompt")
    class_name = class_name.strip()
    if not class_name:
        raise ValueError("Enter an object class name")
    dataset = Dataset(root)
    if dataset.labeled:
        raise ValueError("Dataset is already labeled; use the annotation editor")
    if not dataset.metadata["images"]:
        raise ValueError("At least one image is required")
    progress("Loading SAM 3…")
    model = factory()
    coco = {"images": [], "annotations": [], "categories": [{"id": 1, "name": class_name}], "updated_at": timestamp(),
            "labeling": {"prompts": prompts, "score_threshold": score_threshold, "nms_threshold": nms_threshold}}
    for index, image in enumerate(dataset.metadata["images"], 1):
        coco["images"].append({"id": image["id"], "file_name": image["filename"], "width": image["width"], "height": image["height"]})
        candidates = []
        with Image.open(dataset.root / image["filename"]) as pil:
            pil = pil.convert("RGB")
            for prompt_index, prompt in enumerate(prompts, 1):
                progress(f"Labeling image {index}/{len(dataset.metadata['images'])} · prompt {prompt_index}/{len(prompts)}")
                candidates.extend(model.predict(pil, prompt))
        for (x1, y1, x2, y2), score in suppress(candidates, image["width"], image["height"], score_threshold, nms_threshold):
            w, h = x2-x1, y2-y1
            coco["annotations"].append({"id": len(coco["annotations"])+1, "image_id": image["id"], "category_id": 1,
                                        "bbox": [x1, y1, w, h], "area": w*h, "iscrowd": 0, "score": score,
                                        "color": box_color([a for a in coco["annotations"] if a["image_id"] == image["id"]])})
    coco["next_annotation_id"] = len(coco["annotations"])+1
    progress("Saving annotations…")
    coco["updated_at"] = timestamp()
    atomic_json(dataset.root / "annotations.coco.json", coco)
    return coco
