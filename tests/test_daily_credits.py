import json
import runpy
from contextlib import ExitStack
from pathlib import Path

import httpx
import pytest

import credits
import metadata_recovery as recovery

ARTICLE = "https://en.wikipedia.org/wiki/After_Hours_(film)"
DISC = "https://www.blu-ray.com/movies/After-Hours-4K-Blu-ray/336582/"
MOVIE = dict(
    movie_title="After Hours",
    tmdb_id="10843",
    imdb_id="tt0088680",
    release_date="1985-09-13",
    poster_path="data/posters/10843.jpg",
    film_studio="Unknown",
    studio="Unknown",
    production_company="Unknown",
    source_url="after-hours-usa-uhd",
    bluray_url=DISC,
    bluray_release_date="2023-07-11",
    fel_evidence=dict(evidence_type="ai-extracted", quote="FEL"),
)
HTML = f"""<link rel="canonical" href="{ARTICLE}">
<table class="infobox">
<tr><th>Production company</th><td>Double Play</td></tr>
<tr><th>Distributed by</th><td>The Geffen Company (through <a>Warner Bros.</a>)<sup>[1]</sup></td></tr>
</table>"""
PRODUCT = """<div><img src="/flags/US.png"><div><h1>After Hours</h1></div></div>
<span class="subheading"><a href="/movies/movies.php?studioid=3">Criterion</a></span>
<div id="movie_info">After Hours 4K (1985)</div><a alt="Release Date July 11, 2023"></a>
<div><span class="subheading">Video</span>2160p Dolby Vision</div>"""


def mapping(*urls):
    return httpx.Response(
        200, json={"results": {"bindings": [{"article": {"value": u}} for u in urls]}}
    )


def test_new_movie_and_season_cached_separately(tmp_path, monkeypatch):
    base = dict(MOVIE, media_type="tv", movie_title="Show: The Complete First Season")
    season = dict(base, movie_title="Show: The Complete Second Season", studio="Label")
    calls = []

    def request(req):
        calls.append(req.url.host)
        if req.url.host == "query.wikidata.org":
            assert 'wdt:P345 "tt0088680"' in req.url.params["query"]
            return mapping(ARTICLE)
        if str(req.url) == DISC:
            return httpx.Response(200, text=PRODUCT)
        assert req.url.host == "api.themoviedb.org"
        tv = req.url.path == "/3/tv/10843"
        return httpx.Response(
            200,
            json={
                "networks": [{"name": "Network"}],
                "production_companies": [{"name": "TV Co" if tv else "Double Play"}],
            },
        )

    class LocalClient(ExitStack):
        def scrape(self, url, **kwargs):
            assert url == ARTICLE and kwargs["formats"] == ["rawHtml"]
            calls.append("crw")
            return {"metadata": {"statusCode": 200, "sourceURL": url}, "rawHtml": HTML}

    monkeypatch.setattr(credits, "CrwClient", LocalClient)
    monkeypatch.setenv("CRW_LOCAL", "1")
    for attempt in range(2):
        rows = [MOVIE.copy(), base.copy(), season.copy()]
        with (
            httpx.Client(transport=httpx.MockTransport(request)) as client,
            credits.Sources(tmp_path) as sources,
        ):
            recovery.recover(
                client, rows, [base], tmp_path, "private-key", None, sources=sources
            )
        assert rows == [
            dict(
                MOVIE,
                film_studio="Warner Bros.",
                studio="The Criterion Collection",
                production_company="Double Play",
            ),
            base,
            dict(season, film_studio="Network", production_company="TV Co"),
        ]
        assert sorted(calls) == sorted(
            ["api.themoviedb.org"] * 2
            + ["crw", "query.wikidata.org", "www.blu-ray.com"]
        )
    assert all("private-key" not in p.read_text() for p in tmp_path.iterdir())


