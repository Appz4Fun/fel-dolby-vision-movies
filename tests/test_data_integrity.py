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
LIST_ONLY = {"movie/580404", "movie/557", "movie/1921", "movie/154207"}
ATTESTED_QUARANTINE = {"movie/120", "movie/2024", "movie/849", "movie/29343"}
PRESSING_REVIEW = {
    "movie/581392": ("Peninsula", "github-list"),
    "movie/134575": ("Secrets of the Heavenly Book", "reddit-list"),
    "movie/776305": ("Belle", "fel-list"),
    "movie/313922": ("Green Room", "fel-list"),
    "movie/122973": ("Hibiscus Town", "reddit-list"),
    "movie/696393": ("Cold Storage", "reddit-list"),
    "movie/616747": ("Haunted Mansion", "github-list"),
    "movie/804150": ("Cocaine Bear", "reddit-list"),
    "movie/324552": ("John Wick: Chapter 2", "google-sheet-row"),
    "movie/296524": ("Deepwater Horizon", "google-sheet-row"),
    "movie/278924": ("Mechanic: Resurrection", "discourse-list"),
    "movie/257088": ("Point Break", "google-sheet-row"),
    "movie/166424": ("Fantastic Four", "fel-list"),
    "movie/262500": ("Insurgent", "google-sheet-row"),
    "movie/157350": ("Divergent", "google-sheet-row"),
    "movie/193756": ("Lone Survivor", "google-sheet-row"),
    "movie/18501": ("Gamer", "fel-list"),
    "movie/9665": ("Glory", "discourse-list"),
    "movie/292674": ("Detective Story", "letterboxd-list"),
    "movie/9453": ("Caligula", "fel-list"),
}
REMUX_ONLY = {"movie/128"}
QUARANTINED = ATTESTED_QUARANTINE | LIST_ONLY | PRESSING_REVIEW.keys() | REMUX_ONLY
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
    assert (LIST_ONLY | PRESSING_REVIEW.keys() | REMUX_ONLY).isdisjoint(approved)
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
        if identity in REMUX_ONLY:
            _check_evidence_fields(item["release"])
            assert release.fel_evidence.evidence_type == "remux-bitstream"
            assert not item.get("shared_source")
            continue
        if identity in LIST_ONLY or identity in PRESSING_REVIEW:
            assert item["shared_source"] is True
            _check_evidence_fields(item["release"])
            if identity in PRESSING_REVIEW:
                assert (
                    release.movie_title,
                    release.fel_evidence.evidence_type,
                ) == PRESSING_REVIEW[identity]
            elif identity == "movie/154207":
                assert release.movie_title == "Hellboy Animated: Iron Shoes"
                assert release.fel_evidence.evidence_type == "list-item"
                assert release.bluray_url.endswith("/231701/")
            else:
                assert release.fel_evidence.evidence_type in {
                    "letterboxd-list",
                    "fel-list",
                }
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
        for key in LIST_ONLY | PRESSING_REVIEW.keys() | REMUX_ONLY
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
    # The shared forum thread identifies many films. The disc URL is specific.
    for key in LIST_ONLY | PRESSING_REVIEW.keys():
        held = release_from_dict(policy["quarantined"][key]["release"])
        alias = replace(
            held, movie_title="Alias", tmdb_id="", imdb_id="", fel_confirmed=True
        )
        other = replace(alias, movie_title="Another film", bluray_url="")
        assert _catalog_inputs([other], [other]) == ([other], [other])
        if held.bluray_url:
            assert _catalog_inputs([alias], [alias]) == ([], [])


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


def test_verified_alternate_pressings_replace_only_the_reviewed_discs():
    from dataclasses import replace

    from artifacts import _catalog_inputs
    from bdinfo import parse

    rejected = json.loads(Path("data/withheld.json").read_text())["rejected_discs"]
    records = json.loads(Path("data/disc_evidence.json").read_text())
    catalog = [
        release_from_dict(row)
        for row in json.loads(Path("data/releases.json").read_text())
    ]
    for key, old_id, new_id, date, playlist, rate, languages in [
        (
            "movie/76600",
            "316453",
            "353522",
            "2024-03-06",
            "00004.MPLS",
            4738,
            ["English", "French", "German", "Italian"],
        ),
        (
            "movie/14069",
            "384926",
            "385953",
            "2026-03-03",
            "00001.MPLS",
            3654,
            ["Chinese", "Japanese"],
        ),
    ]:
        (release,) = [row for row in catalog if row.tmdb_identity == key]
        record = records[key]
        assert release.fel_confirmed and release.audio_languages == languages
        assert release.source_url == record["url"]
        assert release.bluray_url == record["disc"] and release.bluray_url.endswith(
            f"/{new_id}/"
        )
        assert release.bluray_release_date == record["date"] == date
        assert release.fel_evidence.location == record["edition"]
        title = release.movie_title
        info = parse(
            f"{title} ({release.release_date[:4]}) | Disc Title: {title} "
            + " ".join(record["report"].split())
        )
        assert (
            info
            and info.playlist == playlist
            and info.enhancement == rate == record["kbps"]
        )
        assert info.summary() == release.fel_evidence.quote
        assert rejected[key].endswith(f"/{old_id}/")
        old = replace(release, bluray_url=rejected[key] + "?ref=old")
        assert _catalog_inputs([old, release], [old, release]) == ([release], [release])


