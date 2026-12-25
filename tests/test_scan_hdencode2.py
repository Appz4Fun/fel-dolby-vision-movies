from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

import bdmv_probe
from test_sparse_udf import make_playlist

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import scan_hdencode2_bdmv_ffprobe as bdmv_scan
import scan_hdencode2_bdmv_remux_ffprobe as remux_scan

ENV = {
    "HYDRA_URL": "http://hydra.example",
    "HYDRA_API_KEY": "sekret",
    "NZBDAV_URL": "http://dav.example",
    "WEBDAV_USERNAME": "user",
    "WEBDAV_PASSWORD": "pass",
}


@pytest.mark.parametrize(
    ("csv_title", "candidate", "same"),
    [
        ("Home 2015", "Home.2015.2160p.BluRay", True),
        ("Home 2015", "Daddys.Home.2015.2160p.BluRay", False),
        ("Home 2015", "Home.2009.2160p.BluRay", False),
        ("It", "It.Follows.2014.2160p.BluRay", False),
        ("It", "It.2017.2160p.BluRay", True),
        ("1917", "1917.2019.2160p.BluRay", True),
        ("Blade Runner 2049", "Blade.Runner.2049.2017.2160p.BluRay", True),
        ("Blade Runner 2049 2017", "Blade.Runner.2049.2017.2160p.BluRay", True),
        ("Home.2015.2160p.UHD.BluRay-GRP", "Home.2015.REPACK.2160p.BluRay", True),
        ("Home", "Home.2160p.BluRay", False),
    ],
)
def test_same_movie_compares_the_whole_title(csv_title, candidate, same):
    assert bdmv_scan.same_movie(csv_title, candidate) is same


