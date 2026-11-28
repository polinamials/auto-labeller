# Application refinements — 2026-11-28

The application is now **Dataset Auto-Labeler**, with a configurable object class for each new dataset. Existing labeled datasets keep their existing category names, boxes, and image IDs. Legacy registry locations, environment variables, and the original CLI alias remain supported.

## Changes

| Request | Implemented behavior |
| --- | --- |
| General-purpose naming | Generic app name, home screen, examples, image filenames, package, and `dataset-labeller` command. The Object class field controls the single COCO category, independently of the SAM prompts. |
| Actions aligned right | Search/Next and Auto-Label/Next are adjacent at the right. Delete Image/Finished share the right-hand action row in the editor. |
| File-browser selection | Ctrl+click toggles a thumbnail; Shift+click selects a range; Ctrl+Shift+click adds a range to the existing selection. The delete action confirms and deletes the entire selected set. |
| Review detail | Double-click opens the shared three-column image viewer with thumbnails and metadata. Annotation controls and overlays are hidden. The top-left back arrow restores the grid. |
| Material icons | Official Google Material Symbols are bundled as SVGs with their Apache 2.0 license. Home, delete, add box, undo/redo, navigation, zoom, pan, search, and labeling actions use these icons. Icons work offline. |
| Zoom | Both single-image views have zoom in/out, Fit, Ctrl+scroll, and native touchpad pinch support, up to 8×. Zoom is centered around the pointer/gesture. Pan by dragging in review or choosing the hand tool in the editor. |
| Preserve grid scroll | A persistent Qt list model emits row/data changes instead of replacing the grid model. Deletion and return from detail restore the prior scroll offset, clamped only when the remaining content is shorter. |
| Persistent Add Box | Add Box remains checked after each rectangle; subsequent drags create more boxes. The Select tool returns to editing. |
| Box colors and handles | New boxes receive saved random colors chosen from separated hues. Existing boxes without colors get stable generated colors. Selection preserves the color and shows circular handles at all four corners and side midpoints. Dragging the body moves a box. Completed drags remain single undoable edits. |
| Dataset previews and dates | Cards show the first three images or fewer, creation time, and last-edited time. Collection, labeling, edits, undo/redo, and deletions update timestamps. Old datasets estimate creation from their earliest surviving file timestamp. |
| Home header | The header contains a left-aligned house icon, with no old title or Manage Datasets action. Manage Datasets remains available from Home. |

## Verification

The full pytest suite passes with **15 tests**, including the existing end-to-end workflow and new refinement checks:

- Actual QML Ctrl-click, Ctrl+Shift-click, Shift-click, double-click, and back navigation.
- Batch deletion of a scrolled 40-image fixture, with the viewport offset preserved and files/metadata checked.
- Zoom buttons, Ctrl-wheel events, and injected native touchpad pinch events in both review and annotation views. Plain scrolling does not trigger zoom.
- Mouse panning, consecutive box creation with Add Box still checked, side-handle resizing at normal and zoomed scales, moving boxes, stable colors, undo/redo, and coordinate persistence.
- Configurable category names through the UI and persistence layer, dataset dates, preview counts, and legacy date fallback.
- Recovery after interrupted single-image and multi-image deletion.

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

Launched on the real Wayland desktop using the verified SAM 3 dataset and inspected all four screens below. The capture session produced no QML warnings. The installed CLI also launches from outside the repository. Wheel inspection confirms all 19 bundled SVG icons, their license, and all four QML components are included.

- [Annotation view with colored boxes and eight handles](refined-annotation.png)
- [Review single-image view](refined-review-detail.png)
- [Review grid](refined-review-grid.png)
- [Dataset card with three previews and dates](refined-cards.png)

No new model inference was needed for these UI changes. The previously verified real SAM 3 result remains intact; new class names and box colors are covered by the workflow tests.

Launch command remains:

```sh
.venv/bin/python -m auto_labeller.app
```
