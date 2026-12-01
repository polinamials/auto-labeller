# Dataset Auto-Labeler

Local Python / PySide6 / QML desktop application for importing local and Openverse images, labeling them with Hugging Face SAM 3, and editing one-class COCO bounding boxes.

```sh
# CUDA 13 machine
python3 scripts/install.py cuda13
# Use `cuda12` on the CUDA 12 target machine, or `cpu` for CPU inference.
.venv/bin/python -m auto_labeller.app
```

The installer creates or reuses a project-local `.venv` and verifies the selected runtime. See [INSTALL.md](INSTALL.md) for pinned requirements, driver/Python prerequisites, Windows commands, and optional test dependencies. Use `--with-tests` to install the test suite. You can also launch with `.venv/bin/dataset-labeller`. Existing registries from the previous app name are recognized automatically.

## Workflow

1. Choose **New Dataset**, enter a name and dataset save folder, then select **Saved images from a folder**, **Openverse**, or both. Folder imports include supported raster images in subfolders; originals stay untouched. Openverse queries use one query per line. Click **Load Images** to copy normalized RGB JPEGs into the dataset’s `train/` folder and open **Images & annotations**.
2. The workspace opens as a scrollable thumbnail grid for both new and saved datasets. Ctrl+click toggles images, Shift+click selects a range, and Ctrl+Shift+click adds a range. Use the trash icon or **Del** to delete the selection immediately. In the large view, Del deletes a selected box, or the open image when no box is selected. Del still edits text normally when a text field has focus. The grid retains its scroll position.
3. Enter an **Object class** and comma-separated SAM 3 prompts. The scope selector chooses **Selected images**, **This image** in the large view, or **All images**. **Auto-label** can run again at any time: it replaces boxes only for the chosen images, preserves boxes on other images, and supports Undo. Multiple prompts are pooled with score filtering and NMS; an image with no detections stays in COCO with no boxes.
4. Double-click a thumbnail for the large image, thumbnail sidebar, and metadata. Use the back arrow to return to the grid. Manual Add Box works before auto-labeling and stays pressed for drawing consecutive boxes. Select boxes to move them or resize using the circular corner/side handles. Each new box gets a distinct saved color. Zoom buttons, Ctrl+scroll, touchpad pinch, Fit, and the pan tool work in this view. Coordinates are saved in original-image pixels.
5. The large view also offers **SAM 3: click an object** and **SAM 3: draw a positive example**. Click mode uses SAM 3's tracker to segment the clicked object and adds its bounding box. Example mode sends a positive box to SAM 3's concept detector and adds matching object boxes in that image, optionally using the first text prompt. These tools preserve existing boxes and support Undo. This app saves bounding boxes; predicted masks are used only to derive click-selected object bounds.
6. **Add Images** returns to image-source selection with the dataset name and destination fixed. New local files, Openverse results, or both are appended, with exact remote-URL duplicates checked against every existing image in Train, Valid, and Test, and local file-content duplicates skipped. Existing image files and annotations stay in place. When loading finishes, the same workspace reopens as a thumbnail grid, with the new images selected.
7. Every newly imported image starts in **Train**. Thumbnail badges show **Train** in red, **Valid** in purple, and **Test** in green; the large view includes the split in its metadata. Use **Change split** on selected thumbnails or an open image. Use **Auto split** to assign the entire dataset by relative ratios/percentages (such as 80/10/10 or 0.8/0.1/0.1) or exact image counts adding up to the dataset size. Ratios use largest-remainder rounding so every image is assigned. A shuffle seed makes repeated splits reproducible.
8. The banner provides Home, New Dataset (+), and Manage Datasets. Dataset cards include up to three previews and creation/last-edited dates. Both labeled and unlabeled datasets can be reopened. Use a separate save folder for each new dataset.

Long collection and inference operations run on a QThread, with progress and error messages. Native SAM 3 dependencies are imported on the main thread before Qt starts; model weights still load in the worker. Navigation/editing and closing are blocked while a job is active. JSON writes use atomic replacement; recoverable journals keep metadata and COCO consistent when appending, deleting, moving, or annotating images. Undo history lasts for the open dataset session; saved annotations persist across restarts. Local source images are never deleted by dataset operations.

The grid includes ascending/descending sorts for **date added, alphabetical name, box count, and resolution**. Filter by split and an inclusive box-count range using the two slider handles; text search matches filenames, query, creator, or source. Each thumbnail shows its split and box count together. **Select shown** selects the filtered results; hidden images are deselected, and range selection follows the displayed order. With no selection, auto-label defaults to shown images; **All images** remains an explicit scope. The large-view sidebar and Previous/Next follow the same order. If editing removes the open image from the filters, it remains open until you navigate away. **Reset** clears search/filters and restores date-added ascending order. View settings reset when opening a dataset or adding images. Older datasets without per-image import dates retain their original import order for date sorting.

