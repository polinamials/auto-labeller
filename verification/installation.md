# Dependency installation verification — 2026-11-28

Added shared pinned requirements, CUDA 13.2 / CUDA 12.6 / CPU PyTorch requirement profiles, a standard-library bootstrap installer, and an installation checker. Usage and prerequisites are in [INSTALL.md](../INSTALL.md).

| Check | Result |
| --- | --- |
| CUDA 13 existing environment | Passed pinned-version checks, CUDA matrix multiplication, torchvision image conversion, SAM 3 imports, and headless Qt/QML startup; torch 2.15.0+cu132 / torchvision 0.29.2+cu132 |
| CUDA 12 official dependency resolution | Passed against the official cu126 wheel index |
| CUDA 12 clean installation | Full `scripts/install.py cuda12 --venv .venv-check-cuda12 --with-tests` succeeded in an independent environment |
| CUDA 12 dependency check | Passed `pip check`, pinned-version checks, CUDA kernel execution, torchvision image conversion, SAM 3 imports, and headless QML startup; torch 2.14.1+cu126 / torchvision 0.29.1+cu126 |
| CUDA 12 application and installer tests | 19 passed in 3.75 seconds |
| CUDA 12 real SAM 3 | Native-resolution float16 inference on one known image, with both `screw` and `metal screw` prompts: 5 boxes saved after NMS; 46.72 seconds including loading; peak allocated CUDA memory 2,081,909,760 bytes |
| Installer behavior | Dry-run plans for all three profiles tested from a different working directory, including paths with spaces; no environment created. Runtime mismatch rejected before any install step or file mutation. Four installer tests passed. |
| CPU profile | Matching published CPU wheels and the non-mutating installer plan checked; a fresh CPU install was not performed |

Both GPU checks used the Quadro T1000 on this host. The CUDA 12 stack was exercised through NVIDIA driver's backward compatibility; the actual target machine has not been accessed. Its installer run must pass the same GPU checks. Model smoke inference used the already cached Hugging Face weights, with offline mode enabled. No credentials were written into installer artifacts.

Artifacts:

- [Structured installation results](installation.json)
- [CUDA 12 complete install log](install-cuda12.log)
- [CUDA 12 installed package versions](install-cuda12-environment.txt)
- [CUDA 12 real SAM 3 smoke result](install-cuda12-smoke.json)
- [CUDA 12 smoke COCO output](install-model-cuda12/annotations.coco.json)

The temporary `.venv-check-cuda12` was removed after verification. The working CUDA 13 `.venv` and original live test dataset remain intact.

## Follow-up: Triton import during GUI labeling

The target's crash traceback stopped while loading `triton._C.libtriton` through
Transformers in the labeling QThread, before SAM 3 processor/weight loading. Its
passing installer check imported the SAM 3 classes on the main thread before Qt.
The launcher now uses that same import order and workers reuse cached dependency
classes. Weights and prediction stay in the background worker.

Local checks after this change:

- 22 application/installer tests passed. A new subprocess regression checks that
  SAM 3 is imported before PySide6, then reused successfully in a QThread.
- `scripts/check_sam3.py --device cuda --qt-worker` passed with real cached weights,
  float16, a synthetic RGB image, and a live headless QML window: 200 unfiltered
  candidates, 479 event-loop timer ticks. This checks execution, not detection
  quality. Dataset files were not modified.
- This follow-up used the existing CUDA 13 environment: Python 3.14.4,
  torch 2.15.0+cu132, transformers 5.24.1, Quadro T1000. It did not rerun the
  removed CUDA 12 environment or access the target RTX A6000/Python 3.12 machine.

The traceback identifies the failing native import; the underlying native cause
and effectiveness of the import-order workaround on the target remain to be
confirmed there. No torch/CUDA dependency versions were changed for this fix.
