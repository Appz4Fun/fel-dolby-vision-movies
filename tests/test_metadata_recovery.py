import json
import httpx
import metadata_recovery as m

URL = "https://www.blu-ray.com/movies/Test-4K-Blu-ray/42/"
ROW = dict(
    movie_title="Test",
    release_date="2026",
    source_url="film-fra-uhd",
    studio="Unknown",
    poster_path="",
    bluray_url="",
    bluray_release_date="",
    tmdb_id="1",
    fel_evidence=dict(evidence_type="hdencode-post", quote="EL"),
)
PAGE = """<div><img src="/flags/FR.png"><div><h1>Test</h1></div></div>
<span class="subheading"><a href="/movies/movies.php?studioid=123">Label</a></span>
<div id="movie_info">Test 4K (2026)</div><a alt="Release Date December 17, 2026"></a>
<div><span class="subheading">Video</span>2160p Dolby Vision</div>"""


def test_fill(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "data/releases.json"
    path.parent.mkdir()
    path.write_text(
        json.dumps(
            [
                ROW,
                dict(ROW, tmdb_id="2"),
                dict(ROW, media_type="tv"),
                dict(ROW, bluray_url=URL, bluray_release_date="2025"),
                dict(ROW, fel_evidence=dict(evidence_type="maintainer-attestation")),
            ]
        )
    )
    (tmp_path / "base").write_text(
        json.dumps([dict(ROW, tmdb_id="2"), dict(ROW, media_type="tv")])
    )
    monkeypatch.setenv("TMDB_API_KEY", "test")
    monkeypatch.setattr(
        m,
        "fetch_tmdb_details",
        lambda *a: dict(production_company="Studio", poster_path="/poster.jpg"),
    )

    def poster(c, p, d):
        d.parent.mkdir(exist_ok=True)
        d.write_bytes(b"image")

    monkeypatch.setattr(m, "download_poster", poster)

    waits = []
    other = URL.replace("42", "43")
    monkeypatch.setattr(
        m.DomainRateLimiter, "wait", lambda self, url: waits.append(url)
    )

    def handle(req):
        assert waits[-1] == str(req.url)
        if str(req.url) == other:
            return httpx.Response(200, text=PAGE.replace("2026", "2006"))
        assert req.url.host == "www.blu-ray.com"
        return httpx.Response(
            200, text=URL + " " + other if req.method == "POST" else PAGE
        )

    factory = httpx.Client
    monkeypatch.setattr(
        m.httpx,
        "Client",
        lambda **kw: factory(transport=httpx.MockTransport(handle), **kw),
    )
    m.main("base")
    assert waits == [m.SEARCH, URL, other, URL]
    new, old, tv, complete, held = json.loads(path.read_text())
    assert new == dict(
        ROW,
        studio="Label",
        production_company="Studio",
        poster_path="data/posters/1.jpg",
        bluray_url=URL,
        bluray_release_date="2026-12-17",
    )
    assert not any(r["bluray_url"] for r in (old, tv, held))
    assert complete["bluray_release_date"] == "2025"


def test_last_resort(tmp_path):
    calls = []

    def handle(req):
        if req.url.host == "api.anthropic.com":
            calls.append(req)
            return httpx.Response(200, json={"content": [{"text": "Alternate"}]})
        if req.method == "POST":
            return httpx.Response(
                200,
                text=URL
                if b"Alternate" in req.content
                else "<script>var urls = new Array();</script>",
            )
        return httpx.Response(200, text=PAGE)

    rows = [ROW.copy(), dict(ROW, tmdb_id="3")]
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        m.recover(client, rows, [], tmp_path, None, "test")
    assert (
        len(calls) == 1 and rows[0]["bluray_url"] == URL and not rows[1]["bluray_url"]
    )


def test_reject(tmp_path, monkeypatch):
    def fail(*a):
        raise httpx.HTTPError("unavailable")

    monkeypatch.setattr(m, "fetch_tmdb_details", fail)
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=PAGE))
    ) as client:
        assert not m.verify(client, URL, dict(ROW, movie_title="Other"))
        for marker in ("usa", "aus", "jpn"):
            assert not m.verify(client, URL, dict(ROW, source_url=f"film-{marker}-uhd"))
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, text=PAGE.replace("Dolby Vision", "HDR10"))
        )
    ) as client:
        assert not m.verify(client, URL, ROW)
    for text in (
        "",
        URL + URL.replace("42", "43"),
        " ".join(URL.replace("42", str(x)) for x in range(7)),
    ):
        row = ROW.copy()
        with httpx.Client(
            transport=httpx.MockTransport(
                lambda r: httpx.Response(200, text=text if r.method == "POST" else PAGE)
            )
        ) as client:
            m.recover(client, [row], [], tmp_path, "test", None)
        assert row == ROW


