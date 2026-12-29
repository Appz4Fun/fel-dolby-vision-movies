from datetime import date
import json
from pathlib import Path

import httpx
import pytest

import ratings
from models import release_from_dict


def row(number=1, kind="movie"):
    return release_from_dict(
        {"movie_title": "A", "media_type": kind, "imdb_id": f"tt{number:07}"}
    )


def response(number=1, **extra):
    return {
        "Response": "True",
        "Type": "movie",
        "imdbID": f"tt{number:07}",
        "imdbRating": "8.2",
        "Metascore": "100",
        "Ratings": [{"Source": "Rotten Tomatoes", "Value": "0%"}],
        **extra,
    }


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(ratings.time, "sleep", lambda seconds: None)


def test_parse_and_join_numeric_scores():
    assert ratings.parse_scores(response(), row()) == {
        "imdb": 8.2,
        "tomatoes": 0,
        "metacritic": 100,
    }
    tv = row(kind="tv")
    data = response(
        Type="series",
        imdbRating="N/A",
        Metascore="N/A",
        Ratings=[
            {"Source": "Internet Movie Database", "Value": "10/10"},
            {"Source": "Rotten Tomatoes", "Value": "101%"},
            {"Source": "Metacritic", "Value": "72/100"},
            None,
        ],
    )
    assert ratings.parse_scores(data, tv) == {"imdb": 10, "metacritic": 72}
    with pytest.raises(ratings.RatingsError, match="Invalid OMDb ratings"):
        ratings.parse_scores(response(Ratings=3), row())
    for wrong in [response(2), data]:
        with pytest.raises(ratings.RatingsError, match="identity"):
            ratings.parse_scores(wrong, row())
    assert (
        ratings.parse_scores(
            response(imdbRating="11", Metascore="7/10", Ratings=None), row()
        )
        == {}
    )
    cache = {
        tv.imdb_id: {
            "media_type": "tv",
            "imdb": 8,
            "tomatoes": False,
            "metacritic": 130,
            "extra": "<script>",
        }
    }
    assert ratings.scores(tv, cache) == {"imdb": 8}
    assert ratings.scores(row(), cache) == {}


def test_quota_and_resumption_by_id(tmp_path, capsys):
    path = tmp_path / "ratings.json"
    titles = [row(), row(), row(2), row(3), row(4, "tv"), row(5, "other")]
    today = date(2026, 1, 31)
    path.write_text(
        json.dumps(
            {"tt0000001": {"media_type": "movie", "checked": "2026-01-01", "imdb": 7}}
        )
    )
    calls = []

    def handle(request):
        key = request.url.params["i"]
        calls.append(key)
        if len(calls) == 2:
            return httpx.Response(401, json={"Error": "Request limit reached!"})
        if key == "tt0000003":
            return httpx.Response(200, json={"Error": "Movie not found!"})
        return httpx.Response(
            200,
            json=response(
                int(key[2:]), Type="series" if key.endswith("4") else "movie"
            ),
        )

    with httpx.Client(
        base_url="https://www.omdbapi.com", transport=httpx.MockTransport(handle)
    ) as client:
        ratings.refresh(client, titles, path, today)
        assert "pending 3" in capsys.readouterr().out
        assert ratings.read_cache(path)["tt0000001"]["imdb"] == 7
        ratings.refresh(client, titles, path, today)
        ratings.refresh(client, titles, path, today)
    assert calls == [row(i).imdb_id for i in (2, 3, 3, 4, 1)]
    cache = ratings.read_cache(path)
    assert len(cache) == 4
    assert "imdb" not in cache["tt0000003"]
    assert ratings.scores(titles[4], cache)["tomatoes"] == 0


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (429, b"", "quota exhausted"),
        (401, b'{"Error":"secret"}', "rejected request"),
        (500, b"secret", "unavailable"),
        (200, b"secret", "invalid JSON"),
        (200, b"[]", "Invalid OMDb response"),
        (200, b"x" * 262145, "Oversized"),
    ],
)
def test_cli_sanitizes_errors(
    status, body, message, tmp_path, monkeypatch, capsys, respx_mock
):
    monkeypatch.setenv("OMDB_API_KEY", "secret")
    (tmp_path / "releases.json").write_text(json.dumps([row().to_dict()]))
    route = respx_mock.get(
        "https://www.omdbapi.com/", params={"apikey": "secret", "i": "tt0000001"}
    ).respond(status, content=body)
    assert ratings.main(tmp_path) == 1
    log = capsys.readouterr()
    assert route.called and message in log.out
    assert "secret" not in log.out + log.err


def test_cli_key_and_success(tmp_path, monkeypatch, respx_mock):
    monkeypatch.delenv("OMDB_API_KEY", raising=False)
    assert ratings.main(tmp_path) == 1
    monkeypatch.setenv("OMDB_API_KEY", "secret")
    (tmp_path / "releases.json").write_text(json.dumps([row().to_dict()]))
    respx_mock.get("https://www.omdbapi.com/").respond(json=response())
    assert ratings.main(tmp_path) == 0
    assert ratings.read_cache(tmp_path / "ratings.json")[row().imdb_id]["imdb"] == 8.2


def test_ratings_only_dispatch_is_separate_from_scrape_and_deployment():
    workflow = Path(".github/workflows/pages.yml").read_text()
    job, scrape = workflow.split("  scrape:\n")
    assert "if: inputs.ratings_only" in job
    assert "contents: read" in job and "path: data/ratings.json" in job
    for other in ("scrape", "verify-credits", "verify-reddit"):
        condition = workflow.split(f"  {other}:\n")[1].splitlines()[0]
        assert "!inputs.ratings_only" in condition
    assert "git add data/ratings.json" in scrape
    assert "OMDB_API_KEY" not in Path(".github/workflows/deploy-pages.yml").read_text()
