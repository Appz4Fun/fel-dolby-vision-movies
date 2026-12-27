"""Invariants over the committed data/releases.json dataset."""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from artifacts import _sort_key
from models import release_from_dict


def test_releases_json_is_sorted_newest_first():
    # data/releases.json is the machine-readable dataset consumers read
    # directly, and the pipeline always writes it sorted newest-first
    # (artifacts._sort_key). A manual date correction must move the row to
    # its sorted position, or the committed file silently diverges from the
    # order the next pipeline write would produce.
    raw = json.loads(Path("data/releases.json").read_text(encoding="utf-8"))
    keys = [_sort_key(release_from_dict(item)) for item in raw]
    assert keys == sorted(keys)


# Only the maintainer can approve edits to the attestation fixture. Keep it
# independent of the scraper so a refresh cannot grant itself an exception.
HYBRIDS = {"movie/157336", "movie/278"}  # Interstellar, The Shawshank Redemption
LIST_ONLY = {"movie/580404", "movie/557", "movie/1921"}
ATTESTED_QUARANTINE = {"movie/120", "movie/2024", "movie/849", "movie/29343"}
QUARANTINED = ATTESTED_QUARANTINE | LIST_ONLY
HYBRID_MARKER = re.compile(
    r"(?<![a-z0-9])hybrid(?![a-z0-9])|hdr10[\W_]*only|injected (?:dolby vision|dv|rpu)",
    re.I,
)


def _check_evidence_fields(row):
    # Validate the raw JSON before model defaults can hide missing fields.
    title = row["movie_title"]
    evidence = row.get("fel_evidence")
    assert isinstance(evidence, dict), title
    for field in ("source_url", "quote", "evidence_type"):
        value = evidence.get(field)
        assert isinstance(value, str), (title, field)
        assert value.strip().lower() not in {"", "unknown"}, (title, field)
    source = urlsplit(evidence["source_url"])
    assert source.scheme in {"http", "https"} and source.hostname, title
    assert row.get("source_url") == evidence["source_url"], title


def test_catalog_evidence():
    rows = json.loads(Path("data/releases.json").read_text(encoding="utf-8"))
    approved = json.loads(
        Path("tests/fixtures/maintainer_attestations.json").read_text(encoding="utf-8")
    )
    withdrawn = HYBRIDS | QUARANTINED
    assert HYBRIDS | ATTESTED_QUARANTINE <= approved.keys()
    assert LIST_ONLY.isdisjoint(approved)
    seen = set()
    for row in rows:
        title = row["movie_title"]
        _check_evidence_fields(row)
        evidence = row["fel_evidence"]
        identity = release_from_dict(row).tmdb_identity
        assert identity not in withdrawn, title
        if identity in approved:
            assert identity not in seen, title
            seen.add(identity)
            assert evidence["evidence_type"] == "maintainer-attestation", title
            assert approved[identity] == {
                "movie_title": title,
                "imdb_id": row["imdb_id"],
                "source_url": evidence["source_url"],
                "quote": evidence["quote"],
            }, title
        else:
            assert not re.search(
                "maintainer|attestation",
                evidence["evidence_type"] + " " + evidence["quote"],
                re.I,
            ), title

        # Look for explicit hybrid disclosures even on mislabelled rows.
        for value in (
            evidence["quote"],
            evidence["source_url"],
            evidence["evidence_type"],
            row.get("source_label", ""),
            row.get("release_url", ""),
            row.get("bluray_url", ""),
        ):
            assert not HYBRID_MARKER.search(value), title
    assert seen == approved.keys() - withdrawn


def test_withheld_releases_keep_original_evidence_out_of_catalog():
    withheld = json.loads(Path("data/withheld.json").read_text())
    original = json.loads(
        Path("tests/fixtures/maintainer_attestations.json").read_text()
    )
    assert set(withheld["excluded"]) == HYBRIDS
    assert set(withheld["quarantined"]) == QUARANTINED
    for identity, item in withheld["quarantined"].items():
        assert item["reason"].strip()
        release = release_from_dict(item["release"])
        assert release.tmdb_identity == identity
        assert release.fel_confirmed is False
        if identity in LIST_ONLY:
            assert item["shared_source"] is True
            _check_evidence_fields(item["release"])
            assert release.fel_evidence.evidence_type in {"letterboxd-list", "fel-list"}
            continue
        assert release.fel_evidence.quote == original[identity]["quote"]
        assert release.source_url == original[identity]["source_url"]