def test_narnia_french_bd100_does_not_claim_the_bd66_listing():
    from dataclasses import replace

    from artifacts import _catalog_inputs

    rows = json.loads(Path("data/releases.json").read_text())
    (disc,) = [
        release_from_dict(row)
        for row in rows
        if row["tmdb_id"] == "411" and row["media_type"] == "movie"
    ]
    key = disc.tmdb_identity
    evidence = json.loads(Path("data/disc_evidence.json").read_text())[key]
    assert disc.fel_confirmed and not disc.bluray_url and not evidence.get("disc")
    assert "BD-100" in evidence["edition"] and "DV-FEL" in disc.fel_evidence.quote
    assert evidence["url"] == disc.source_url and evidence["kbps"] == 6513
    assert "94,610,623,788 bytes" in evidence["report"]
    assert "5034 kbps" in evidence["report"]
    rejected = json.loads(Path("data/withheld.json").read_text())["rejected_discs"]
    assert rejected[key].endswith("/424254/")
    wrong = replace(disc, bluray_url=rejected[key] + "?ref=old")
    assert _catalog_inputs([wrong, disc], [disc, wrong]) == ([disc], [disc])


def test_disc_sample_publication_requires_exact_edition_and_full_report():

    root = Path(__file__).resolve().parents[1]
    records = json.loads((root / "data/disc_evidence.json").read_text())
    releases = json.loads((root / "data/releases.json").read_text())
    for row in releases:
        if row["fel_evidence"]["evidence_type"] != "bitstream-verification":
            continue
        key = row["media_type"] + "/" + row["tmdb_id"]
        entry = records[key]
        assert (
            entry["disc"] == row["bluray_url"]
            and entry["date"] == row["bluray_release_date"]
        )
        assert entry["url"] == row["source_url"] == row["fel_evidence"]["source_url"]
        proof = entry["bitstream"]
        assert proof["classification"] == "P7 FEL"
        assert re.fullmatch("[a-f0-9]{64}", proof["report_sha256"])
        doc = root / "docs/bitstreams" / (row["tmdb_id"] + ".md")
        assert proof["proof"].endswith(doc.relative_to(root).as_posix())
        note = doc.read_text()
        assert "Pending verification" not in note
        assert entry["disc"] in note and entry["report"] in note
        assert proof["rpu_sha256"] in note and proof["summary"] in note
        assert row["fel_evidence"]["location"] in entry["report"]


def test_mononoke_full_remux_does_not_certify_a_retail_pressing():
    from mdblist_sync import catalog_movies
    from trakt_sync import extract_imdb_ids

    rows = json.loads(Path("data/releases.json").read_text())
    assert all(release_from_dict(r).tmdb_identity != "movie/128" for r in rows)
    assert 128 not in catalog_movies(Path("data/releases.json"))
    assert "tt0119698" not in extract_imdb_ids(rows)[0]
    held = json.loads(Path("data/withheld.json").read_text())["quarantined"][
        "movie/128"
    ]
    row = held["release"]
    lead = held["disc_lead"]
    assert lead["catalog_number"] == "WDUG-1196" and lead["country"] == "Japan"
    assert lead["date"] == row["bluray_release_date"]
    assert lead["url"] == row["bluray_url"]
    assert "playlist" not in lead
    assert row["fel_confirmed"] is False and row["imdb_id"] == "tt0119698"
    assert row["release_date"] == "1997-07-12"
    assert row["film_studio"] == "Toho"
    assert row["studio"] == row["production_company"] == "Studio Ghibli"
    assert row["audio_languages"] == ["Japanese"] and row["english_audio"] == "No"
    assert row["bluray_url"].endswith("/410504/")
    assert row["bluray_release_date"] == "2026-06-24"
    assert Path(row["poster_path"]).is_file()
    evidence = row["fel_evidence"]
    assert evidence["evidence_type"] == "remux-bitstream"
    assert "exact pressing unconfirmed" in evidence["quote"].lower()
    details = row["additional_characteristics"]
    assert details["pressing_confirmed"] is False
    assert details["candidate_pressing"]["catalog_number"] == "WDUG-1196"
    assert "bitstream_verification" not in details
    proof = details["remux_verification"]
    assert proof["classification"] == "P7 FEL"
    assert proof["frames"] == proof["el_frames"] == proof["fel_rpus"] == 191878
    assert proof["residuals_enabled"] == proof["frames"]
    note = Path("docs/bitstreams/128.md").read_text()
    assert row["bluray_url"] in note and evidence["quote"] in note
    assert proof["bl_kbps"] > proof["el_kbps"] > 2100
    for layer in ("bl_kbps", "el_kbps"):
        assert f"{proof[layer]:,} kbps" in evidence["quote"]
    assert proof["rpu_sha256"] == (
        "5350956391c728b469c293ea312d95ea9b5720004c723a60a835de35b869206b"
    )
    assert proof["rpu_sha256"] in note
    records = json.loads(Path("data/disc_evidence.json").read_text())
    assert "bitstream" not in records.get("movie/128", {})