def test_infobox_rejects_wrong_or_ambiguous_credit():
    assert not credits.distributor(HTML, "https://en.wikipedia.org/wiki/Other")
    assert not credits.distributor(
        HTML.replace("Distributed by", "Produced by"), ARTICLE
    )
    for value in ("A (US)<br>B (UK)", "<ul><li>A</li><li>B</li></ul>", "Unknown", ""):
        assert not credits.distributor(
            HTML.replace("The Geffen Company (through <a>Warner Bros.</a>)", value),
            ARTICLE,
        )
    assert (
        credits.distributor(
            HTML.replace(
                "The Geffen Company (through <a>Warner Bros.</a>)",
                "Walt Disney Studios<br>Motion Pictures",
            ),
            ARTICLE,
        )
        == "Walt Disney Studios Motion Pictures"
    )


def test_daily_wiring():
    workflow = Path(".github/workflows/pages.yml").read_text()
    step = workflow.split("- name: Recover missing metadata", 1)[1].split("- name:", 1)[
        0
    ]
    assert (
        "CRW_LOCAL" in step
        and "FEL_CREDIT_CACHE" in step
        and "--require-credits" in step
    )
    assert "ANTHROPIC" not in step and "OPENAI" not in step
    assert (
        workflow.index("python -m main ai-scrape")
        < workflow.index("python -m metadata_recovery")
        < workflow.index("python -m main pr-summary")
    )


