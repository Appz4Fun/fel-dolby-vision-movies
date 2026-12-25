import json

import httpx
import pytest

import nzbhydra_downloader
from nzbhydra_downloader import (
    HydraSearchError,
    NzbHydra2Client,
    SearchResult,
)
from release_titles import AmbiguousTitle

_SEARCH_XML = """<?xml version="1.0"?>
<rss>
  <channel>
    <item>
      <title>Movie.One.2020.2160p.UHD.BluRay.REMUX</title>
      <link>http://hydra.example/dl/1</link>
      <guid>guid-1</guid>
    </item>
    <item>
      <title>Movie.One.2020.2160p.UHD.BluRay.REMUX</title>
      <link>http://hydra.example/dl/1</link>
      <guid>guid-1-dup</guid>
    </item>
    <item>
      <title>Movie.Two.2020.1080p.BluRay.REMUX</title>
      <link>http://hydra.example/dl/2</link>
      <guid>guid-2</guid>
    </item>
    <item>
      <title>Movie.Three.2020.2160p.UHD.BluRay.REMUX</title>
      <link></link>
      <guid>guid-3</guid>
    </item>
    <item>
      <link>http://hydra.example/dl/4</link>
      <guid>guid-4</guid>
    </item>
  </channel>
</rss>
"""


def _client_with_transport(handler) -> NzbHydra2Client:
    client = NzbHydra2Client(host="hydra.example", port=5076, api_key="key")
    client.session = httpx.Client(transport=httpx.MockTransport(handler))
    return client


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Movie.2020.1080p.BluRay.REMUX", None),
        ("Movie.2020.2160p.WEB-DL", None),
        ("Movie.2020.2160p.BluRay.ENCODE", None),
        ("Movie.2020.2160p.BluRay.WEBRip.REMUX", None),
        ("Movie.2020.2160p.WEB-DL.REMUX", None),
        ("Movie.2020.2160p.BluRay.REMUX", "2160p"),
        ("Movie.2020.UHD.BluRay.BDMV", "2160p"),
        # "web" is a substring of the title, not a release-tag token.
        ("Cobweb.2023.2160p.UHD.BluRay.REMUX", "2160p"),
    ],
)
def test_extract_resolution(title, expected):
    assert NzbHydra2Client._extract_resolution(title) == expected


def test_search_filters_dedups_and_skips_missing_links():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["apikey"] == "key"
        assert request.url.params["q"] == "Movie One"
        return httpx.Response(200, text=_SEARCH_XML)

    client = _client_with_transport(handler)

    results = client.search("Movie One")

    assert results == [
        SearchResult(
            title="Movie.One.2020.2160p.UHD.BluRay.REMUX",
            link="http://hydra.example/dl/1",
            guid="guid-1",
            resolution="2160p",
        )
    ]


def test_search_failure_is_not_an_empty_result_and_hides_the_api_key():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    client = _client_with_transport(handler)

    with pytest.raises(HydraSearchError) as error:
        client.search("Movie One")
    assert str(error.value) == "HTTP 500"


def test_search_reports_a_network_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(f"no answer from {request.url}")

    client = _client_with_transport(handler)

    with pytest.raises(HydraSearchError, match="^ConnectTimeout$"):
        client.search("Movie One")


