from __future__ import annotations

import hashlib
import copy
from io import BytesIO
import os
from pathlib import Path
import shutil
import tempfile
import uuid

from PIL import Image, ImageOps
import requests

from .storage import ANNOTATIONS, SPLITS, Dataset, coco_image, owned_path, timestamp


def lines(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


def prompts(text):
    return list(dict.fromkeys(part.strip() for line in text.splitlines() for part in line.split(",") if part.strip()))


def add_images(root, name, queries=(), count=0, local_folder=None, client=None, progress=lambda _: None):
    """Append copied local images, Openverse downloads, or both, as one update.

    Exact remote URLs and local file-content hashes identify duplicates. Original
    files are never moved, edited, or deleted. Existing annotations are preserved.
    """
    root = Path(root).expanduser().resolve()
    if not name.strip():
        raise ValueError("Enter a dataset name")
    if not queries and not local_folder:
        raise ValueError("Choose Openverse, a local image folder, or both")
    if queries and count < 1:
        raise ValueError("Enter a positive Openverse image count")
    local_paths = []
    if local_folder:
        folder = Path(local_folder).expanduser().resolve()
        if not folder.is_dir():
            raise ValueError("Choose an existing local image folder")
        extensions = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".avif"}
        local_paths = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in extensions
                             and not p.is_relative_to(root) and not any(part.startswith(".") for part in p.relative_to(folder).parts))
        if not local_paths and not queries:
            raise ValueError("No supported images found in that folder; choose a source folder separate from the dataset folder")
    root.mkdir(parents=True, exist_ok=True)
    Dataset.recover(root)
    existing = Dataset(root) if (root / "metadata.json").exists() else None
    if existing is None and any(path.exists() for path in [root / "annotations.coco.json", root / ANNOTATIONS, *[root / s / ANNOTATIONS for s in SPLITS]]):
        raise ValueError("This folder already contains COCO annotations. Choose a new dataset save folder.")
    metadata = copy.deepcopy(existing.metadata) if existing else {"version": 2, "name": name.strip(), "created_at": timestamp(), "has_annotations": False, "images": []}
    # Check every existing image across all splits, including older records that
    # only stored download_url. Moving an image never makes its link new again.
    seen = {key for i in metadata["images"] for key in (i.get("source_key"), i.get("download_url")) if key}
    seen_ids = {i["id"] for i in metadata["images"]}
    records = []
    if queries:
        client = client or Openverse()
        records = fetch_records(client, queries, count, progress)
    sources = {}
    duplicates = 0
    for query, record in records:
        key = record.get("url", "")
        if key in seen or key in sources:
            duplicates += 1
            if key in sources and query not in sources[key]["queries"]:
                sources[key]["queries"].append(query)
            continue
        sources[key] = {"record": record, "queries": [query]}
    # Hash first so importing the same originals from another folder is a no-op.
    failures = []
    for path in local_paths:
        progress(f"Reading local image… {path.name}")
        try:
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            key = "local:" + digest
            if key in seen or key in sources:
                duplicates += 1
                continue
            sources[key] = {"path": path, "queries": []}
        except OSError:
            failures.append({"filename": path.name, "error": "Unreadable file"})
    stage = Path(tempfile.mkdtemp(prefix=".collection-", dir=root))
    added, moved = [], []
    journal_written = False
    try:
        for index, (key, item) in enumerate(sources.items(), 1):
            progress(f"Adding images… {index}/{len(sources)}")
            record = item.get("record", {})
            try:
                source = item.get("path") or BytesIO(client.download(key))
                with Image.open(source) as decoded:
                    decoded.load()
                    image = ImageOps.exif_transpose(decoded).convert("RGB")
                    image_id = int.from_bytes(hashlib.sha256(key.encode()).digest()[:6], "big")
                    if image_id in seen_ids:
                        raise ValueError("Image identifier collision")
                    filename = f"train/image-{image_id}-{uuid.uuid4().hex[:12]}.jpg"
                    image.save(stage / Path(filename).name, quality=95)
                    width, height = image.size
                image_data = {"id": image_id, "filename": filename, "split": "train", "added_at": timestamp(), "width": width, "height": height,
                              "source_key": key, "queries": item["queries"],
                              "primary_query": item["queries"][0] if item["queries"] else item["path"].name,
                              "source": record.get("source", "Local folder"), "title": record.get("title", ""),
                              "download_url": record.get("url"), "openverse_id": record.get("id"),
                              "landing_page_url": record.get("foreign_landing_url"),
                              **{k: record.get(k) for k in ("creator", "creator_url", "license", "license_version", "license_url")}}
                if "path" in item:
                    image_data.update(original_filename=item["path"].name, original_path=str(item["path"]))
                added.append(image_data)
                seen_ids.add(image_id)
            except (OSError, ValueError, requests.RequestException) as error:
                failures.append({"filename": str(item.get("path", record.get("id", "image"))), "error": type(error).__name__})
        if not added and not metadata["images"]:
            raise ValueError(f"No usable images added ({len(failures)} failed); existing files preserved")
        summary = {"requested": count + len(local_paths), "fetched": len(records), "duplicates": duplicates,
                   "saved": len(added), "failed": len(failures), "shortfall": max(0, count-len(records)),
                   "added_ids": [i["id"] for i in added]}
        if not added:
            return summary
        metadata["images"].extend(added)
        metadata.update(updated_at=timestamp(), collection=summary, failures=failures)
        coco = copy.deepcopy(existing.coco) if existing else None
        if coco is not None:
            coco["images"] = [coco_image(i) for i in metadata["images"]]
            coco["updated_at"] = metadata["updated_at"]
        for image in added:
            target = owned_path(root, image["filename"])
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(stage / Path(image["filename"]).name, target)
            moved.append(target)
        # Once the journal exists, recovery owns the new files and rolls forward.
        Dataset.write_state(root, metadata, coco)
        journal_written = True
        return summary
    finally:
        if not journal_written and not (root / ".update-journal.json").exists():
            for path in moved:
                path.unlink(missing_ok=True)
        shutil.rmtree(stage, ignore_errors=True)