def test_refresh_cannot_restore_withheld_movies(tmp_path):
    from dataclasses import replace
    from artifacts import publish_outputs
    from models import FelEvidence, FelRelease

    original = json.loads(
        Path("tests/fixtures/maintainer_attestations.json").read_text()
    )
    blocked = [
        FelRelease(
            item["movie_title"],
            FelEvidence(item["source_url"], item["quote"], "ai-extracted"),
            tmdb_id=identity.split("/")[1],
            imdb_id=item["imdb_id"],
        )
        for identity, item in original.items()
        if identity in HYBRIDS | QUARANTINED
    ]
    policy = json.loads(Path("data/withheld.json").read_text())
    blocked.extend(
        replace(
            release_from_dict(policy["quarantined"][key]["release"]), fel_confirmed=True
        )
        for key in LIST_ONLY
    )
    directory = tmp_path / "data"
    directory.mkdir()
    (directory / "releases.json").write_text(json.dumps([r.to_dict() for r in blocked]))
    assert not publish_outputs([], tmp_path)
    assert not publish_outputs(blocked, tmp_path)
    assert not publish_outputs(
        [replace(r, movie_title="Alias", tmdb_id="") for r in blocked], tmp_path
    )
    assert not publish_outputs(
        [replace(r, tmdb_id="", imdb_id="") for r in blocked], tmp_path
    )
    # A different year is a distinct edition only with independent evidence.
    other = replace(
        blocked[0],
        tmdb_id="",
        imdb_id="",
        release_date="1930",
        fel_evidence=FelEvidence(
            "https://example.org/1930", "Earlier film", "ai-extracted"
        ),
    )
    tv = replace(
        blocked[0],
        movie_title="A Series",
        release_date="2016",
        media_type="tv",
        imdb_id="",
        fel_evidence=FelEvidence(
            "https://example.org/series", "A Series", "ai-extracted"
        ),
    )
    assert {r.movie_title for r in publish_outputs([tv, other], tmp_path)} == {
        tv.movie_title,
        other.movie_title,
    }


def test_quarantine_blocks_unresolved_edition_aliases_by_either_link(tmp_path):
    from dataclasses import replace
    from artifacts import publish_outputs

    policy = json.loads(Path("data/withheld.json").read_text())
    patriot = release_from_dict(policy["quarantined"]["movie/2024"]["release"])
    alias = replace(
        patriot, movie_title="The Patriot (Extended Cut)", tmdb_id="", imdb_id=""
    )
    source_only = replace(alias, bluray_url="")
    disc_only = replace(
        alias,
        fel_evidence=replace(
            alias.fel_evidence, source_url="https://example.org/other"
        ),
        bluray_url=alias.bluray_url + "?ref=other",
    )
    assert not publish_outputs([source_only, disc_only], tmp_path)
    assert publish_outputs([replace(disc_only, bluray_url="")], tmp_path)


def test_quarantine_preserves_other_films_on_shared_lists():
    from dataclasses import replace
    from artifacts import _catalog_inputs

    policy = json.loads(Path("data/withheld.json").read_text())
    spider = release_from_dict(policy["quarantined"]["movie/557"]["release"])
    # The shared forum thread identifies many films. The disc URL is specific.
    alias = replace(
        spider, movie_title="Alias", tmdb_id="", imdb_id="", fel_confirmed=True
    )
    other = replace(alias, movie_title="Another film", bluray_url="")
    assert _catalog_inputs([other, alias], [other, alias]) == ([other], [other])


def test_citizen_vigilante_and_rouge_pressings():
    catalog = {
        r["tmdb_id"]: r
        for r in json.loads(Path("data/releases.json").read_text())
        if r["media_type"] == "movie"
    }
    citizen = catalog["1413976"]
    assert (
        citizen["bluray_url"]
        == "https://www.blu-ray.com/movies/Citizen-Vigilante-Blu-ray/416317/"
    )
    assert citizen["bluray_release_date"] == "2026-10-15"
    rouge = catalog["68883"]
    assert "2147 kbps" in rouge["fel_evidence"]["quote"]
    check = rouge["additional_characteristics"]["bitstream_verification"]
    assert check["disc"] == rouge["bluray_url"]
    assert "74,838" in check["summary"] and "Profile 7 FEL" in check["summary"]
    assert "51:58.25" in check["summary"]
