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


def test_cinema_attaches_dv_analyzer_and_tv_disc_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(cinema, "ROOT", tmp_path)
    (tmp_path / "data").mkdir(parents=True)
    (tmp_path / "data/disc_evidence.json").write_text("{}", encoding="utf-8")
    (tmp_path / "data/tv_disc_evidence.json").write_text(
        json.dumps(
            {
                "tv/66732/season/3/disc/2": {
                    "title": "Stranger Things: Season 3 Disc 2",
                    "kbps": 7388,
                    "report": "BDInfo: 0.8.0.0\nPLAYLIST REPORT:\n",
                }
            }
        ),
        encoding="utf-8",
    )
    evidence_dir = tmp_path / "data/evidence"
    evidence_dir.mkdir(parents=True)
    (evidence_dir / "movie-75656.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "identity": "movie/75656",
                "bluray_url": "https://www.blu-ray.com/movies/Now-You-See-Me-4K-Blu-ray/318177/",
                "input_name": "nysm.mkv",
                "input_kind": "mkv",
                "provenance": {
                    "image": "xbmc4lyfe/dv-analyzer",
                    "image_tag": "2026-12-31-nightly",
                    "tools": {},
                },
                "ffprobe": {"available": True, "raw": "[STREAM]"},
                "mediainfo": {"available": True, "raw": "General"},
                "bdinfo": {"available": False, "raw": "", "note": "MKV input"},
            }
        ),
        encoding="utf-8",
    )
    (evidence_dir / "tv-1399-season-8.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "identity": "tv/1399/season/8",
                "season_key": "tv/1399/season/8",
                "input_name": "got-s8.iso",
                "input_kind": "iso",
                "provenance": {
                    "image": "xbmc4lyfe/dv-analyzer",
                    "image_tag": "2026-12-31-nightly",
                    "tools": {},
                },
                "ffprobe": {"available": True, "raw": "[STREAM]"},
                "mediainfo": {"available": True, "raw": "General"},
                "bdinfo": {"available": True, "raw": "BDInfo: 0.8.0.1"},
            }
        ),
        encoding="utf-8",
    )

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "releases.json").write_text(
        json.dumps(
            [
                {
                    "movie_title": "Now You See Me",
                    "media_type": "movie",
                    "tmdb_id": "75656",
                    "bluray_url": "https://www.blu-ray.com/movies/Now-You-See-Me-4K-Blu-ray/318177/",
                    "ratings": {},
                },
                {
                    "movie_title": "Game of Thrones: The Complete Eighth Season",
                    "media_type": "tv",
                    "tmdb_id": "1399",
                    "bluray_url": "",
                    "ratings": {},
                },
                {
                    "movie_title": "Game of Thrones: The Complete Seventh Season",
                    "media_type": "tv",
                    "tmdb_id": "1399",
                    "bluray_url": "",
                    "ratings": {},
                },
                {
                    "movie_title": "Stranger Things: Season 3",
                    "media_type": "tv",
                    "tmdb_id": "66732",
                    "bluray_url": "",
                    "ratings": {},
                },
            ]
        ),
        encoding="utf-8",
    )
    products = {
        "318177": {
            "url": "https://www.blu-ray.com/movies/Now-You-See-Me-4K-Blu-ray/318177/"
        }
    }

    films = cinema._films(dist, products)
    by_title = {f["movie_title"]: f for f in films}
    assert by_title["Now You See Me"]["analysis"]["identity"] == "movie/75656"
    assert (
        by_title["Game of Thrones: The Complete Eighth Season"]["analysis"]["identity"]
        == "tv/1399/season/8"
    )
    assert "analysis" not in by_title["Game of Thrones: The Complete Seventh Season"]
    assert by_title["Stranger Things: Season 3"]["tv_discs"][0]["kbps"] == 7388

    # Differing bluray_url on a by_identity record must not leak across editions.
    (evidence_dir / "movie-75656.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "identity": "movie/75656",
                "bluray_url": "https://www.blu-ray.com/movies/Different-Edition/999999/",
                "provenance": {"image": "xbmc4lyfe/dv-analyzer", "image_tag": "t"},
                "ffprobe": {"available": True, "raw": "ok"},
                "mediainfo": {"available": True, "raw": "ok"},
                "bdinfo": {"available": False, "raw": ""},
            }
        ),
        encoding="utf-8",
    )
    films_mismatch = cinema._films(dist, products)
    by_title_mismatch = {f["movie_title"]: f for f in films_mismatch}
    assert "analysis" not in by_title_mismatch["Now You See Me"]
