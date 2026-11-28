"""Run after the stub suite: real Openverse collection and real Hugging Face SAM 3."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auto_labeller.collection import collect
from auto_labeller.inference import Sam3, label
from auto_labeller.storage import Dataset, Registry, atomic_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("verification/live-dataset"))
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--dtype", default="float16")
    parser.add_argument("--reuse-images", action="store_true")
    args = parser.parse_args()
    report = {"started_utc": datetime.now(timezone.utc).isoformat(), "device_requested": args.device,
              "dtype": args.dtype, "prompts": ["screw", "metal screw"], "success": False}
    start = time.monotonic()
    def progress(message):
        print(f"[{time.monotonic()-start:.1f}s] {message}", flush=True)
    try:
        import torch
        import transformers
        from huggingface_hub import get_token
        report.update(torch=torch.__version__, transformers=transformers.__version__, cuda_available=torch.cuda.is_available(),
                      hf_credentials_present=bool(get_token()))
        if torch.cuda.is_available():
            report.update(gpu=torch.cuda.get_device_name(), gpu_total_bytes=torch.cuda.get_device_properties(0).total_memory)
        if not args.reuse_images:
            if (args.root / "metadata.json").exists():
                raise ValueError("Smoke folder already exists. Choose a new --root or --reuse-images")
            report["collection"] = collect(args.root, "Live screw smoke test", ["screw", "wood screw"], 4, progress=progress)
        class RecordedSam3(Sam3):
            def __init__(self):
                progress("Loading real Hugging Face SAM 3 processor and weights")
                super().__init__(device=args.device, dtype=args.dtype)
                report["model_device"] = str(self.model.device)
                report["calls"] = []
            def predict(self, image, prompt):
                result = super().predict(image, prompt)
                report["calls"].append({"size": list(image.size), "prompt": prompt, "candidates": len(result),
                                        "above_score_threshold": sum(score >= .5 for _, score in result)})
                progress(f"Real inference complete: {prompt!r}, {len(result)} candidate boxes")
                return result
        coco = label(args.root, report["prompts"], factory=RecordedSam3, progress=progress, class_name="screw")
        dataset = Dataset(args.root)
        assert dataset.coco == coco
        assert len(coco["images"]) == len(dataset.metadata["images"])
        assert len(report["calls"]) == len(coco["images"])*len(report["prompts"])
        image_ids = {i["id"] for i in coco["images"]}
        for a in coco["annotations"]:
            assert a["image_id"] in image_ids and a["category_id"] == 1
            assert a["area"] == a["bbox"][2]*a["bbox"][3] > 0
        Registry(Path("verification/live-registry.json")).register(dataset)
        report.update(success=True, images=len(coco["images"]), boxes=len(coco["annotations"]),
                      zero_detection_images=sum(not dataset.boxes(i["id"]) for i in coco["images"]))
        if torch.cuda.is_available():
            report["peak_cuda_allocated_bytes"] = torch.cuda.max_memory_allocated()
    except Exception as e:
        message = str(e)
        token = os.environ.get("HF_TOKEN")
        if token:
            message = message.replace(token, "[redacted]")
        report.update(error_type=type(e).__name__, error=message)
        progress(f"FAILED: {type(e).__name__}: {message}")
    report["elapsed_seconds"] = round(time.monotonic()-start, 2)
    output = Path("verification") / f"live-{args.device}-{args.dtype}.json"
    atomic_json(output, report)
    print(json.dumps(report, indent=2), flush=True)
    return 0 if report["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
