from contextlib import nullcontext
import json
from unittest.mock import Mock

import pytest
import bluray
import compare
import reddit_review
import reddit_search
from test_bdinfo import SOURCE, ROW


def test_decisions(monkeypatch, tmp_path):
    log = tmp_path / "audit"
    monkeypatch.setenv("FEL_REVIEW_AUDIT", str(log))
    client = Mock()
    client.structured_response.side_effect = [
        '{"0":"approve","1":"mel"}',
        '{"0":true}',
        '{"0":"unknown"}',
    ]
    row = {"title": "Example", "year": "1998", "evidence": "sample"}
    assert compare.review_ids(client, "", {"0": row, "1": row}, "Final Astra") == {
        "0": True,
        "1": False,
    }
    for _ in range(2):
        with pytest.raises(compare.AIResponseFormatError):
            compare.review_ids(client, "", {"0": row})
    compare.validate_ai_candidates([ROW], SOURCE.replace("18,041", "1,010"))
    assert [json.loads(x)["reason"] for x in log.read_text().splitlines()] == [
        "approve",
        "mel",
        "invalid-bdinfo",
    ]


def test_disc_cache(monkeypatch, tmp_path):
    monkeypatch.setenv("FEL_DISC_CACHE", str(tmp_path))
    url = "https://www.blu-ray.com/search/?x"
    get = Mock(
        side_effect=[
            (url, "<html>Blu-ray.com</html>"),
            (url, "error42"),
            (url, ""),
            ValueError(),
        ]
    )
    monkeypatch.setattr(bluray.Sources, "public_page", get)
    with bluray.BlurayResolver(cache_path=tmp_path / "file") as resolver:
        with pytest.raises(bluray.BlurayBlockedError):
            bluray.disc_get(resolver.client, "https://invalid.example/")
        assert bluray.disc_get(resolver.client, url).status_code == 200
        monkeypatch.setattr(
            bluray, "_search_keywords", lambda title: [("one", ("one",))]
        )
        get.side_effect = [
            (url, "<html>Blu-ray.com</html>"),
            (url, "error42"),
        ]
        assert resolver.resolve("one", "2002") is None
        for _ in range(4):
            with pytest.raises(bluray.BlurayBlockedError):
                resolver.resolve("one", "2002")
        assert not resolver.cache and get.call_count == 3
        resolver.cache["cached\x002002"] = {
            "audio_formats": ["TrueHD"],
            "distributor": "Test",
            "url": "https://www.blu-ray.com/movies/Test-4K-Blu-ray/123/",
        }
        assert resolver.resolve("cached", "2002").url.endswith("/123/")
        assert get.call_count == 3


def test_incomplete_disc_responses(monkeypatch, tmp_path):
    monkeypatch.setenv("FEL_DISC_CACHE", str(tmp_path))
    get = Mock(side_effect=[("", ""), ValueError(), ("", "")])
    monkeypatch.setattr(bluray.Sources, "public_page", get)
    with bluray.BlurayResolver(cache_path=tmp_path / "file") as resolver:
        for _ in range(4):
            with pytest.raises(bluray.BlurayBlockedError):
                resolver.resolve("one", "2002")
        assert not resolver.cache and get.call_count == 3


def test_aliases(tmp_path):
    paths = [tmp_path / n for n in ("a", "b", "c", "d")]

    def movie(name, year, mid="", media="movie"):
        return dict(movie_title=name, release_date=year, tmdb_id=mid, media_type=media)

    paths[0].write_text(
        json.dumps(
            [
                movie("Apocalypse Now", "1979"),
                movie("Green Room", "2015"),
                movie("Other", "2015", "28", "tv"),
                movie("Else", "2015", "28"),
            ]
        )
    )
    for p in paths[1:3]:
        p.write_text(json.dumps([movie("Apocalypse Now (Redux Cut)", "1979", "28")]))
    assert [r["result"] for r in reddit_review.compare(*paths)] == [
        "ambiguous",
        "withheld",
        "ambiguous",
        "existing",
    ]


