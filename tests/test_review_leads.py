import httpx

from enrich import StaticTmdbResolver, enrich_releases
from google_sheets import parse_always_fel_sheet, parse_google_sheet_releases
from models import FelRelease, FelEvidence
from reconcile import reconcile_releases


def film(title, year, tmdb, imdb):
    return FelRelease(
        movie_title=title,
        release_date=year,
        tmdb_id=tmdb,
        imdb_id=imdb,
        fel_evidence=FelEvidence(
            source_url="https://example.com", quote="original", evidence_type="fixture"
        ),
    )


def test_identity_recovery():
    catalog = [
        film("The Evil Dead", "1981", "764", "tt0083907"),
        film("Knock at the Cabin", "2023", "631842", "tt15679400"),
        film("You're Next", "2013", "83899", "tt1853739"),
        film("Evil Dead", "2013", "109428", "tt1288558"),
    ]
    rows = parse_google_sheet_releases(
        "Film,DV Source\nEvil Dead (1981),BD-FEL", "sheet"
    )
    rows.extend(
        [
            film("Knock at the Cabin", "2023", "", ""),
            film("You're Next", "2011", "", ""),
        ]
    )
    records = {
        (r.movie_title, r.release_date): dict(
            title=r.movie_title,
            year=r.release_date,
            tmdb_id=r.tmdb_id,
            imdb_id=r.imdb_id,
        )
        for r in catalog
    }
    records["Knock at the Cabin", "2023"]["imdb_id"] = "tt8272064"
    records["Evil Dead", "1981"] = records["Evil Dead", "2013"]
    dates = {"764": "1983-01-16", "631842": "2023-02-01", "83899": "2013-08-22"}
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200, json={"release_date": dates[req.url.path.split("/")[-1]]}
            )
        )
    ) as client:
        enrich_releases(
            rows, StaticTmdbResolver(records), client=client, api_key="test"
        )
    assert [(r.tmdb_identity, r.imdb_id) for r in rows] == [
        (r.tmdb_identity, r.imdb_id) for r in catalog[:3]
    ]
    assert reconcile_releases(catalog, rows).merged_count == 3


def test_sheet_review_boundaries():
    rows = parse_google_sheet_releases(
        "Film,DV Source\nPaddington 2 (2017) GER,BD-FEL\nStranger Things,BD FEL",
        "sheet",
    )
    rows += parse_always_fel_sheet(
        "Film,Peak brightness is wrong\nEvil Dead II,Yes\nF9,Unknown\nScream,Yes",
        "sheet",
    )
    catalog = [
        film("Paddington 2", "2017", "346648", "tt4468740"),
        film("Evil Dead II: Dead by Dawn", "1987", "765", "tt0092991"),
        film("F9: The Fast Saga", "2021", "385128", "tt5433138"),
        film("Scream", "1996", "4232", "tt0117571"),
        film("Scream", "2022", "646385", "tt11245972"),
    ]
    result = reconcile_releases(catalog, rows)
    assert result.merged_count == 2
    assert not result.additions
    assert [i.reason for i in result.review_items] == [
        "ambiguous-edition",
        "missing-season",
        "ambiguous-yearless-title",
    ]
    assert (
        result.review_items[0]
        .release.additional_characteristics["candidate_disc_url"]
        .endswith("/193791/")
    )
    assert rows[0].release_date == "2017"
    assert rows[1].media_type == "tv"
    assert all(r.fel_evidence.quote == "original" for r in result.releases)
    catalog[1].media_type = "tv"
    catalog[2].imdb_id = "tt0000001"
    assert reconcile_releases(catalog, rows).merged_count == 0


def test_other_german_disc_never_uses_default_lookup():
    rows = parse_google_sheet_releases(
        "Film,DV Source\nExample (1999) ger,FEL", "sheet"
    )
    with httpx.Client(transport=httpx.MockTransport(lambda req: None)) as client:
        enrich_releases(rows, None, client=client, api_key="test")
    assert rows[0].additional_characteristics["disc_country"] == "DE"
    assert reconcile_releases([], rows).review_items[0].reason == "ambiguous-edition"


def test_reviewed_sheet_leads_are_scoped():
    tv = parse_google_sheet_releases(
        "Film,DV Source\nStranger Things,BD FEL",
        "https://docs.google.com/spreadsheets/d/15i0a84uiBtWiHZ5CXZZ7wygLFXwYOd84/edit?gid=828864432#gid=828864432",
    )
    movies = parse_always_fel_sheet(
        "Film,Peak brightness is wrong\nScream,Yes",
        "https://docs.google.com/spreadsheets/d/1WiD-lECLFdOhCTW8_o9z92_-frsT-CSgo9xPuCcEpmQ/edit?usp=sharing",
    )
    catalog = [
        film("Scream", "1996", "4232", "tt0117571"),
        film("Scream", "2022", "646385", "tt11245972"),
    ]
    result = reconcile_releases(catalog, tv + movies)
    assert result.merged_count == 2 and not result.review_items
    assert (
        reconcile_releases(catalog[:1], movies).review_items[0].reason
        == "ambiguous-yearless-title"
    )
    tv[0].additional_characteristics["season"] = "4"
    assert reconcile_releases(catalog, tv).review_items[0].reason == "missing-season"
