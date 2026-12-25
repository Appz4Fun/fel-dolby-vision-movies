import json
import subprocess

import httpx
import pytest

import bdmv_playlist
import bdmv_probe
from test_sparse_udf import make_playlist

_PROPFIND_XML = """<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:">
  <d:response>
    <d:href>/content/Movie/BDMV/STREAM/00001.m2ts</d:href>
    <d:propstat><d:prop><d:getcontentlength>1200</d:getcontentlength></d:prop></d:propstat>
  </d:response>
  <d:response>
    <d:href>/content/Movie/BDMV/STREAM/00002.m2ts</d:href>
    <d:propstat><d:prop><d:getcontentlength>98000000000</d:getcontentlength></d:prop></d:propstat>
  </d:response>
  <d:response>
    <d:href>/content/Movie/CERTIFICATE/id.bdmv</d:href>
    <d:propstat><d:prop><d:getcontentlength>42</d:getcontentlength></d:prop></d:propstat>
  </d:response>
</d:multistatus>
"""


_PLAYLIST_XML = """<d:multistatus xmlns:d="DAV:"><d:response>
  <d:href>/content/Movie/BDMV/PLAYLIST/00800.mpls</d:href>
</d:response></d:multistatus>"""


def _disc(request: httpx.Request, clip: str = "00002") -> httpx.Response:
    """Serve a disc whose longest playlist plays `clip`."""
    if request.method == "GET":
        assert request.url.path == "/content/Movie/BDMV/PLAYLIST/00800.mpls"
        return httpx.Response(200, content=make_playlist((clip, 0, 45_000)))
    if request.url.path.endswith("/PLAYLIST"):
        return httpx.Response(207, text=_PLAYLIST_XML)
    return httpx.Response(207, text=_PROPFIND_XML)


def _finds_fel(command, **_kwargs):
    side_data = [{"dv_profile": 7, "el_type": "FEL"}]
    output = json.dumps({"streams": [{"side_data_list": side_data}]})
    return subprocess.CompletedProcess(command, 0, stdout=output, stderr="")


def test_probe_bdmv_reads_the_main_feature_and_not_the_largest_stream():
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: _disc(request, "00001"))
    )

    result = bdmv_probe.probe_bdmv(
        "http://nzbdav.example/content", client=client, runner=_finds_fel
    )

    assert result.verdict == "fel"
    assert result.m2ts_path == "/content/Movie/BDMV/STREAM/00001.m2ts"
    assert result.m2ts_size_bytes == 1200


def test_probe_bdmv_gives_no_answer_without_a_playlist():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/PLAYLIST"):
            return httpx.Response(404)
        return _disc(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))

    result = bdmv_probe.probe_bdmv(
        "http://nzbdav.example/content", client=client, runner=_finds_fel
    )

    assert (result.verdict, result.reason) == ("unknown", "main_feature_unknown")


def test_parse_propfind_files_picks_largest_m2ts():
    files = bdmv_probe.parse_propfind_files(_PROPFIND_XML)

    largest = bdmv_probe.select_largest_m2ts(files)

    assert largest == bdmv_probe.WebDavFile(
        path="/content/Movie/BDMV/STREAM/00002.m2ts",
        name="00002.m2ts",
        size_bytes=98000000000,
    )


def test_join_webdav_url_preserves_content_root():
    url = bdmv_probe.join_webdav_url(
        "http://nzbdav.example/content",
        "/content/Movie/BDMV/STREAM/00002.m2ts",
    )

    assert url == "http://nzbdav.example/content/Movie/BDMV/STREAM/00002.m2ts"


def test_join_webdav_url_handles_other_shapes():
    assert (
        bdmv_probe.join_webdav_url("http://webdav/content", "/content")
        == "http://webdav/content/"
    )
    assert (
        bdmv_probe.join_webdav_url("http://webdav/content", "")
        == "http://webdav/content/"
    )
    assert (
        bdmv_probe.join_webdav_url(
            "http://webdav/content", "Movie/BDMV/STREAM/00001.m2ts"
        )
        == "http://webdav/content/Movie/BDMV/STREAM/00001.m2ts"
    )
    assert (
        bdmv_probe.join_webdav_url(
            "http://webdav/content",
            "http://webdav/content/Movie/BDMV/STREAM/00001.m2ts",
        )
        == "http://webdav/content/Movie/BDMV/STREAM/00001.m2ts"
    )


def test_parse_propfind_files_rejects_doctype_and_skips_missing_href():
    with pytest.raises(ValueError):
        bdmv_probe.parse_propfind_files("<!DOCTYPE foo><multistatus />")

    files = bdmv_probe.parse_propfind_files(
        """<d:multistatus xmlns:d="DAV:">
        <d:response><d:propstat><d:prop><d:getcontentlength>bad</d:getcontentlength></d:prop></d:propstat></d:response>
        <d:response><d:href>/content/movie/00001.m2ts</d:href><d:propstat><d:prop><d:getcontentlength>bad</d:getcontentlength></d:prop></d:propstat></d:response>
        </d:multistatus>"""
    )

    assert files == [
        bdmv_probe.WebDavFile(
            path="/content/movie/00001.m2ts",
            name="00001.m2ts",
            size_bytes=0,
        )
    ]