def test_paddington_uk_and_stranger_things_disc_scope():
    import json
    from pathlib import Path

    records = json.loads(Path("data/disc_evidence.json").read_text())
    uk = records["movie/346648"]
    (movie,) = [
        x
        for x in json.loads(Path("data/releases.json").read_text())
        if x["tmdb_id"] == "346648"
    ]
    assert movie["bluray_url"] == uk["disc"] and uk["disc"].endswith("/192897/")
    assert movie["bluray_release_date"] == uk["date"] == "2018-03-12"
    assert movie["studio"] == "StudioCanal"
    assert "00800.MPLS" in uk["report"] and "8125 kbps" in uk["report"]
    assert json.loads(Path("data/withheld.json").read_text())["rejected_discs"][
        "movie/346648"
    ].endswith("/380371/")
    disc = json.loads(Path("data/tv_disc_evidence.json").read_text())[
        "tv/66732/season/3/disc/2"
    ]
    assert disc["title"] in disc["report"] and "00006.MPLS" in disc["report"]
    assert "7388 kbps" in disc["report"]


def test_now_you_see_me_french_theatrical_evidence():
    from artifacts import _catalog_inputs
    from dv_analyzer import load_evidence_index

    rows = json.loads(Path("data/releases.json").read_text())
    (film,) = [
        release_from_dict(r)
        for r in rows
        if r["tmdb_id"] == "75656" and r["media_type"] == "movie"
    ]
    assert film.fel_confirmed and film.imdb_id == "tt1670345"
    assert _catalog_inputs([film], []) == ([film], [])
    product = json.loads(Path("data/retail/products.json").read_text())["318177"]
    assert film.bluray_url == product["url"]
    assert film.bluray_release_date == product["listing_date"] == "2022-07-27"
    assert (
        product["market"] == "FR" and product["identifiers"]["ean"] == "3475001063410"
    )
    assert film.audio_languages == ["English", "French"]
    assert film.studio == "M6 Vidéo" and Path(film.poster_path).is_file()
    proof = film.additional_characteristics["bitstream_verification"]
    assert proof["disc"] == film.bluray_url
    assert proof["disc_sample_frames"] == 954
    assert proof["remux_frames"] == 165944
    assert proof["remux_non_neutral_frames"] == 165727
    assert film.source_url.endswith("/docs/bitstreams/75656.md")
    assert proof["remux_rpu_sha256"] in Path("docs/bitstreams/75656.md").read_text()
    assert "Full remux scan only" in film.fel_evidence.quote

    ev_text = Path("data/evidence/movie-75656.json").read_text(encoding="utf-8")
    assert "Flights" not in ev_text
    idx = load_evidence_index()
    bundle = idx["by_identity"]["movie/75656"]
    assert bundle["bluray_url"] == film.bluray_url
    assert bundle["ffprobe"]["available"] and bundle["mediainfo"]["available"]
    assert bundle["dovi_tool"]["fel_frames"] == 165944
    assert bundle["dovi_tool"]["residual_check"]["non_neutral_frames"] == 165727
    assert all(
        not t["repo"].startswith("http") for t in bundle["provenance"]["tools"].values()
    )


def test_westworld_flat_exception_is_limited_to_documented_streams():
    import hashlib

    rows = json.loads(Path("data/releases.json").read_text())
    (season,) = [
        r
        for r in rows
        if r.get("media_type") == "tv"
        and r["tmdb_id"] == "63247"
        and r["movie_title"] == "Westworld: Season 1"
    ]
    assert (
        season["fel_confirmed"]
        and not season["bluray_url"]
        and not season["bluray_release_date"]
    )
    assert season["additional_characteristics"]["dv_classification"] == "FEL – Flat"
    evidence = json.loads(Path("data/tv_disc_evidence.json").read_text())
    proof = Path("docs/bitstreams/westworld-s1.md").read_text()
    clips = []
    for i in range(1, 4):
        disc = evidence[f"tv/63247/season/1/disc/{i}"]
        assert hashlib.sha256(disc["report"].encode()).hexdigest() in proof
        assert len({c["clip"] for c in disc["streams"]}) == len(disc["streams"])
        clips.extend(disc["streams"])
    assert len(clips) == 10
    assert sum(c["fel_frames"] for c in clips) == 891932
    assert all(c["mel_frames"] == c["non_neutral_frames"] == 0 for c in clips)
    assert all(119 <= c["el_kbps"] <= 120 for c in clips)