def test_strict_daily_retries_and_never_uses_ai(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    path = Path("data/releases.json")
    path.parent.mkdir()
    original = json.dumps([dict(MOVIE, bluray_url="", bluray_release_date="")])
    path.write_text(original)
    Path("base").write_text("[]")
    monkeypatch.setenv("FEL_CREDIT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "unused")
    monkeypatch.setenv("TMDB_API_KEY", "test")
    available = False

    def request(req):
        if req.url.host == "query.wikidata.org":
            return httpx.Response(503)
        if req.url.host == "api.themoviedb.org":
            return httpx.Response(
                200, json={"production_companies": [{"name": "Producer"}]}
            )
        if str(req.url) == recovery.SEARCH:
            return httpx.Response(200, text=DISC if available else "var urls = [];")
        assert str(req.url) == DISC
        return httpx.Response(200, text=PRODUCT)

    factory = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: factory(transport=httpx.MockTransport(request), **kw),
    )
    monkeypatch.setattr(recovery.DomainRateLimiter, "wait", lambda *args: None)
    with pytest.raises(SystemExit, match="Incomplete release credits"):
        recovery.main("base", require_credits=True)
    assert path.read_text() == original
    assert (
        'Missing credits "After Hours" Studio, Disc distributor'
        in capsys.readouterr().out
    )
    available = True
    path.write_text(
        json.dumps([dict(json.loads(original)[0], film_studio="Verified studio")])
    )
    recovery.main("base", require_credits=True)
    assert json.loads(path.read_text()) == [
        dict(
            MOVIE,
            film_studio="Verified studio",
            studio="The Criterion Collection",
            production_company="Producer",
        )
    ]


def test_movie_identity_ambiguity_and_cache_expiry(tmp_path, monkeypatch):
    row = dict(MOVIE, imdb_id="")
    urls = [ARTICLE]

    def request(req):
        assert 'wdt:P4947 "10843"' in req.url.params["query"]
        return mapping(*urls)

    with (
        credits.Sources(tmp_path) as sources,
        httpx.Client(transport=httpx.MockTransport(request)) as client,
    ):
        assert not sources.movie_studio(
            client, dict(row, tmdb_id="", imdb_id='tt0088680"')
        )
        monkeypatch.delenv("CRW_LOCAL", raising=False)
        with pytest.raises(ValueError, match="Local CRW"):
            sources.movie_studio(client, row)
        monkeypatch.setenv("CRW_LOCAL", "1")
        for urls in ([], [ARTICLE, ARTICLE], ["https://other.example/"]):
            assert not sources.movie_studio(client, row)
        urls = [ARTICLE]
        monkeypatch.setattr(sources.limiter, "wait", lambda url: None)

        class Scraper:
            def scrape(self, *args, **kwargs):
                return {
                    "metadata": {"statusCode": 200, "sourceURL": target},
                    "rawHtml": body,
                }

        sources.crw = Scraper()
        for target, body in (("wrong", HTML), (ARTICLE, "empty")):
            assert not sources.movie_studio(client, row)
        assert not list(tmp_path.iterdir())
        body = HTML
        assert sources.movie_studio(client, row) == "Warner Bros."
        path = next(tmp_path.iterdir())
        for broken in ("invalid json", "{}"):
            path.write_text(broken)
            assert sources.movie_studio(client, row) == "Warner Bros."
        monkeypatch.setattr(credits, "TTL", 0)
        body = HTML.replace("Warner Bros.", "Updated")
        assert sources.movie_studio(client, row) == "Updated"


def test_cached_disc_never_crosses_pressings(tmp_path):
    def request(req):
        return httpx.Response(200, text=PRODUCT)

    with (
        credits.Sources(tmp_path) as sources,
        httpx.Client(transport=httpx.MockTransport(request)) as client,
    ):
        for changes, expected in [
            ({}, "The Criterion Collection"),
            ({"source_url": "film-fra-uhd"}, "Unknown"),
            ({"bluray_release_date": "2025-08-01"}, "Unknown"),
            ({"studio": "Known", "bluray_release_date": ""}, "Known"),
        ]:
            row = dict(MOVIE, film_studio="Studio", **changes)
            recovery.recover(client, [row], [], tmp_path, None, None, sources=sources)
            assert row["studio"] == expected


def test_protected_rows_checked_without_editing(tmp_path):
    held = dict(MOVIE, fel_evidence={"evidence_type": "maintainer-attestation"})
    hybrid = dict(MOVIE, fel_evidence={"evidence_type": "legacy", "quote": "hybrid"})
    rows = [held, hybrid]
    before = json.dumps(rows)
    with credits.Sources(tmp_path) as sources:
        additions = recovery.recover(
            None, rows, [], tmp_path, None, None, sources=sources
        )
    assert json.dumps(rows) == before
    assert additions == rows
    with pytest.raises(SystemExit, match="Incomplete release credits"):
        recovery.require_complete(additions)


def test_live_credits_check_is_read_only():
    workflow = Path(".github/workflows/pages.yml").read_text()
    scrape, checks = workflow.split("  verify-credits:\n")
    diagnostic, reddit = checks.split("  verify-reddit:\n")
    assert "&& !inputs.verify_reddit && !inputs.verify_credits" in scrape
    assert "if: inputs.verify_reddit && !inputs.verify_credits" in reddit
    for required in (
        "if: github.ref == 'refs/heads/main' && inputs.verify_credits",
        "contents: read",
        "persist-credentials: false",
        "reddit-scraper",
        'CRW_LOCAL: "1"',
        "secrets.TMDB_API_KEY",
        "python scripts/verify_credits.py",
    ):
        assert required in diagnostic
    for forbidden in ("ANTHROPIC", "OPENAI", "ai-scrape", "git push", "gh pr"):
        assert forbidden not in diagnostic


def test_after_hours_live_credit_expectations():
    verify = runpy.run_path("scripts/verify_credits.py")["verify_after_hours"]
    original = dict(
        MOVIE,
        film_studio="Warner Bros.",
        studio="The Criterion Collection",
        production_company="Double Play Productions",
    )
    verify(original, original)
    short = dict(original, production_company="Double Play")
    verify(original, short)
    for change in (
        {"production_company": "Unknown"},
        {"production_company": "Warner Bros."},
        {"film_studio": "Double Play"},
        {"studio": "Warner Bros."},
        {"bluray_url": ""},
    ):
        with pytest.raises(SystemExit):
            verify(original, dict(short, **change))