def test_generic_uhd_among_nine_editions(tmp_path):
    urls = [
        f"https://www.blu-ray.com/movies/Citizen-Vigilante-Blu-ray/{i}/"
        for i in (
            418622,
            415372,
            416519,
            424888,
            424181,
            416317,
            416298,
            416348,
            422693,
        )
    ]
    row = dict(
        ROW,
        movie_title="Citizen Vigilante",
        source_url="film-aut-uhd",
        bluray_release_date="2026-10-15",
    )
    disc = (
        PAGE.replace("FR.png", "AT.png")
        .replace("Test 4K", "<h3>Citizen Vigilante</h3>&nbsp;")
        .replace("December 17", "October 15")
    )

    def handle(req):
        if req.method == "POST":
            assert str(req.url) == m.SEARCH
            return httpx.Response(
                200,
                text=""
                if b"4K" in req.content
                else f"var urls = new Array({','.join(map(repr, urls))});",
            )
        if str(req.url) == urls[5]:
            return httpx.Response(200, text=disc)
        return httpx.Response(
            200,
            text=disc.replace("2160p Dolby Vision", "1080p Audio 2160p Dolby Vision"),
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        m.recover(client, [row], [], tmp_path, None, "unused")
    assert row["bluray_url"] == urls[5]
    assert row["bluray_release_date"] == "2026-10-15"


def test_generic_edition_conflicts(tmp_path):
    url = URL.replace("-4K", "")
    page = PAGE.replace("Test 4K", "Test")
    for results, updates, html in (
        (url, {}, page.replace("2160p", "1080p")),
        (url, {}, page.replace("Dolby Vision", "HDR10")),
        (url, {}, page.replace("Test (2026)", "Test (2025)")),
        (url, {"source_url": "film-aut-uhd"}, page),
        (url, {"bluray_release_date": "2026-10-15"}, page),
        (url + " " + url.replace("42", "43"), {}, page),
    ):
        row = dict(ROW, **updates)
        with httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200, text=results if req.method == "POST" else html
                )
            )
        ) as client:
            m.recover(client, [row], [], tmp_path, None, None)
        assert row == dict(ROW, **updates)


def test_recover_does_not_replace_known_pressing_distributor(tmp_path):
    row = dict(ROW, bluray_url=URL, bluray_release_date="2026-12-17", studio="Label")
    before = row.copy()
    m.recover(None, [row], [], tmp_path, "", "")
    assert row == before


def test_shared_disc_session(tmp_path, monkeypatch):
    from unittest.mock import Mock, call

    monkeypatch.setenv("FEL_DISC_CACHE", str(tmp_path))
    monkeypatch.setenv("CRW_LOCAL", "1")
    with m.Sources(tmp_path) as sources, httpx.Client() as client:
        sources.limiter.wait = Mock()
        sources.crw = Mock()
        other = URL.replace("/42/", "/43/")
        for url in [URL, other, URL]:
            sources.crw.scrape.return_value = {
                "metadata": {"sourceURL": url, "statusCode": 200},
                "rawHtml": "<html>Blu-ray.com" + PAGE + "</html>",
            }
            assert m.verify(client, url, ROW, sources).url == url
        assert sources.limiter.wait.call_args_list == [call(URL), call(other)]
