#!/usr/bin/env python3
"""Load real SAM 3 and run one prediction without dataset changes.

Uses the normal Hugging Face cache/login and may download weights. A synthetic
image checks execution only; it does not check detection quality. By default Qt
is not loaded; --qt-worker checks inference inside a running GUI instead.
"""
import argparse
import faulthandler
import importlib.metadata
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auto_labeller.qt_environment import restart_with_bundled_qt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--dtype", choices=("float16", "float32", "bfloat16"), default="float16")
    parser.add_argument("--image", type=Path, help="Optional real image; otherwise use a synthetic RGB image")
    parser.add_argument("--prompt", default="object")
    parser.add_argument("--qt-worker", action="store_true", help="Load weights and predict in a Qt worker with the GUI running")
    geometry = parser.add_mutually_exclusive_group()
    geometry.add_argument("--point", type=float, nargs=2, metavar=("X", "Y"), help="Test a positive point with SAM 3's tracker")
    geometry.add_argument("--example", type=float, nargs=4, metavar=("X1", "Y1", "X2", "Y2"), help="Test a positive example box")
    args = parser.parse_args(argv)
    print(json.dumps({"python": sys.version.split()[0], "device_requested": args.device,
                      "dtype": args.dtype, "packages": {
                          name: importlib.metadata.version(name)
                          for name in ("torch", "torchvision", "transformers", "huggingface-hub", "safetensors")}}),
          flush=True)
    from auto_labeller.inference import load_sam3_dependencies
    load_sam3_dependencies()
    if args.qt_worker:
        result = predict_in_qt_worker(args)
    else:
        result = predict(args)
    print(json.dumps(result), flush=True)
    return 0


def predict(args):
    from PIL import Image
    from auto_labeller.inference import Sam3, Sam3Point
    model = (Sam3Point if args.point else Sam3)(device=args.device, dtype=args.dtype)
    if args.image:
        with Image.open(args.image) as source:
            image = source.convert("RGB")
    else:
        image = Image.new("RGB", (256, 256), "gray")
    candidates = model.predict_point(image, args.point) if args.point else model.predict(image, args.prompt, example=args.example)
    return {"success": True, "model_device": str(model.model.device),
            "candidates": len(candidates), "synthetic_image": args.image is None,
            "prompt_kind": "point" if args.point else "example" if args.example else "text",
            "boxes_above_threshold": [box for box, score in candidates if score >= .5]}


def predict_in_qt_worker(args):
    # Match the CLI: dependencies above were imported before any Qt modules.
    from PySide6.QtCore import QThread, QTimer
    from auto_labeller.app import create_app
    from auto_labeller.backend import Backend, Worker

    with tempfile.TemporaryDirectory(prefix="sam3-qt-check-") as temporary:
        app, engine, backend = create_app(backend=Backend(Path(temporary) / "registry.json"))
        app.setQuitOnLastWindowClosed(False)
        results, errors, ticks = [], [], []
        timer = QTimer()
        timer.setInterval(50)
        timer.timeout.connect(lambda: ticks.append(1))
        timer.start()
        thread = QThread()
        worker = Worker(lambda _: predict(args))
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(results.append)
        worker.failed.connect(errors.append)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(app.quit)
        QTimer.singleShot(0, thread.start)
        app.exec()
        # The event loop exits only once the worker thread has finished.
        thread.wait()
        timer.stop()
        if errors:
            raise RuntimeError(errors[0])
        if not results:
            raise RuntimeError("Qt inference finished without a result")
        if not ticks:
            raise RuntimeError("The Qt event loop did not respond during inference")
        engine.deleteLater()
        app.processEvents()
        return {**results[0], "qt_worker": True, "event_loop_ticks": len(ticks)}


if __name__ == "__main__":
    restart_with_bundled_qt()
    faulthandler.enable()
    raise SystemExit(main())
