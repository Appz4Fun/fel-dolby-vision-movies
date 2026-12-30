"""Build the ten public views from the same reviewed releases as the dashboard."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil

from retail import ROOT, _notes

ART = "https://d7c0c5f2.fel-catalog-art.pages.dev/"
STATIC = Path(__file__).with_name("cinema")


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _products(dist):
    products = _read(dist / "data/retail/products.json")
    for pid, box in _read(dist / "data/retail/sets.json").items():
        product = products.setdefault(pid, {})
        for field, value in box.items():
            if field == "identifiers":
                product.setdefault(field, {}).update(value)
            else:
                product.setdefault(field, value)
        for component in box["components"]:
            products[component].setdefault("parents", []).append(pid)
    return products


def _films(dist, products):
    films = _read(dist / "releases.json")
    ids = {p["url"].rstrip("/"): k for k, p in products.items()}
    evidence = _read(ROOT / "data/disc_evidence.json")
    for film in films:
        film["media_key"] = f"{film['media_type']}/{film['tmdb_id']}"
        film["pid"] = ids.get((film.get("bluray_url") or "").rstrip("/"))
    counts = Counter(f["media_key"] for f in films)
    for i, film in enumerate(films):
        media, pid = film["media_key"], film["pid"]
        unique = counts[media] == 1 and bool(film["tmdb_id"])
        # A series ID alone cannot attribute a disc report to one of its seasons.
        film["key"] = media if unique else f"{media}@{i}"
        film["evidence"] = evidence.get(media, {}) if unique else {}
        film["rating"] = film.pop("ratings") or {}
        film["pic"] = Path(film.get("poster_path") or "").name
        if pid:
            products[pid].setdefault("primary", []).append(film["key"])
    return films


def _new_scans(dist, products):
    for path in sorted((ROOT / "data/retail/covers").glob("*.webp")):
        match = re.fullmatch(r"([0-9]+)_(back|slipback)\.webp", path.name)
        if match and match[1] in products:
            target = dist / "covers" / path.name
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(path, target)
            yield {
                "id": path.stem,
                "pid": match[1],
                "key": match[1],
                "kind": "Back cover" if match[2] == "back" else "Slipcover back",
                "preview": f"covers/{path.name}",
                "full": f"covers/{path.name}",
            }


def _offload_posters(dist, hashes):
    """Keep new and changed art in the deployment under the 25 MiB archive cap."""
    rules = []
    for path in sorted((dist / "posters").glob("*.jpg")):
        if hashes.get(path.name) == sha256(path.read_bytes()).hexdigest():
            rules.append(f"/posters/{path.name} {ART}posters/{path.name} 302\n")
            path.unlink()
    (dist / "_redirects").write_text("".join(rules))


def build_cinema(dist: Path, *, cloudflare=False):
    gallery = _read(ROOT / "data/retail/gallery.json")
    products = _products(dist)
    films = _films(dist, products)
    keys = {f["key"] for f in films}
    notes = _notes((dist / "docs/retail.md").read_text(encoding="utf-8"))
    for pid, p in products.items():
        p["id"] = pid
        p["notes"] = notes.get(p["url"], []) + gallery["notes"].get(pid, [])
        p["related"] = [k for k in gallery["related"].get(pid, []) if k in keys]
    scans = gallery["scans"] + list(_new_scans(dist, products))
    for scan in scans:
        if scan.get("pid"):
            products[scan["pid"]].setdefault("photos", []).append(scan["id"])
    active = {f["pic"] for f in films}
    payload = dict(
        films=films,
        products=products,
        scans=scans,
        artRoot=ART,
        extra=[p for p in gallery["extra"] if p["pic"] not in active],
    )
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    (dist / "data.js").write_text(
        "const DB=" + encoded.replace("<", "\\u003c") + ";\n", encoding="utf-8"
    )
    (dist / "index.html").replace(dist / "dashboard.html")
    for name in (
        "index.html",
        "app.js",
        "views.css",
        "oxide.css",
        "products.css",
        "mark.svg",
        "mark-dark.svg",
    ):
        shutil.copyfile(STATIC / name, dist / name)
    if cloudflare:
        _offload_posters(dist, gallery["posters"])
