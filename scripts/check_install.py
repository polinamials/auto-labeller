#!/usr/bin/env python3
"""Check installed pins, SAM 3 imports, Qt/QML resources, and the chosen runtime.

Does not download a model or need Hugging Face authentication. CUDA profiles
require a visible GPU; kernel errors fail the check instead of falling back.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.install import PROFILES


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES)
    args = parser.parse_args(argv)
    # This check is deliberately headless; it does not alter the launcher's env.
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QT_QUICK_BACKEND"] = "software"
    try:
        from packaging.requirements import Requirement
        for path in (ROOT / "requirements.txt", ROOT / "requirements" / f"torch-{args.profile}.txt"):
            for line in path.read_text().splitlines():
                line = line.strip()
                if not line or line.startswith(("#", "--")):
                    continue
                requirement = Requirement(line)
                installed = importlib.metadata.version(requirement.name)
                if installed not in requirement.specifier:
                    raise RuntimeError(f"{requirement.name}: installed {installed}, expected {requirement.specifier}")
        from auto_labeller.inference import load_sam3_dependencies
        torch, Sam3Model, Sam3Processor = load_sam3_dependencies()
        import torchvision
        from PIL import Image
        import requests
        from PySide6.QtCore import QTimer
        from auto_labeller.app import create_app
        from auto_labeller.backend import Backend

        expected = PROFILES[args.profile]
        if torch.version.cuda != expected:
            raise RuntimeError(f"Expected CUDA runtime {expected!r}, found {torch.version.cuda!r}. Install the matching profile in a fresh venv.")
        device = "cpu" if expected is None else "cuda"
        if device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA PyTorch is installed, but the GPU is unavailable. Check the NVIDIA driver and GPU access (including sandbox/container restrictions).")
        # An availability flag alone cannot prove that this wheel supports the GPU.
        matrix = torch.ones((16, 16), device=device)
        product = matrix @ matrix
        if device == "cuda":
            torch.cuda.synchronize()
        if not torch.all(product.cpu() == 16).item():
            raise RuntimeError("PyTorch kernel check returned an unexpected result")
        # Exercise the image operation used by the SAM 3 preprocessing stack.
        torchvision.transforms.functional.to_tensor(Image.new("RGB", (8, 8)))
        with tempfile.TemporaryDirectory(prefix="auto-labeller-install-") as temporary:
            app, engine, backend = create_app(backend=Backend(Path(temporary) / "registry.json"))
            warnings = []
            engine.warnings.connect(lambda messages: warnings.extend(message.toString() for message in messages))
            QTimer.singleShot(150, app.quit)
            app.exec()
            if warnings:
                raise RuntimeError("QML check failed: " + "; ".join(warnings))
            assert engine.rootObjects(), "QML did not load"
            engine.deleteLater()
            app.processEvents()
        report = {"profile": args.profile, "torch": torch.__version__, "torchvision": torchvision.__version__,
                  "cuda_runtime": torch.version.cuda, "device": torch.cuda.get_device_name() if device == "cuda" else "cpu",
                  "sam3_imports": True, "tensor_kernel": True, "qml": True}
        print(json.dumps(report, indent=2))
        return 0
    except Exception as error:
        print(f"Dependency check failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    from auto_labeller.qt_environment import restart_with_bundled_qt
    restart_with_bundled_qt()
    raise SystemExit(main())
