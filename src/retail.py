"""Package reference for the static site, independent of FEL release evidence."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"\[([^\]]+)\]\((https://[^\s]+)\)")


def _notes(guide: str) -> dict[str, list[tuple[str, str]]]:
    """Keep the edition, box and unresolved notes keyed by exact listing URL."""
    notes: dict[str, list[tuple[str, str]]] = {}
    for line in guide.splitlines():
        if not line.startswith("| ["):
            continue
        cells = line.strip("| ").split(" | ")
        listing = LINK.fullmatch(cells[0])
        if not listing or len(cells) not in (2, 3, 4):
            raise ValueError("Unexpected retail guide row")
        # Matched and box rows have a code column. Unresolved rows do not.
        for cell in cells[1 if len(cells) == 2 else 2 :]:
            link = LINK.fullmatch(cell)
            notes.setdefault(listing[2], []).append(
                (link[1], link[2]) if link else (cell, "")
            )
    return notes


def build_retail(dist: Path) -> str:
    """Publish only the reviewed public files. Embed the index for offline use."""
    payload = {}
    for name in (
        "data/retail/products.json",
        "data/retail/sets.json",
        "docs/retail.md",
    ):
        source = ROOT / name
        target = dist / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        text = source.read_text(encoding="utf-8")
        if source.suffix == ".json":
            payload[source.stem] = json.loads(text)
        else:
            payload["notes"] = _notes(text)
    for product in payload["products"].values():
        if product.get("barcode_status") == "unresolved":
            payload["notes"].setdefault(
                product["url"], [("No unique barcode verified for this edition.", "")]
            )
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