def test_select_largest_m2ts_returns_none_when_absent():
    assert (
        bdmv_probe.select_largest_m2ts(
            [bdmv_probe.WebDavFile("/x/movie.mkv", "movie.mkv", 1)]
        )
        is None
    )


def test_classify_ffprobe_json_fel_from_explicit_el_type():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "side_data_list": [
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": 7,
                            "el_type": "FEL",
                        }
                    ],
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "fel"
    assert result.reason == "profile_7_fel"


def test_classify_ffprobe_json_mel_from_zero_el_flag():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "side_data_list": [
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": 7,
                            "dv_el_present_flag": 0,
                        }
                    ],
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    # A stripped layer says nothing about which kind the disc had.
    assert result.verdict == "unknown"
    assert result.reason == "profile_7_without_el"


def test_classify_ffprobe_json_handles_unknown_profile_7_side_data():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "side_data_list": [
                        "not-a-dict",
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": "7",
                            "dv_el_present_flag": 1,
                        },
                    ],
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "unknown"
    assert result.reason == "profile_7_el_type_unknown"


def test_classify_ffprobe_json_handles_profile_7_without_el_flag():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "side_data_list": [
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": 7,
                        }
                    ],
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "unknown"
    assert result.reason == "profile_7_el_type_unknown"


def test_classify_ffprobe_json_handles_non_profile_7_and_bad_profile_values():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "side_data_list": [
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": "bad",
                        },
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": 8,
                        },
                    ],
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "not_fel"
    assert result.reason == "not_profile_7"


def test_classify_ffprobe_json_handles_side_data_without_profile_keys():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "side_data_list": [
                        {"side_data_type": "DOVI configuration record"},
                    ],
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "unknown"
    assert result.reason == "dolby_vision_profile_unknown"


@pytest.mark.parametrize("text", ["Profile 7 FEL", '{"streams": [', "[]"])
def test_classify_ffprobe_output_that_is_not_json_is_unknown(text):
    result = bdmv_probe.classify_ffprobe_output(text)

    assert (result.verdict, result.reason) == ("unknown", "ffprobe_output_unreadable")


def test_a_track_title_never_decides():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "tags": {"title": 'Dolby Vision Profile 7 FEL, "profile": 8'},
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert (result.verdict, result.reason) == (
        "unknown",
        "dolby_vision_profile_unknown",
    )


def test_classify_ffprobe_json_unknown_from_bdmv_dual_hevc_topology_alone():
    # A base 2160p + ~1080p HEVC stream pair is the Profile 7 BDMV shape for
    # BOTH FEL and MEL discs (MEL still carries a near-empty EL stream), so
    # without explicit el_type/el_present side data this must stay unknown
    # rather than assume FEL.
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "width": 3840,
                    "height": 2160,
                    "codec_tag_string": "HDMV",
                },
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "width": 1920,
                    "height": 1080,
                    "codec_tag_string": "HDMV",
                },
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "unknown"
    assert result.reason == "bdmv_dual_hevc_2160p_base_1080p_el"


def test_classify_ffprobe_json_explicit_mel_side_data_beats_dual_stream_topology():
    # Regression test: a disc with the dual-HEVC BDMV topology AND explicit
    # side data saying MEL must return MEL, not FEL. Previously the topology
    # check ran first and short-circuited to FEL before side data was ever
    # inspected.
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "height": 2160,
                    "codec_tag_string": "HDMV",
                },
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "height": 1080,
                    "codec_tag_string": "HDMV",
                    "side_data_list": [
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": 7,
                            "el_type": "MEL",
                        }
                    ],
                },
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "not_fel"
    assert result.reason == "profile_7_mel"


