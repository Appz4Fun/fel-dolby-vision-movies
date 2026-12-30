import json

import cinema
from pathlib import Path

from build_pages import build_pages


def test_build_pages_renders_site_from_release_data(tmp_path: Path):
    releases = [
        {
            "movie_title": "The Matrix",
            "release_date": "1999",
            "fel_evidence": {
                "source_url": "https://example.test/matrix",
                "quote": "The Matrix is Profile 7 FEL",
                "evidence_type": "fixture",
            },
        }
    ]
    data_path = tmp_path / "releases.json"
    data_path.write_text(json.dumps(releases), encoding="utf-8")

    count = build_pages(
        data_path=data_path,
        output_dir=tmp_path / "dist",
        poster_src=tmp_path / "posters",
    )

    assert count == 1
    html = (tmp_path / "dist" / "index.html").read_text(encoding="utf-8")
    assert "Classic dashboard" in html and 'src="data.js"' in html
    assert "The Matrix" in (tmp_path / "dist" / "dashboard.html").read_text()
    assert "The Matrix" in (tmp_path / "dist" / "data.js").read_text()
    assert (tmp_path / "dist" / "releases.json").exists()


def test_publish_all_views_with_reviewed_data_and_changed_art(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    monkeypatch.setenv("FEL_CLOUDFLARE", "1")
    count = build_pages(output_dir=dist)
    payload = json.loads(
        (dist / "data.js").read_text().removeprefix("const DB=").removesuffix(";\n")
    )
    films = payload["films"]
    assert count == len(films) == len({film["key"] for film in films})
    assert any("@" in f["key"] and not f["evidence"] for f in films)
    assert any(f["evidence"] for f in films)
    assert all(
        f["key"] in payload["products"][f["pid"]]["primary"] for f in films if f["pid"]
    )
    assert all(
        s["id"] in payload["products"][s["pid"]]["photos"]
        for s in payload["scans"]
        if s.get("pid")
    )
    assert " 302" in (dist / "_redirects").read_text()
    posters = dist / "posters"
    (posters / "411.jpg").write_bytes(b"updated")
    (posters / "new.jpg").write_bytes(b"new")
    cinema._offload_posters(dist, {"411.jpg": "old"})
    assert (posters / "411.jpg").read_bytes() == b"updated"
    assert (posters / "new.jpg").read_bytes() == b"new"


def test_new_covers_only_for_matching_listings(tmp_path, monkeypatch):
    monkeypatch.setattr(cinema, "ROOT", tmp_path)
    covers = tmp_path / "data/retail/covers"
    covers.mkdir(parents=True)
    for name in ("12_back", "12_slipback", "9_back", "other"):
        (covers / f"{name}.webp").write_bytes(b"fixture")
    scans = list(cinema._new_scans(tmp_path, {"12": {}}))
    assert [scan["id"] for scan in scans] == ["12_back", "12_slipback"]
    assert all((tmp_path / scan["full"]).read_bytes() == b"fixture" for scan in scans)
