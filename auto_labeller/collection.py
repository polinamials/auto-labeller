from __future__ import annotations

import hashlib
from io import BytesIO
import os
from pathlib import Path
import shutil
import tempfile
import uuid

from PIL import Image, ImageOps
import requests

from .storage import Dataset, atomic_json, dataset_dates, owned_path, read_json, timestamp


def lines(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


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
    root = Path(root).expanduser().resolve()
    if not name.strip() or count < 1 or not queries:
        raise ValueError("Enter a name, a positive image count, and at least one query")
    root.mkdir(parents=True, exist_ok=True)
    Dataset.recover(root)
    if (root / "annotations.coco.json").exists():
        raise ValueError("This dataset is labeled; images cannot be added or replaced")
    old = read_json(root / "metadata.json") if (root / "metadata.json").exists() else {"images": []}
    for image in old["images"]:
        owned_path(root, image["filename"])
    client = client or Openverse()
    progress("Running queries…")
    records = fetch_records(client, queries, count, progress)
    unique = {}
    for query, record in records:
        url = record.get("url", "")
        if url not in unique:
            unique[url] = {"record": record, "queries": []}
        if query not in unique[url]["queries"]:
            unique[url]["queries"].append(query)
    images, failures, moved = [], [], []
    committed = False
    stage = Path(tempfile.mkdtemp(prefix=".collection-", dir=root))
    try:
        for index, (url, item) in enumerate(unique.items(), 1):
            progress(f"Downloading images… {index}/{len(unique)}")
            record = item["record"]
            try:
                data = client.download(url)
                with Image.open(BytesIO(data)) as decoded:
                    decoded.load()
                    image = ImageOps.exif_transpose(decoded).convert("RGB")
                    # IDs depend only on exact URL, never image contents or filename.
                    image_id = int.from_bytes(hashlib.sha256(url.encode()).digest()[:6], "big")
                    filename = f"image-{image_id}-{uuid.uuid4().hex[:12]}.jpg"
                    image.save(stage / filename, quality=95)
                    width, height = image.size
                images.append({"id": image_id, "filename": filename, "width": width, "height": height,
                               "download_url": url, "openverse_id": record.get("id"),
                               "landing_page_url": record.get("foreign_landing_url"),
                               "primary_query": item["queries"][0], "queries": item["queries"],
                               **{k: record.get(k) for k in ("title", "creator", "creator_url", "source", "license", "license_version", "license_url")}})
            except (OSError, ValueError, requests.RequestException) as e:
                failures.append({"openverse_id": record.get("id"), "error": type(e).__name__})
        if not images:
            raise ValueError(f"No usable images saved ({len(failures)} failed downloads); previous collection preserved")
        summary = {"requested": count, "fetched": len(records), "duplicates": len(records)-len(unique),
                   "saved": len(images), "failed": len(failures), "shortfall": max(0, count-len(records))}
        now = timestamp()
        created = dataset_dates(root, old)[0] if (root / "metadata.json").exists() else now
        metadata = {"version": 1, "name": name.strip(), "created_at": created, "updated_at": now,
                    "images": images, "collection": summary, "failures": failures}
        for image in images:
            target = root / image["filename"]
            os.replace(stage / image["filename"], target)
            moved.append(target)
        atomic_json(root / "metadata.json", metadata)
        committed = True
        # The new metadata is the commit point. Cleanup touches only prior owned files.
        for image in old["images"]:
            try:
                owned_path(root, image["filename"]).unlink(missing_ok=True)
            except OSError:
                pass
        return summary
    finally:
        if not committed:
            for path in moved:
                path.unlink(missing_ok=True)
        shutil.rmtree(stage, ignore_errors=True)