def _run_main(monkeypatch, tmp_path, search, *argv, send=lambda _release: True):
    """Run the command over two titles; returns the checkpoint, or None."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NZBHYDRA_HOST", "hydra.example")
    monkeypatch.setenv("NZBHYDRA_API_KEY", "key")
    titles = tmp_path / "titles.txt"
    titles.write_text("Movie One 2020\nMovie Two 2021\n")
    monkeypatch.setattr(
        "sys.argv", ["nzbhydra_downloader", "--input", str(titles), *argv]
    )
    monkeypatch.setattr(NzbHydra2Client, "search", lambda _self, title: search(title))
    monkeypatch.setattr(
        NzbHydra2Client,
        "send_to_downloader",
        lambda _self, release, _downloader: send(release["title"]),
    )
    nzbhydra_downloader.main()
    checkpoint = tmp_path / nzbhydra_downloader.CHECKPOINT_FILE
    return json.loads(checkpoint.read_text()) if checkpoint.exists() else None


def _release(title: str) -> SearchResult:
    return SearchResult(title=title, link="l", guid="g", resolution="2160p")


_ONE_A = "Movie.One.2020.2160p.REMUX-A"
_ONE_B = "Movie.One.2020.2160p.REMUX-B"


def test_a_failed_search_is_left_for_resume(monkeypatch, tmp_path):
    def search(title):
        if title == "Movie Two 2021":
            raise HydraSearchError("HTTP 503")
        return [_release(_ONE_A)]

    checkpoint = _run_main(monkeypatch, tmp_path, search)

    assert checkpoint["searched"] == ["Movie One 2020"]
    assert checkpoint["not_found"] == []


def test_resume_does_not_queue_a_release_twice(monkeypatch, tmp_path):
    def search(title):
        return [_release(_ONE_A), _release(_ONE_B)] if "One" in title else []

    _run_main(monkeypatch, tmp_path, search, send=lambda name: name == _ONE_A)
    sent = []
    checkpoint = _run_main(
        monkeypatch,
        tmp_path,
        search,
        "--resume",
        send=lambda name: sent.append(name) or True,
    )

    assert sent == [_ONE_B]
    assert set(checkpoint["searched"]) == {"Movie One 2020", "Movie Two 2021"}


def test_a_dry_run_leaves_no_checkpoint(monkeypatch, tmp_path):
    def send(_name):
        raise AssertionError("a dry run must not queue anything")

    def search(_title):
        return [_release(_ONE_A)]

    assert _run_main(monkeypatch, tmp_path, search, "--dry-run", send=send) is None


def test_releases_of_keeps_only_this_movie():
    found = [_release(_ONE_A), _release("Another.Movie.One.2020.2160p.REMUX")]

    assert nzbhydra_downloader.releases_of("Movie One", found) == found[:1]
    with pytest.raises(AmbiguousTitle, match="add a year, one of 1990, 2020"):
        nzbhydra_downloader.releases_of(
            "Movie One", [*found, _release("Movie.One.1990.2160p.REMUX")]
        )


def test_search_reports_malformed_xml():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>not the expected feed</html><broken")

    client = _client_with_transport(handler)

    with pytest.raises(HydraSearchError, match="malformed response"):
        client.search("Movie One")


def test_send_to_downloader_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PUT"
        payload = json.loads(request.content)
        assert payload["searchResults"][0]["searchResultId"] == "guid-1"
        return httpx.Response(200, json={"successful": True})

    client = _client_with_transport(handler)
    client.submission_delay = 0

    result: SearchResult = {
        "title": "Movie.One.2020.2160p.UHD.BluRay.REMUX",
        "link": "http://hydra.example/dl/1",
        "guid": "guid-1",
        "resolution": "2160p",
    }

    assert client.send_to_downloader(result) is True


def test_search_reports_an_error_hydra_sends_with_http_200():
    client = _client_with_transport(
        lambda _request: httpx.Response(
            200, text='<error code="100" description="Wrong api key"/>'
        )
    )

    with pytest.raises(HydraSearchError, match="^error 100: Wrong api key$"):
        client.search("Movie One")


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(500, text="boom"),
        httpx.Response(200, json={"successful": False, "message": "no downloader"}),
        httpx.Response(200, json=["unexpected"]),
        httpx.Response(200, text="not json"),
    ],
)
def test_send_to_downloader_reports_failure(answer):
    client = _client_with_transport(lambda _request: answer)

    result: SearchResult = {
        "title": "Movie.One.2020.2160p.UHD.BluRay.REMUX",
        "link": "http://hydra.example/dl/1",
        "guid": "guid-1",
        "resolution": "2160p",
    }

    assert client.send_to_downloader(result) is False


def test_close_closes_underlying_session():
    client = _client_with_transport(lambda request: httpx.Response(200))

    client.close()

    assert client.session.is_closed


def test_load_movie_titles_reads_text_and_csv_files(tmp_path):
    text = tmp_path / "titles.txt"
    text.write_text("Movie One\n\nMovie Two\n")
    table = tmp_path / "titles.csv"
    table.write_text("title\nMovie Three\n")
    other_table = tmp_path / "other.csv"
    other_table.write_text("Title\nMovie Four\n")

    titles = nzbhydra_downloader.load_movie_titles([text, table, other_table])

    assert titles == {"Movie One", "Movie Two", "Movie Three", "Movie Four"}


def test_save_and_load_checkpoint_round_trips(tmp_path, monkeypatch):
    checkpoint_path = tmp_path / "checkpoint.json"
    monkeypatch.setattr(nzbhydra_downloader, "CHECKPOINT_FILE", checkpoint_path)

    nzbhydra_downloader.save_checkpoint(
        {"Movie One"}, [("Movie One", "Movie.One.2020.2160p.REMUX")], ["Movie Two"]
    )

    loaded = nzbhydra_downloader.load_checkpoint()

    assert loaded == (
        {"Movie One"},
        [["Movie One", "Movie.One.2020.2160p.REMUX"]],
        ["Movie Two"],
    )


def test_load_checkpoint_returns_none_when_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(
        nzbhydra_downloader, "CHECKPOINT_FILE", tmp_path / "missing.json"
    )

    assert nzbhydra_downloader.load_checkpoint() is None


def test_load_checkpoint_returns_none_on_corrupt_json(tmp_path, monkeypatch):
    checkpoint_path = tmp_path / "checkpoint.json"
    checkpoint_path.write_text("not json")
    monkeypatch.setattr(nzbhydra_downloader, "CHECKPOINT_FILE", checkpoint_path)

    assert nzbhydra_downloader.load_checkpoint() is None


def test_load_checkpoint_returns_none_on_missing_keys(tmp_path, monkeypatch):
    checkpoint_path = tmp_path / "checkpoint.json"
    checkpoint_path.write_text(json.dumps({"searched": ["Movie One"]}))
    monkeypatch.setattr(nzbhydra_downloader, "CHECKPOINT_FILE", checkpoint_path)

    assert nzbhydra_downloader.load_checkpoint() is None
