"""Build the ten public views from the same reviewed releases as the dashboard."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil

from dv_analyzer import load_evidence_index
from merge import season_identity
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
    analysis_idx = load_evidence_index(ROOT / "data/evidence")
    tv_discs_path = ROOT / "data/tv_disc_evidence.json"
    tv_discs = _read(tv_discs_path) if tv_discs_path.is_file() else {}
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
        season_key = ""
        if film["media_type"] == "tv" and film["tmdb_id"]:
            sid = season_identity(film.get("movie_title") or "")
            if sid and sid.isdigit():
                season_key = f"{media}/season/{sid}"
        if season_key:
            matching_keys = sorted(
                k for k in tv_discs if k.startswith(f"{season_key}/disc/")
            )
            if matching_keys:
                film["tv_discs"] = [{"key": k, **tv_discs[k]} for k in matching_keys]
        url_key = (film.get("bluray_url") or "").rstrip("/")
        identity_match = analysis_idx["by_identity"].get(media) if unique else None
        if identity_match:
            rec_url = str(identity_match.get("bluray_url") or "").rstrip("/")
            if url_key and rec_url and rec_url != url_key:
                identity_match = None
        analysis = (
            (analysis_idx["by_url"].get(url_key) if url_key else None)
            or (
                (
                    analysis_idx["by_season"].get(season_key)
                    or analysis_idx["by_identity"].get(season_key)
                )
                if season_key
                else None
            )
            or identity_match
        )
        if analysis:
            film["analysis"] = analysis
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
    # Reuse Cinema's season and pressing checks in Classic. Only copy display
    # fields, not the full analyzer logs or unrelated audio/subtitle streams.
    extras = []
    for film in films:
        packet = film.get("analysis") or {}
        dv = packet.get("dovi_tool") or {}
        compact = {}
        for tool, pattern in (
            ("bdinfo", r"(?i)^.*HEVC Video.*2160p.*$"),
            (
                "ffprobe",
                r"^(?:\[/?STREAM\]|(?:codec_type|height|pix_fmt|bit_rate)=.*)$",
            ),
        ):
            output = packet.get(tool) or {}
            compact[tool] = {
                "available": bool(output.get("available")),
                "raw": "\n".join(re.findall(pattern, output.get("raw") or "", re.M)),
            }
        extras.append(
            {
                "analysis": {
                    "input_kind": packet.get("input_kind"),
                    "dovi_tool": {
                        k: dv.get(k)
                        for k in (
                            "classification",
                            "rpu_summary_raw",
                            "status",
                            "complete_stream",
                            "rpu_sha256",
                            "total_rpus",
                            "fel_frames",
                            "mel_frames",
                            "residuals_enabled_frames",
                            "residual_check",
                        )
                    },
                    **compact,
                },
                "tv_discs": [
                    {"report": d.get("report")} for d in film.get("tv_discs", [])
                ],
            }
            if packet or film.get("tv_discs")
            else None
        )
    classic = dist / "index.html"
    inline = json.dumps(extras, ensure_ascii=False).replace("<", "\\u003c")
    classic.write_text(
        classic.read_text(encoding="utf-8").replace("/*AV_EXTRAS*/", inline[1:-1]),
        encoding="utf-8",
    )
    classic.replace(dist / "dashboard.html")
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
    for name, shared in (("app.js", "av.js"), ("views.css", "av.css")):
        path = dist / name
        path.write_text((STATIC.parent / shared).read_text() + "\n" + path.read_text())
    if cloudflare:
        _offload_posters(dist, gallery["posters"])
