# Verification results — 2026-11-28

Built the application in the initially empty workspace and installed dependencies in the project-local `.venv`.

## Stub workflow: passed

Command:

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

Result: **11 passed**. The complete suite finished in approximately 3.4 seconds.

| Check | Evidence |
| --- | --- |
| Balanced multiple queries and pagination | Round-robin record test crosses page boundaries and exhausts uneven query lengths |
| Budget before exact-URL deduplication | 8 records → 1 duplicate URL removed → 6 saved images, 1 corrupt download omitted |
| Provenance | Shared URL retains both matching queries and the first primary query |
| Replacement | Prior owned filenames removed; stable URL IDs retained; unrelated notes preserved |
| Replacement failure | Decode failure and injected commit-write failure preserve the prior collection and remove staged files |
| Review deletion | Confirmation dialog exercised; image file and metadata entry removed |
| Multiple prompts on every image | 5 retained images × 3 prompts = 15 stub inference calls, in the expected sequence |
| NMS and zero detections | Overlapping scored candidates collapse; black fixture remains in COCO with no annotations |
| Editor pointer controls | QML mouse drags create a box and resize its bottom-right corner; coordinates agree within pixel-rounding tolerance |
| Undo/redo and persistence | Add, resize, delete, undo, and redo checked against disk; completed resize adds one history entry |
| Letterboxing/window resize | Rendered-image rectangle used for mouse events; image-coordinate boxes remain unchanged after window resizing |
| Editor image deletion | File, metadata image, COCO image, and associated annotations removed together |
| Finish/restart/reopen | Finished opens Manage Datasets; separate Python process starts QML and reopens a persisted dataset card with the expected count |
| Background responsiveness | Qt timer continues ticking while a worker is held; navigation remains blocked; failed worker permits retry |
| Error/recovery behavior | Save failure preserves edit history; deletion journal recovers interrupted work; missing dataset error includes its path |
| Stable edit IDs | Deleted annotation IDs are not reused after reopening |

Screenshot: [stub-editor.png](stub-editor.png). UI tests use generated flat-color images so box coordinates and zero-detection cases are deterministic. Openverse is stubbed for these checks.

## Desktop launch: passed

Launched from `.venv` on the real Wayland desktop outside the sandbox:

```sh
.venv/bin/python -m auto_labeller.app --quit-after 3
```

Exit code 0. Editable installation succeeded, `pip check` found no broken requirements, and the installed `screw-labeller` entry point launched from outside the repository. The offscreen QML launch also passed. Python compilation passed. QML static checking reported no syntax errors; it reports unqualified context-property accesses for the Python backend.

## Live collection: passed

The live smoke script used real Openverse results for `screw` and `wood screw`:

- Requested/fetched: 4 records.
- Duplicate URLs: 0 in this live sample; deterministic duplicates are covered above.
- Saved: 3 decoded images, with attribution and dimensions in [live-dataset/metadata.json](live-dataset/metadata.json).
- Failed: 1 image could not be decoded and was omitted.

## CUDA: passed outside the sandbox

- GPU: NVIDIA Quadro T1000 with Max-Q Design, approximately 4 GB VRAM.
- Driver: 610.43.02.
- Project PyTorch: 2.15.0+cu132; `torch.cuda.is_available()` returned `True`.
- CUDA tensor creation and addition returned the expected values `[2.0, 2.0]`.

The initial sandbox-only `nvidia-smi` failure was an isolation issue. It does not indicate broken hardware.

## Live SAM 3: passed after refreshed Hugging Face login

Ran the real model on the three previously collected images:

```sh
HF_HUB_CACHE="$PWD/verification/live-cache" .venv/bin/python scripts/live_smoke.py --reuse-images
```

The refreshed login resolved the earlier 401. The processor and 3.44 GB Transformers weights downloaded successfully. The real model loaded on `cuda:0` using float16, at its native 1008-pixel input resolution. No stub or CPU fallback was used.

- Both prompts (`screw`, `metal screw`) ran on all three images: **6 successful forward passes**.
- Each pass returned 200 scored candidates. On the third image, each prompt yielded 5 candidates above the 0.5 score threshold; pooled NMS retained **5 boxes**.
- The first two images had no candidates above 0.5 and remain in COCO with zero annotations.
- Retained confidence scores range from approximately 0.770 to 0.958.
- Peak allocated CUDA memory: **2,072,892,416 bytes (1.93 GiB)**.
- Total first-run duration: 345.21 seconds, including download/model loading. Inference took approximately 20 seconds per image/prompt on this GPU.

Validated the saved output independently: all coordinates and scores are finite; boxes have positive area and lie inside original-image bounds; metadata and COCO image IDs agree; category, score, area, and `iscrowd` values are valid; no retained same-image pair exceeds the 0.5 IoU NMS threshold. Reopened the registered dataset in the actual desktop editor and inspected the rendered boxes. The five boxes align with the five visible screws in the third image. This is a smoke test, not a quantitative accuracy evaluation; the other two images have no detections at the configured threshold.

Artifacts:

- [Structured live result and validation](live-cuda-float16.json)
- [Saved COCO annotations](live-dataset/annotations.coco.json)
- [Live editor screenshot](live-editor.png)
- [Test dataset registry](live-registry.json)

The app now defaults to float16 on CUDA and float32 on CPU, with `SCREW_DTYPE` still available as an override. The 11-test stub/UI suite passed again after this change (3.08 seconds).

To inspect this dataset:

```sh
SCREW_REGISTRY="$PWD/verification/live-registry.json" .venv/bin/python -m auto_labeller.app
```

The dataset is now labeled, so rerunning collection/inference against this same folder is intentionally refused. Use a fresh `--root` for a new smoke run. No live SAM 3 smoke checks remain blocked.