def _hydra(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _searches(client):
    return [
        lambda: bdmv_scan.hydra_bdmv_candidates(client, ENV, "Home 2015"),
        lambda: remux_scan.hydra_candidates(client, ENV, "Home 2015", "bdmv"),
    ]


def test_candidates_without_a_link_are_skipped():
    feed = """<rss><channel>
      <item><title>Home.2015.2160p.BluRay-A</title><link></link></item>
      <item><title>Home.2015.2160p.BluRay-B</title><link>http://x/b</link></item>
    </channel></rss>"""
    client = _hydra(lambda _request: httpx.Response(200, text=feed))

    for search in _searches(client):
        assert [c["title"] for c in search()] == ["Home.2015.2160p.BluRay-B"]


def test_a_failed_search_does_not_reveal_the_api_key():
    client = _hydra(lambda _request: httpx.Response(429))

    for search in _searches(client):
        with pytest.raises(RuntimeError, match="^Hydra search failed: HTTP 429$"):
            search()


def test_a_probe_timeout_leaves_the_row_pending(monkeypatch):
    def slow(command, **_kwargs):
        raise subprocess.TimeoutExpired(command, 5)

    listing = """<d:multistatus xmlns:d="DAV:"><d:response>
      <d:href>/content/x/BDMV/STREAM/00001.m2ts</d:href>
      <d:getcontentlength>9</d:getcontentlength></d:response></d:multistatus>"""

    def serve(request):
        if request.method == "GET":
            return httpx.Response(200, content=make_playlist(("00001", 0, 9)))
        if request.url.path.endswith("/PLAYLIST"):
            playlist = listing.replace("STREAM/00001.m2ts", "PLAYLIST/00001.mpls")
            return httpx.Response(207, text=playlist)
        return httpx.Response(207, text=listing)

    result = bdmv_probe.probe_bdmv(
        "http://dav.example/content",
        client=_hydra(serve),
        runner=slow,
        timeout=5,
    )
    assert (result.verdict, result.reason) == ("unknown", "ffprobe_timeout")

    monkeypatch.setattr(
        bdmv_scan, "hydra_bdmv_candidates", lambda *_a: [{"title": "a", "link": "l"}]
    )
    monkeypatch.setattr(
        bdmv_scan, "ensure_candidate_in_nzbdav", lambda *_a: {"status": "Completed"}
    )
    monkeypatch.setattr(bdmv_scan, "probe_storage", lambda *_a: (result, "/x"))
    row = bdmv_scan.process_row(
        1, "Home 2015", ENV, {}, None, argparse.Namespace(probe_timeout=5)
    )
    assert (row["status"], row["reason"]) == ("pending", "ffprobe_timeout")


@pytest.mark.parametrize(
    ("has_tool", "rpu_verdict", "expected"),
    [
        (True, "fel", ("fel", "rpu")),
        (True, "unknown", (None, "rpu")),
        (False, "fel", (None, "profile_7_el_type_unknown")),
    ],
)
def test_the_rpu_settles_a_profile_7_remux(
    monkeypatch, has_tool, rpu_verdict, expected
):
    output = (
        '{"streams": [{"side_data_list": '
        '[{"dv_profile": 7, "dv_el_present_flag": 1}]}]}'
    )
    monkeypatch.setattr(
        remux_scan.subprocess,
        "run",
        lambda command, **_k: subprocess.CompletedProcess(command, 0, output, ""),
    )
    monkeypatch.setattr(
        remux_scan.shutil, "which", lambda _name: "/bin/tool" if has_tool else None
    )
    monkeypatch.setattr(
        remux_scan,
        "classify_rpu",
        lambda *_a, **_k: {"verdict": rpu_verdict, "reason": "rpu"},
    )

    assert remux_scan.ffprobe_path("/content/a.mkv", ENV) == expected


def test_a_slow_remux_probe_is_a_timeout(monkeypatch):
    def slow(command, **_kwargs):
        raise subprocess.TimeoutExpired(command, 160)

    monkeypatch.setattr(remux_scan.subprocess, "run", slow)

    assert remux_scan.ffprobe_path("/content/a.mkv", ENV) == (None, "ffprobe_timeout")


def test_an_error_hydra_sends_with_http_200_is_a_failed_search():
    client = _hydra(
        lambda _request: httpx.Response(
            200, text='<error code="100" description="Wrong api key"/>'
        )
    )

    for search in _searches(client):
        with pytest.raises(RuntimeError, match="error 100: Wrong api key"):
            search()


def test_a_title_without_a_year_that_matches_remakes_gets_no_candidates():
    feed = """<rss><channel>
      <item><title>Home.2015.2160p.BluRay-A</title><link>http://x/a</link></item>
      <item><title>Home.2009.1080p.WEB-B</title><link>http://x/b</link></item>
    </channel></rss>"""
    client = _hydra(lambda _request: httpx.Response(200, text=feed))

    assert bdmv_scan.hydra_bdmv_candidates(client, ENV, "Home") == []
    assert remux_scan.hydra_candidates(client, ENV, "Home", "bdmv") == []
    assert len(bdmv_scan.hydra_bdmv_candidates(client, ENV, "Home 2015")) == 1


def _listing(*files) -> str:
    responses = "".join(
        f"<d:response><d:href>{path}</d:href>"
        f"<d:getcontentlength>{size}</d:getcontentlength></d:response>"
        for path, size in files
    )
    return f'<d:multistatus xmlns:d="DAV:">{responses}</d:multistatus>'


def test_propfind_quotes_the_path(monkeypatch):
    asked = []

    def serve(request):
        asked.append(str(request.url))
        return httpx.Response(207, text=_listing())

    client = httpx.Client
    monkeypatch.setattr(
        bdmv_scan.httpx,
        "Client",
        lambda **_k: client(transport=httpx.MockTransport(serve)),
    )

    bdmv_scan.propfind("/content/#Alive 100%", {}, base_url="http://dav.example")

    assert asked == ["http://dav.example/content/%23Alive%20100%25/"]


def test_the_remux_scan_takes_the_main_feature_of_a_disc(monkeypatch):
    disc = "/content/%23Alive/BDMV"
    listings = {
        "/content/#Alive": [(f"{disc}/", 0)],
        "/content/#Alive/BDMV/": [(f"{disc}/STREAM/", 0), (f"{disc}/PLAYLIST/", 0)],
        "/content/#Alive/BDMV/STREAM/": [
            (f"{disc}/STREAM/00001.m2ts", 5),
            (f"{disc}/STREAM/00009.m2ts", 9),
        ],
        "/content/#Alive/BDMV/PLAYLIST/": [(f"{disc}/PLAYLIST/00800.mpls", 1)],
    }
    monkeypatch.setattr(
        remux_scan,
        "propfind",
        lambda path, _auth, base_url: bdmv_probe.parse_propfind_files(
            _listing(*listings[path])
        ),
    )

    def get(url, **_kwargs):
        assert url == "http://dav.example/content/%23Alive/BDMV/PLAYLIST/00800.mpls"
        return httpx.Response(200, content=make_playlist(("00001", 0, 9)))

    monkeypatch.setattr(remux_scan.httpx, "get", get)

    video = remux_scan.largest_video("/content/#Alive", {}, env=ENV)

    assert (video.path, video.size_bytes) == (f"{disc}/STREAM/00001.m2ts", 5)

    listings["/content/#Alive/BDMV/PLAYLIST/"] = []
    assert remux_scan.largest_video("/content/#Alive", {}, env=ENV) is None


def test_the_rpu_of_a_disc_comes_from_its_enhancement_layer(monkeypatch):
    output = """{"streams": [
      {"codec_type": "video", "codec_name": "hevc", "height": 2160},
      {"codec_type": "video", "codec_name": "hevc", "height": 1080}]}"""
    asked = []
    monkeypatch.setattr(
        remux_scan.subprocess,
        "run",
        lambda command, **_k: subprocess.CompletedProcess(command, 0, output, ""),
    )
    monkeypatch.setattr(remux_scan.shutil, "which", lambda _name: "/bin/tool")
    monkeypatch.setattr(
        remux_scan,
        "classify_rpu",
        lambda *_a, video_ordinal, **_k: (
            asked.append(video_ordinal) or {"verdict": "mel", "reason": "rpu"}
        ),
    )

    assert remux_scan.ffprobe_path("/content/a.m2ts", ENV) == ("mel", "rpu")
    assert asked == [1]


@pytest.mark.parametrize(
    ("storage", "reason", "status"),
    [
        ("", None, "no_storage"),
        ("/", None, "no_storage"),
        ("/content/a", "ffprobe_timeout", "timeout"),
        ("/content/a", "rpu_extract_failed", "timeout"),
        ("/content/a", "not_profile_7", "unprobeable"),
    ],
)
def test_the_remux_scan_records_what_to_try_again(
    monkeypatch, tmp_path, storage, reason, status
):
    env = tmp_path / ".env"
    env.write_text("\n".join(f"{key}={value}" for key, value in ENV.items()))
    rows = tmp_path / "rows.csv"
    rows.write_text("title\nHome 2015\n")
    found = tmp_path / "candidates.csv"
    candidate = {"title": "Home.2015", "link": "l", "kind": "remux"}
    monkeypatch.setattr(
        remux_scan,
        "hydra_candidates",
        lambda _c, _e, _t, kind: [candidate] if kind == "remux" else [],
    )
    slot = {"name": "Home.2015", "status": "Completed", "storage": storage}
    monkeypatch.setattr(remux_scan, "nzbdav_slots", lambda *_a: ([], [slot]))

    def probe(path):
        assert reason, "nothing to probe without a folder"
        return path

    monkeypatch.setattr(
        remux_scan, "probe_storage", lambda _e, _a, path, _t: (None, probe(path))
    )
    monkeypatch.setattr(
        remux_scan,
        "largest_video",
        lambda path, _a, env: bdmv_probe.WebDavFile(probe(path), "a", 1),
    )
    monkeypatch.setattr(remux_scan, "ffprobe_path", lambda *_a: (None, reason))
    monkeypatch.setattr(
        sys,
        "argv",
        ["scan", "--input", str(rows), "--output", str(tmp_path / "out.csv")]
        + ["--candidate-output", str(found), "--env", str(env)],
    )

    assert remux_scan.main() == 0

    [saved] = remux_scan.load_candidate_results(found).values()
    assert saved["candidate_status"] == status