def test_full_queue(tmp_path, monkeypatch):
    leads, base, out, priority = [tmp_path / n for n in ("a", "b", "c", "d")]
    leads.write_text(
        json.dumps(
            [dict(movie_title=f"Test {n}", release_date="1998") for n in range(12)]
            + [dict(movie_title="Alt AKA Example!", release_date="1998")]
        )
    )
    base.write_text("[]")
    client = Mock()

    def page(body):
        return Mock(text=body, error=None)

    hit = page('<a href="https://hdencode.org/bd1998-uhd/">Disc</a>')
    client.fetch.side_effect = [page("empty")] * 13 + [hit, page(SOURCE)]
    monkeypatch.setattr(
        reddit_search,
        "Fetcher",
        lambda **kw: nullcontext(client),
    )
    reddit_search.prioritize(leads, base, out, priority, tmp_path)
    assert len([x for x in json.loads(out.read_text()) if "lookup" in x]) == 13
    assert "Example+1998" in client.fetch.call_args_list[-2].args[0]
    checks = []
    for body in ["invalid", SOURCE, SOURCE.replace("18,041", "1,111")]:
        client.fetch.side_effect = [hit, page(body)]
        reddit_search.lookup(
            client, "Other" if body == SOURCE else "Example", "1998", checks
        )
    assert [c["reason"] for c in checks] == [
        "incomplete or invalid main feature",
        "title/year mismatch",
        "below FEL threshold",
    ]


def test_known_disc(tmp_path, monkeypatch):
    import enrich

    path = tmp_path / "releases.json"
    path.write_text(
        json.dumps(
            [
                dict(
                    movie_title="One",
                    tmdb_id=mid,
                    release_date="2022",
                    bluray_url="url",
                    bluray_release_date="2023-01-01",
                )
                for mid in ("1", "")
            ]
        )
    )
    monkeypatch.setenv("FEL_DISC_CATALOG", str(path))
    assert enrich.catalog_discs() == {("movie/1", "one", "2022")}


def test_comment_is_separate():
    client = Mock()
    url = "https://hdencode.org/bd2008-uhd/"
    client.fetch.side_effect = [
        Mock(text=f'<a href="{url}">disc</a>', error=None),
        Mock(
            text='<div class="wc-comment-right" id="comment-270893">Playlist: 00800.MPLS</div>',
            error=None,
        ),
    ]
    checks = []
    assert reddit_search.lookup(client, "Repo! The Genetic Opera", "2008", checks) == (
        "unverified",
        [],
    )
    assert checks[0]["url"] == url + "#comment-270893"


@pytest.mark.parametrize("status", [200, 403])
def test_reject_external_or_failed_redirect(tmp_path, monkeypatch, status):
    monkeypatch.setenv("FEL_DISC_CACHE", str(tmp_path))
    monkeypatch.setenv("CRW_LOCAL", "1")
    sources = bluray.Sources(tmp_path)
    sources.crw = Mock()
    sources.crw.scrape.return_value = {
        "metadata": {"sourceURL": "https://other.example/", "statusCode": status},
        "rawHtml": "<html>Blu-ray.com</html>",
    }
    with pytest.raises(bluray.BlurayBlockedError):
        bluray.disc_get(Mock(_fel_sources=sources), "https://www.blu-ray.com/search/?x")


def test_verified_disc_is_bound_to_source_and_table(monkeypatch):
    import bdinfo

    url = "https://hdencode.org/bd1998-uhd/"
    text = SOURCE.replace("18,041", "630").replace(
        "Disc Title: Example", "Disc Title: Example Feature"
    )
    record = bdinfo.source_record(text)
    assert record and not compare._eligible_report(record)
    monkeypatch.setattr(
        bdinfo, "verified_reports", lambda: {bdinfo.report_digest(record): url}
    )
    assert compare._eligible_report(record).enhancement == 630
    for link, body, expected in (
        (url, text, True),
        (url.replace("uhd", "uhd-alt"), text, False),
        (url, text.replace("00002.MPLS", "00001.MPLS"), False),
        (url, text.replace("630 kbps", "64 kbps"), False),
        (url, text.replace("1080p", "720p"), False),
    ):
        client = Mock()
        client.fetch.side_effect = [
            Mock(text=f'<a href="{link}">Disc</a>', error=None),
            Mock(text=body, error=None),
        ]
        assert bool(reddit_search.lookup(client, "Example", "1998")[1]) is expected

    client = Mock()
    client.settings.anthropic = True
    assert compare.AIClient.extract_candidates(client, url + "bad", text) == []
    client.structured_response.return_value = '{"0":true}'
    rows = compare.AIClient.extract_candidates(client, url, text)
    assert compare.validate_ai_candidates(rows, text) == rows and rows
    assert "residuals enabled" in client.structured_response.call_args.args[0]
