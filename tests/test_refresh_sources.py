import json
from unittest.mock import Mock

import discovery
import enrich
import main
from models import release_from_dict


def test_discovery_filters():
    for url, allowed in (
        ("https://github.com/example/uhd-dolby-vision", True),
        ("https://github.com/example/uhd-dolby-vision/releases/tag/firetv", False),
        ("https://www.avsforum.com/threads/dolby-vision-uhd.2945964/", False),
        ("https://www.avsforum.com/threads/dolby-vision-uhd.2945968/", True),
    ):
        assert discovery._is_candidate_source_url(url) == allowed


def test_restricted_sources(tmp_path, monkeypatch):
    path = tmp_path / "sources.txt"
    first = "https://example.org/a"
    second = "https://example.org/b"
    path.write_text(first + "\n" + second)
    (tmp_path / "sources_deferred.txt").write_text(second)
    monkeypatch.setattr(main, "_enrich_if_possible", Mock())
    seen = []

    def collect(job, client):
        seen.append(job.url)
        return main._SourceScrapeResult(job.url, [], error="HTTPStatusError")

    monkeypatch.setattr(main, "_scrape_source", collect)
    for flag, expected in [("3", [first]), ("1", [first, second])]:
        seen.clear()
        monkeypatch.setenv("FEL_RETRY_DEFERRED", flag)
        main._scrape_for_titles(path, tmp_path, tmp_path / "cache", 1)
        assert seen == expected


def test_only_search_additions(tmp_path, monkeypatch):
    path = tmp_path / "releases.json"
    base = dict(movie_title="Test", tmdb_id="90000001", release_date="2020")
    path.write_text(json.dumps([base]))
    monkeypatch.setenv("FEL_DISC_CATALOG", str(path))
    movie = release_from_dict(base)
    tv = release_from_dict(dict(base, movie_title="Other Season 1", media_type="tv"))
    unknown = release_from_dict(dict(movie_title="Yearless", release_date="Unknown"))
    assert enrich.disc_candidates([movie, tv, unknown]) == [tv]


def test_deterministic_refresh_skips_ai_and_pr_writes():
    from pathlib import Path

    workflow = Path(".github/workflows/pages.yml").read_text()
    assert "deterministic_only:" in workflow
    for name in (
        "Run AI discovery and scraping",
        "Update refresh branch and PR",
        "Close empty refresh PR",
    ):
        step = workflow.split(f"- name: {name}\n")[1].split("- name:", 1)[0]
        assert "!inputs.deterministic_only" in step.split("env:", 1)[0]


def test_keep_unresolved_edition_lookup(tmp_path, monkeypatch):
    path = tmp_path / "releases.json"
    base = dict(
        movie_title="Avatar",
        tmdb_id="19995",
        release_date="2009",
        bluray_url="https://www.blu-ray.com/movies/Avatar-4K-Blu-ray/1/",
        bluray_release_date="2023-06-20",
    )
    path.write_text(json.dumps([base]))
    monkeypatch.setenv("FEL_DISC_CATALOG", str(path))
    film = release_from_dict(dict(base, bluray_url=""))
    special = release_from_dict(
        dict(
            base,
            movie_title="Avatar Special Edition",
            bluray_url="",
            bluray_release_date="",
        )
    )
    assert enrich.disc_candidates([film, special]) == [special]


def test_disc_cache_replay(tmp_path, monkeypatch):
    from reconcile import reconcile_releases

    cases = [
        ("520763", "A Quiet Place Part II", "2021", "A Quiet Place Part II", "2020"),
        (
            "50619",
            "The Twilight Saga: Breaking Dawn - Part 1",
            "2011",
            "Twilight Breaking Dawn Part 1",
            "2011",
        ),
        (
            "50620",
            "The Twilight Saga: Breaking Dawn - Part 2",
            "2012",
            "Twilight Breaking Dawn Part 2",
            "2012",
        ),
        (
            "242",
            "The Godfather: Part III",
            "1990",
            "The Godfather Part III Coda The Death of Michael Corleone",
            "1990",
        ),
    ]
    base = [
        dict(
            tmdb_id=mid,
            movie_title=title,
            release_date=year,
            bluray_url=f"https://www.blu-ray.com/movies/Test-4K-Blu-ray/{mid}/",
            bluray_release_date="2023-11-14",
        )
        for mid, title, year, _, _ in cases
    ]
    path = tmp_path / "releases.json"
    path.write_text(json.dumps(base))
    monkeypatch.setenv("FEL_DISC_CATALOG", str(path))
    rows = [
        release_from_dict(dict(tmdb_id=mid, movie_title=title, release_date=year))
        for mid, _, _, title, year in cases
    ]
    assert enrich.disc_candidates(rows) == []
    result = reconcile_releases(list(map(release_from_dict, base)), rows)
    assert result.merged_count == 3 and not result.additions
    (review,) = result.review_items
    assert review.reason == "ambiguous-edition"
    assert review.release.additional_characteristics["candidate_disc_url"].endswith(
        "/310619/"
    )
    assert all(not row.bluray_url for row in rows)
    # A reviewed spelling alone must not suppress an edition or cover a gap.
    rows[1].movie_title += " Extended Edition"
    rows[2].media_type = "tv"
    base[0]["bluray_release_date"] = ""
    path.write_text(json.dumps(base))
    assert enrich.disc_candidates(rows[:3]) == rows[:3]


def test_archived_coda_is_covered_only_by_verified_trilogy_cut(monkeypatch):
    from pathlib import Path
    from reconcile import reconcile_releases

    folder = Path(__file__).resolve().parents[1] / "data"
    base = next(
        release_from_dict(r)
        for r in json.loads((folder / "releases.json").read_text())
        if r["tmdb_id"] == "242" and r["media_type"] == "movie"
    )
    before = base.to_dict()
    row = release_from_dict(
        dict(
            movie_title="The Godfather Part III Coda The Death of Michael Corleone",
            release_date="1990",
            tmdb_id="242",
            fel_evidence=dict(
                source_url="https://web.archive.org/web/20250308162437/https://discourse.coreelec.org/t/list-of-dolby-vision-p7-fel-films/52523",
                evidence_type="discourse-list",
            ),
        )
    )
    result = reconcile_releases([base], [row])
    assert result.merged_count == 1 and not result.additions and not result.review_items
    assert [r.to_dict() for r in result.releases] == [before]
    assert reconcile_releases([], [row]).review_items
    row.imdb_id = "tt0000001"
    assert reconcile_releases([base], [row]).review_items
    row.imdb_id = base.imdb_id
    monkeypatch.setattr(Path, "read_text", lambda self: "{}")
    assert reconcile_releases([base], [row]).review_items