## Dataset storage and compatibility

Each split contains its images and its own **`_annotations.coco.json`**. COCO image filenames are relative to that split directory, and each annotation file lists only the images/boxes in its split. `train/` is created on the first import; `valid/` and `test/` are created when images are assigned to them. Empty split directories keep an empty annotation file if all their images are later moved or deleted.

```text
dataset/
├── metadata.json
├── train/
│   ├── _annotations.coco.json
│   └── image-….jpg
├── valid/
│   ├── _annotations.coco.json
│   └── image-….jpg
└── test/
    ├── _annotations.coco.json
    └── image-….jpg
```

The root `metadata.json` stores app metadata, attribution, split assignments, and global annotation ID bookkeeping. There is no aggregate root annotations file. Annotation IDs and object categories are shared consistently across split exports; split changes preserve boxes and their colors. Box Undo/Redo continues to save the correct split annotation file after an image moves.

Opening an older flat dataset migrates its images into Train and replaces its root `annotations.coco.json` with `train/_annotations.coco.json`, preserving image IDs, boxes, attribution, and unrelated files. Merely listing dataset cards does not migrate other datasets. A journal lets an interrupted migration or split update finish safely on the next open. Split moves avoid overwriting an existing image with the same basename.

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

This uses small in-memory image fixtures and a stub inference backend, with no network or model access. It exercises collection balancing/paging, mixed local/Openverse imports, duplicate skipping, append recovery, source-file preservation, scoped relabeling, visual prompts, undo, NMS, zero detections, atomic save errors, deletion recovery, and monotonic annotation IDs. Collection always appends and skips existing links; failed writes preserve the prior dataset or recover the committed update from its journal. The QML integration test clicks controls, drags boxes with mouse events, tests resize/undo/redo and disk coordinates, deletes images from the grid and large view, and starts a separate process to reopen the persisted dataset. It saves `verification/stub-editor.png`.

Then run the live test:

```sh
HF_HUB_CACHE="$PWD/verification/live-cache" .venv/bin/python scripts/live_smoke.py
```

This uses four real Openverse records across two queries, then real SAM 3 with two prompts on every saved image. It defaults to CUDA / float16 and writes a structured report in `verification/live-cuda-float16.json`. It does not silently substitute the stub. If images are already collected after a failed model load, retry after fixing authentication:

```sh
HF_HUB_CACHE="$PWD/verification/live-cache" .venv/bin/python scripts/live_smoke.py --reuse-images
```

Use a fresh `--root` for a new run. `--device cpu --dtype float32` selects CPU explicitly. A successful live run also saves `verification/live-registry.json`; launch with `AUTO_LABELER_REGISTRY="$PWD/verification/live-registry.json"` to inspect that dataset in Manage Datasets.

The combined workspace verification (28 tests and real SAM 3 click/example smoke tests) is recorded in [verification/workspace.json](verification/workspace.json), with [grid](verification/unified-grid.png) and [large-view](verification/unified-detail.png) screenshots.

See [verification/results.md](verification/results.md) for verification results and [verification/refinements.md](verification/refinements.md) for the UI refinement checks. Exact installed versions are recorded in [verification/environment.txt](verification/environment.txt).

## Reference

Inspected [polinamials/AnomalibTrainer](https://github.com/polinamials/AnomalibTrainer), including `main.py`, `Backend.py`, `TrainingWorker.py`, and the QML Main, MainPage, and TrainingPage screens. This project follows its Material controls, native folder picker, Python QObject backend, and signal-based background work conventions. SAM 3 text/example integration follows the [official Transformers documentation](https://huggingface.co/docs/transformers/model_doc/sam3), and click prompts use [SAM 3 Tracker](https://huggingface.co/docs/transformers/model_doc/sam3_tracker) and the installed processor's object-detection postprocessing API; only bounding boxes are persisted.

Material action icons are bundled for offline use from Google’s [Material Symbols](https://fonts.google.com/icons), with the upstream Apache 2.0 license included in `auto_labeller/assets/icons/LICENSE`.


To smoke-test the visual tools against a real local image (also runs the GUI event loop):

```sh
.venv/bin/python scripts/check_sam3.py --qt-worker --image /path/to/image.jpg --point 100 150
.venv/bin/python scripts/check_sam3.py --qt-worker --image /path/to/image.jpg --prompt "apple" --example 50 60 180 220
```

Point coordinates and example-box corners use original-image pixels. These diagnostic commands do not modify datasets.

Split storage, migration, immediate deletion, and keyboard verification are recorded in [verification/splits.json](verification/splits.json), with [grid](verification/split-grid.png), [large-view](verification/split-detail.png), and [automatic split dialog](verification/split-dialog.png) screenshots.