def test_bdmv_dual_stream_rule_ignores_invalid_height_and_missing_el():
    output = json.dumps(
        {
            "streams": [
                {"codec_type": "video", "codec_name": "hevc", "height": "bad"},
                {"codec_type": "video", "codec_name": "h264", "height": 1080},
                {"codec_type": "video", "codec_name": "hevc", "height": 2160},
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "unknown"
    assert result.reason == "dolby_vision_profile_unknown"


def test_probe_bdmv_uses_propfind_and_ffprobe_with_auth_header():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["authorization"].startswith("Basic ")
        return _disc(request)

    commands: list[list[str]] = []

    def runner(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=json.dumps(
                {
                    "streams": [
                        {
                            "codec_type": "video",
                            "side_data_list": [
                                {
                                    "side_data_type": "DOVI configuration record",
                                    "dv_profile": 7,
                                    "el_type": "FEL",
                                }
                            ],
                        }
                    ]
                }
            ),
            stderr="",
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))

    result = bdmv_probe.probe_bdmv(
        "http://nzbdav.example/content",
        "/content/Movie",
        username="user",
        password="pass",
        client=client,
        runner=runner,
    )

    assert result.verdict == "fel"
    assert result.m2ts_path == "/content/Movie/BDMV/STREAM/00002.m2ts"
    assert (
        commands[0][-1] == "http://nzbdav.example/content/Movie/BDMV/STREAM/00002.m2ts"
    )
    assert "-headers" in commands[0]


def test_probe_bdmv_uses_api_key_header_without_basic_auth():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "server-key"
        assert "authorization" not in request.headers
        return _disc(request)

    def runner(command, **kwargs):
        header_arg = command[command.index("-headers") + 1]
        assert "X-API-Key: server-key\r\n" == header_arg
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=json.dumps(
                {
                    "streams": [
                        {
                            "codec_type": "video",
                            "side_data_list": [
                                {
                                    "side_data_type": "DOVI configuration record",
                                    "dv_profile": 7,
                                    "el_type": "MEL",
                                }
                            ],
                        }
                    ]
                }
            ),
            stderr="",
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))

    result = bdmv_probe.probe_bdmv(
        "http://nzbdav.example/content",
        "/content/Movie",
        api_key="server-key",
        client=client,
        runner=runner,
    )

    assert result.verdict == "not_fel"
    assert result.reason == "profile_7_mel"


def test_probe_bdmv_raises_when_propfind_has_no_m2ts():
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(207, text="<multistatus />")
        )
    )

    with pytest.raises(RuntimeError, match="No .m2ts"):
        bdmv_probe.probe_bdmv("http://nzbdav.example/content", client=client)


def test_probe_bdmv_reports_ffprobe_failure():
    client = httpx.Client(transport=httpx.MockTransport(_disc))

    def runner(command, **kwargs):
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="bad stream")

    result = bdmv_probe.probe_bdmv(
        "http://nzbdav.example/content", client=client, runner=runner
    )

    assert result.verdict == "unknown"
    assert result.reason == "ffprobe_failed"
    assert result.summary == "bad stream"


def test_probe_bdmv_reports_ffprobe_failure_without_output():
    client = httpx.Client(transport=httpx.MockTransport(_disc))

    def runner(command, **kwargs):
        return subprocess.CompletedProcess(command, 2, stdout="", stderr="")

    result = bdmv_probe.probe_bdmv(
        "http://nzbdav.example/content", client=client, runner=runner
    )

    assert result.summary == "ffprobe exited 2"


def test_probe_bdmv_closes_auto_created_client(monkeypatch):
    closed = False

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, url, headers):
            request = httpx.Request(method, url)
            response = _disc(request)
            response.request = request
            return response

        def close(self):
            nonlocal closed
            closed = True

    monkeypatch.setattr(bdmv_probe.httpx, "Client", FakeClient)

    result = bdmv_probe.probe_bdmv("http://nzbdav.example/content", runner=_finds_fel)

    assert result.verdict == "fel"
    assert closed is True


def test_main_prints_json_and_returns_unknown_exit(monkeypatch, capsys):
    result = bdmv_probe.BdmvProbeResult(
        verdict="unknown",
        reason="dolby_vision_profile_unknown",
        webdav_url="http://webdav/content",
        m2ts_path="/content/movie/00001.m2ts",
        m2ts_size_bytes=1,
        stream_url="http://webdav/content/movie/00001.m2ts",
        summary="",
    )
    monkeypatch.setattr(bdmv_probe, "probe_bdmv", lambda *args, **kwargs: result)

    exit_code = bdmv_probe.main(["--webdav-url", "http://webdav/content", "--json"])

    assert exit_code == 1
    assert json.loads(capsys.readouterr().out)["reason"] == (
        "dolby_vision_profile_unknown"
    )


def test_main_prints_text_and_returns_success(monkeypatch, capsys):
    result = bdmv_probe.BdmvProbeResult(
        verdict="fel",
        reason="profile_7_fel",
        webdav_url="http://webdav/content",
        m2ts_path="/content/movie/00001.m2ts",
        m2ts_size_bytes=1,
        stream_url="http://webdav/content/movie/00001.m2ts",
        summary="",
    )
    monkeypatch.setattr(bdmv_probe, "probe_bdmv", lambda *args, **kwargs: result)

    exit_code = bdmv_probe.main(
        [
            "--webdav-url",
            "http://webdav/content",
            "--path",
            "/content/movie",
            "--api-key",
            "key",
            "--timeout",
            "1",
        ]
    )

    assert exit_code == 0
    output = capsys.readouterr().out
    assert "fel: profile_7_fel" in output
    assert "m2ts: /content/movie/00001.m2ts (1 bytes)" in output


def test_a_video_outside_a_disc_is_its_own_main_feature():
    feature = bdmv_playlist.resolve_main_feature(
        "/content/Movie/movie.m2ts", 5, list_files=list, read_file=bytes
    )

    assert feature == ("/content/Movie/movie.m2ts", 5)