class Openverse:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "DatasetAutoLabeller/0.2 (local research desktop)"

    def page(self, query, page):
        r = self.session.get("https://api.openverse.org/v1/images/", params={"q": query, "page": page, "page_size": 20}, timeout=(10, 40))
        if r.status_code == 400 and page > 1:
            return [], False
        r.raise_for_status()
        data = r.json()
        return data["results"], bool(data.get("next"))

    def download(self, url):
        with self.session.get(url, timeout=(10, 45), stream=True) as r:
            r.raise_for_status()
            data = bytearray()
            for chunk in r.iter_content(65536):
                data.extend(chunk)
                if len(data) > 50 * 1024 * 1024:
                    raise ValueError("Image exceeds 50 MiB download limit")
            return bytes(data)


def fetch_records(client, queries, count, progress):
    # One record per query per round; queues preserve pagination without allowing
    # one query to consume the requested budget before the others run.
    states = [{"query": q, "page": 1, "queue": [], "more": True} for q in queries]
    records = []
    while len(records) < count:
        advanced = False
        for s in states:
            if len(records) >= count:
                break
            while not s["queue"] and s["more"]:
                batch, more = client.page(s["query"], s["page"])
                s["page"] += 1
                s["queue"] = list(batch)
                s["more"] = more and bool(batch)
            if s["queue"]:
                records.append((s["query"], s["queue"].pop(0)))
                progress(f"Running queries… {len(records)}/{count}")
                advanced = True
        if not advanced:
            break
    return records


def collect(root, name, queries, count, client=None, progress=lambda _: None):
    """Compatibility entry point; collection now appends and skips existing links."""
    summary = add_images(root, name, queries, count, client=client, progress=progress)
    return {key: value for key, value in summary.items() if key != "added_ids"}
