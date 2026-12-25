from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

import bdmv_probe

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
    result = bdmv_probe.probe_bdmv(
        "http://dav.example/content",
        client=_hydra(lambda _request: httpx.Response(207, text=listing)),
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
