# Dataset Auto-Labeler

Local Python / PySide6 / QML desktop application for collecting Openverse images, labeling them with Hugging Face SAM 3, and editing one-class COCO bounding boxes.

```sh
# CUDA 13 machine
python3 scripts/install.py cuda13
# Use `cuda12` on the CUDA 12 target machine, or `cpu` for CPU inference.
.venv/bin/python -m auto_labeller.app
```

The installer creates or reuses a project-local `.venv` and verifies the selected runtime. See [INSTALL.md](INSTALL.md) for pinned requirements, driver/Python prerequisites, Windows commands, and optional test dependencies. Use `--with-tests` to install the test suite. You can also launch with `.venv/bin/dataset-labeller`. Existing registries from the previous app name are recognized automatically.

## Workflow

1. Choose **New Dataset**. Enter a name, positive record count, dataset directory, and one Openverse query per line. The native Browse dialog selects the dataset directory itself.
2. Search. The budget counts records before exact-URL deduplication; therefore fewer than the requested number of images may be saved. Downloads are decoded, oriented, and stored as RGB JPEGs. Metadata preserves source URLs and attribution. A repeat search stages a complete replacement; failed replacements preserve the previous collection and unrelated files remain untouched.
3. Continue to **Review Images**. Use Ctrl+click to toggle thumbnails, Shift+click for a range, or Ctrl+Shift+click to add a range to the selection. Delete selected images together with confirmation; the grid keeps its scroll position. Double-click a thumbnail for an image and metadata view, with a back arrow to the grid. Enter an **Object class** (for example `apple`) and one SAM 3 prompt per line and choose **Auto-Label**. Every prompt runs on every image. Candidates are scored, clamped to image bounds, filtered, and pooled for score-sorted NMS. Empty images remain in COCO.
4. Continue to the editor. Select a box, then drag its circular corner or side handles to resize it, or drag its body to move it. **Add Box** stays pressed so you can draw consecutive boxes; choose Select boxes to return to editing. Each box has a distinct color that stays unchanged on selection and is saved with new annotations. Delete Box, Undo, and Redo save immediately. A complete drag is one edit. Both single-image views offer zoom in/out and Fit buttons, Ctrl+scroll and touchpad pinch zoom (up to 8×), plus dragging to pan. In the annotation view, select the hand tool to pan. The displayed image rectangle accounts for zoom, pan, letterboxing and window resizing; stored coordinates are always original-image pixels.
5. **Finished** opens Manage Datasets. The registry persists across restarts; cards reload current metadata and COCO from disk and show up to three thumbnail previews, creation time, and last-edited time. New datasets persist UTC timestamps; older datasets estimate creation from the earliest surviving file timestamp. Dates display in local time. Labeled datasets cannot be collected into or relabeled through the app.

Long collection and inference operations use a worker QObject on a QThread, with Qt progress/result/error signals. Navigation and collection controls are disabled during these jobs. Closing is deferred by rejecting window-close requests while a job is active. JSON edits use flush/fsync and atomic replacement; a journal rolls interrupted image deletion forward across metadata, COCO, and the image file. Undo history lasts for the editor session; committed results persist across restarts.

## SAM 3 authentication and configuration

Request/accept access to [facebook/sam3](https://huggingface.co/facebook/sam3), then authenticate the same account locally:

```sh
.venv/bin/hf auth login
.venv/bin/hf auth whoami
```

Alternatively, set `HF_TOKEN` in your shell using your normal secret management. Never put a token in source files or dataset metadata. The app uses Hugging Face's standard credential lookup. A 401 can indicate an invalid/expired token; a gated-model error can also require approval of model access. The first run downloads the processor and Transformers weights. A cached original `sam3.pt` alone does not supply the Hugging Face Transformers processor and model files.

Environment options (the previous `SCREW_*` names remain supported):

| Variable | Default | Purpose |
| --- | --- | --- |
| `AUTO_LABELER_DEVICE` | CUDA if available, otherwise CPU | Explicit `cuda` or `cpu` device |
| `AUTO_LABELER_DTYPE` | `float16` on CUDA, `float32` on CPU | Model precision; `float16` may reduce CUDA memory use |
| `AUTO_LABELER_SCORE_THRESHOLD` | `0.5` | Detection score cutoff |
| `AUTO_LABELER_NMS_THRESHOLD` | `0.5` | Cross-prompt IoU cutoff |
| `AUTO_LABELER_REGISTRY` | Qt app data directory / `datasets.json` | Override registry location |
| `AUTO_LABELER_INFERENCE` | live SAM 3 | Set `stub` only for deterministic testing; the UI displays a banner |

A small GPU may require lower precision or CPU inference. In the verification environment, GPU access requires running outside the execution sandbox; the actual CUDA device is healthy. This is an execution-environment constraint, not an application requirement.

## Verification

Run the deterministic full workflow first:

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

This uses small in-memory image fixtures and a stub inference backend, with no network or model access. It exercises collection balancing and paging, duplicate URLs, replacement/rollback, failures and retries, deletion, all prompt/image pairs, NMS, zero detections, atomic save errors, deletion recovery, and monotonic annotation IDs. The QML integration test clicks controls, drags boxes with mouse events, tests resize/undo/redo and disk coordinates, deletes images in both screens, and starts a separate process to reopen the persisted dataset. It saves `verification/stub-editor.png`.

Then run the live test:

```sh
HF_HUB_CACHE="$PWD/verification/live-cache" .venv/bin/python scripts/live_smoke.py
```

This uses four real Openverse records across two queries, then real SAM 3 with two prompts on every saved image. It defaults to CUDA / float16 and writes a structured report in `verification/live-cuda-float16.json`. It does not silently substitute the stub. If images are already collected after a failed model load, retry after fixing authentication:

```sh
HF_HUB_CACHE="$PWD/verification/live-cache" .venv/bin/python scripts/live_smoke.py --reuse-images
```

Use a fresh `--root` for a new run. `--device cpu --dtype float32` selects CPU explicitly. A successful live run also saves `verification/live-registry.json`; launch with `AUTO_LABELER_REGISTRY="$PWD/verification/live-registry.json"` to inspect that dataset in Manage Datasets.

See [verification/results.md](verification/results.md) for verification results and [verification/refinements.md](verification/refinements.md) for the UI refinement checks. Exact installed versions are recorded in [verification/environment.txt](verification/environment.txt).

## Reference

Inspected [polinamials/AnomalibTrainer](https://github.com/polinamials/AnomalibTrainer), including `main.py`, `Backend.py`, `TrainingWorker.py`, and the QML Main, MainPage, and TrainingPage screens. This project follows its Material controls, native folder picker, Python QObject backend, and signal-based background work conventions. SAM 3 integration follows the [official Transformers documentation](https://huggingface.co/docs/transformers/model_doc/sam3) and the installed processor's object-detection postprocessing API; only bounding boxes are persisted.

Material action icons are bundled for offline use from Google’s [Material Symbols](https://fonts.google.com/icons), with the upstream Apache 2.0 license included in `auto_labeller/assets/icons/LICENSE`.
