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
    assert HYBRIDS <= approved.keys()
    seen = set()
    for row in rows:
        title = row["movie_title"]
        _check_evidence_fields(row)
        evidence = row["fel_evidence"]
        identity = release_from_dict(row).tmdb_identity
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

        if identity in HYBRIDS:
            assert row.get("bluray_url") == "", title
        else:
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
    assert seen == approved.keys()
