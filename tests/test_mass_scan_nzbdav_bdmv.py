from __future__ import annotations

import importlib.util
import io
import json
import subprocess
from pathlib import Path

import pytest

from sparse_udf import (
    SparseRangeError,
    SparseUdfParseError,
    SparseUdfUnavailable,
    UdfProbeResult,
)
from test_sparse_udf import make_playlist

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "mass_scan_nzbdav.py"
SPEC = importlib.util.spec_from_file_location("mass_scan_nzbdav", SCRIPT_PATH)
assert SPEC and SPEC.loader
scanner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scanner)


def dual_layer_probe_json() -> str:
    return json.dumps(
        {
            "streams": [
                {
                    "index": 0,
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "width": 3840,
                    "height": 2160,
                },
                {
                    "index": 1,
                    "codec_type": "audio",
                    "codec_name": "dts",
                },
                {
                    "index": 2,
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "width": 1920,
                    "height": 1080,
                },
            ]
        }
    )


def test_enhancement_video_ordinals_uses_video_order_not_global_stream_index():
    payload = json.loads(dual_layer_probe_json())

    assert scanner.enhancement_video_ordinals(payload) == [1]


@pytest.mark.parametrize(("el_type", "verdict"), [("FEL", "fel"), ("MEL", "mel")])
def test_classify_bdmv_sample_uses_enhancement_stream_rpu(
    tmp_path, el_type: str, verdict: str
):
    commands: list[list[str]] = []

    def runner(command, **_kwargs):
        commands.append(command)
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(command, 0, dual_layer_probe_json(), "")
        if command[0] == "ffmpeg":
            Path(command[-1]).write_bytes(b"hevc")
            return subprocess.CompletedProcess(command, 0, "", "")
        if command[:2] == ["dovi_tool", "extract-rpu"]:
            output = Path(command[command.index("--rpu-out") + 1])
            output.write_bytes(b"rpu")
            return subprocess.CompletedProcess(command, 0, "", "")
        if command[:2] == ["dovi_tool", "info"]:
            return subprocess.CompletedProcess(
                command,
                0,
                json.dumps(
                    {
                        "el_type": el_type,
                        "vdr_rpu_profile": 1,
                        "disable_residual_flag": el_type == "MEL",
                    }
                ),
                "",
            )
        raise AssertionError(command)

    sample = tmp_path / "sample.m2ts"
    sample.write_bytes(b"sample")

    result = scanner.classify_bdmv_sample(sample, timeout=30, runner=runner)

    assert result["verdict"] == verdict
    assert result["reason"] == f"rpu_profile_7_{el_type.lower()}"
    ffmpeg_command = next(command for command in commands if command[0] == "ffmpeg")
    assert ffmpeg_command[ffmpeg_command.index("-map") + 1] == "0:v:1"


def test_classify_bdmv_sample_does_not_infer_fel_without_rpu(tmp_path):
    def runner(command, **_kwargs):
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(command, 0, dual_layer_probe_json(), "")
        if command[0] == "ffmpeg":
            Path(command[-1]).write_bytes(b"hevc")
            return subprocess.CompletedProcess(command, 0, "", "")
        if command[:2] == ["dovi_tool", "extract-rpu"]:
            return subprocess.CompletedProcess(command, 1, "", "No RPU found")
        raise AssertionError(command)

    sample = tmp_path / "sample.m2ts"
    sample.write_bytes(b"sample")

    result = scanner.classify_bdmv_sample(sample, timeout=30, runner=runner)

    assert result["verdict"] == "unknown"
    assert result["reason"] == "bdmv_rpu_not_found"


def test_probe_iso_video_classifies_sparse_udf_sample(monkeypatch):
    class Reader:
        @classmethod
        def for_http(cls, url, *, image_size, auth_header, timeout, attempts):
            assert url == "http://example.test/disc.iso"
            assert image_size == 80_000_000_000
            assert auth_header == "Basic redacted"
            assert timeout == 30
            assert attempts == 4
            return cls()

    monkeypatch.setattr(scanner, "HttpRangeReader", Reader)

    def udf_probe(reader, *, sample_bytes):
        assert isinstance(reader, Reader)
        assert sample_bytes == 8 * 1024 * 1024
        return UdfProbeResult(
            path="/BDMV/STREAM/00004.m2ts",
            size_bytes=79_000_000_000,
            lba=325_724,
            sample=b"sample bytes",
            request_count=8,
            fetched_bytes=9_000_000,
        )

    def classifier(path, *, timeout):
        assert path.read_bytes() == b"sample bytes"
        assert timeout == 30
        return {
            "verdict": "fel",
            "reason": "rpu_profile_7_fel",
            "summary": "rpu evidence",
            "error": "",
        }

    monkeypatch.setattr(scanner, "probe_udf_bdmv", udf_probe)
    monkeypatch.setattr(scanner, "classify_bdmv_sample", classifier)

    result = scanner.probe_iso_video(
        "http://example.test/disc.iso",
        "Basic redacted",
        image_size=80_000_000_000,
        timeout=30,
    )

    assert result["verdict"] == "fel"
    assert result["reason"] == "rpu_profile_7_fel"
    assert "requests=8" in result["summary"]
    assert "fetched_bytes=9000000" in result["summary"]


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (SparseUdfUnavailable("missing"), "sparse_udf_unavailable"),
        (SparseRangeError("timeout"), "sparse_udf_range_failed"),
        (SparseUdfParseError("invalid UDF"), "sparse_udf_parse_failed"),
    ],
)
def test_probe_iso_video_preserves_sparse_failure_reason(monkeypatch, error, reason):
    class Reader:
        @classmethod
        def for_http(cls, *_args, **_kwargs):
            return cls()

    monkeypatch.setattr(scanner, "HttpRangeReader", Reader)
    monkeypatch.setattr(
        scanner,
        "probe_udf_bdmv",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(error),
    )

    result = scanner.probe_iso_video(
        "http://example.test/disc.iso",
        "Basic redacted",
        image_size=80_000_000_000,
        timeout=30,
    )

    assert result["verdict"] == "unknown"
    assert result["reason"] == reason


def test_probe_remote_bdmv_stream_reads_bounded_prefix(monkeypatch):
    class Reader:
        request_count = 1
        fetched_bytes = 8 * 1024 * 1024

        @classmethod
        def for_http(cls, url, *, image_size, auth_header, timeout, attempts):
            assert url == "http://example.test/BDMV/STREAM/00004.m2ts"
            assert image_size == 79_000_000_000
            assert auth_header == "Basic redacted"
            assert timeout == 30
            assert attempts == 4
            return cls()

        def read(self, offset, length):
            assert offset == 0
            assert length == 8 * 1024 * 1024
            return b"sample bytes"

    monkeypatch.setattr(scanner, "HttpRangeReader", Reader)

    def classifier(path, *, timeout):
        assert path.read_bytes() == b"sample bytes"
        assert timeout == 30
        return {
            "verdict": "mel",
            "reason": "rpu_profile_7_mel",
            "summary": "rpu evidence",
            "error": "",
        }

    monkeypatch.setattr(scanner, "classify_bdmv_sample", classifier)

    result = scanner.probe_remote_bdmv_stream(
        "http://example.test/BDMV/STREAM/00004.m2ts",
        "Basic redacted",
        stream_size=79_000_000_000,
        timeout=30,
    )

    assert result["verdict"] == "mel"
    assert result["reason"] == "rpu_profile_7_mel"
    assert "fetched_bytes=8388608" in result["summary"]


def test_scan_movie_routes_m2ts_through_bounded_bdmv_probe(monkeypatch):
    monkeypatch.setattr(scanner, "find_local_media", lambda _path: None)
    monkeypatch.setattr(
        scanner, "remote_main_feature", lambda _url, _auth, video: video
    )
    monkeypatch.setattr(
        scanner,
        "find_largest_video",
        lambda *_args, **_kwargs: {
            "path": "/content/Movie/BDMV/STREAM/00004.m2ts",
            "size": 79_000_000_000,
        },
    )
    monkeypatch.setattr(
        scanner,
        "probe_remote_bdmv_stream",
        lambda *_args, **_kwargs: {
            "verdict": "fel",
            "reason": "rpu_profile_7_fel",
            "summary": "bounded",
            "error": "",
        },
        raising=False,
    )

    result = scanner.scan_movie(
        "http://example.test",
        "Basic redacted",
        {
            "index": "1",
            "title": "Movie",
            "movie_path": "/completed-symlinks/Movie/",
        },
        timeout=30,
        max_dirs=20,
    )

    assert result["verdict"] == "fel"
    assert result["reason"] == "rpu_profile_7_fel"


def test_probe_local_media_routes_m2ts_through_rpu_classifier(monkeypatch, tmp_path):
    sample = tmp_path / "00004.m2ts"
    sample.write_bytes(b"sample")
    expected = {
        "verdict": "mel",
        "reason": "rpu_profile_7_mel",
        "summary": "rpu evidence",
        "error": "",
    }

    def classifier(path, *, timeout):
        assert path == sample
        assert timeout == 30
        return expected

    monkeypatch.setattr(scanner, "classify_bdmv_sample", classifier)

    assert scanner.probe_local_media(sample, timeout=30) == expected


def test_probe_local_media_routes_iso_through_sparse_udf(monkeypatch, tmp_path):
    iso_path = tmp_path / "disc.iso"
    iso_path.write_bytes(b"x" * 100)
    captured: dict[str, object] = {}

    class Reader:
        def __init__(self, url, *, image_size, fetch):
            captured["url"] = url
            captured["image_size"] = image_size
            captured["fetch"] = fetch

    monkeypatch.setattr(scanner, "HttpRangeReader", Reader)

    def udf_probe(reader, *, sample_bytes):
        assert isinstance(reader, Reader)
        assert sample_bytes == 8 * 1024 * 1024
        return UdfProbeResult(
            path="/BDMV/STREAM/00001.m2ts",
            size_bytes=1234,
            lba=10,
            sample=b"sample bytes",
            request_count=2,
            fetched_bytes=4096,
        )

    def classifier(path, *, timeout):
        assert path.read_bytes() == b"sample bytes"
        assert timeout == 30
        return {
            "verdict": "fel",
            "reason": "rpu_profile_7_fel",
            "summary": "",
            "error": "",
        }

    monkeypatch.setattr(scanner, "probe_udf_bdmv", udf_probe)
    monkeypatch.setattr(scanner, "classify_bdmv_sample", classifier)

    result = scanner.probe_local_media(iso_path, timeout=30)

    assert result["verdict"] == "fel"
    assert captured["url"] == str(iso_path)
    assert captured["image_size"] == 100
    assert "requests=2" in result["summary"]
    assert "fetched_bytes=4096" in result["summary"]


def test_local_range_fetcher_reads_requested_byte_range(tmp_path):
    path = tmp_path / "disc.iso"
    payload = bytes(range(256)) * 4
    path.write_bytes(payload)

    fetch = scanner.local_range_fetcher(path)
    response = fetch(10, 19)

    assert response.status == 206
    assert response.body == payload[10:20]
    assert response.content_range == f"bytes 10-19/{len(payload)}"


def test_sanitize_error_redacts_full_credential_and_preserves_trailing_text():
    value = (
        "PROPFIND failed: Authorization: Basic dXNlcm5hbWU6cGFzc3dvcmQxMjM= "
        "while contacting server"
    )

    cleaned = scanner.sanitize_error(value)

    assert "dXNlcm5hbWU6cGFzc3dvcmQxMjM=" not in cleaned
    assert cleaned == (
        "PROPFIND failed: Authorization: Basic [redacted] while contacting server"
    )


def test_sanitize_error_handles_credential_followed_by_real_newline():
    value = "err Authorization: Basic dXNlcg==\r\nmoretrailing"

    cleaned = scanner.sanitize_error(value)

    assert cleaned == "err Authorization: Basic [redacted]\\r\\nmoretrailing"


def test_retry_timeouts_flag_with_no_values_parses_to_empty_list_not_none(
    monkeypatch,
):
    monkeypatch.setattr(
        "sys.argv",
        [
            "mass_scan_nzbdav.py",
            "--retry-timeouts",
            "--input",
            "x.csv",
            "--output",
            "y.csv",
        ],
    )

    args = scanner.parse_args()

    assert args.retry_timeouts == []
    assert args.retry_timeouts is not None


DISC = "/content/Movie/BDMV"


def _remote_disc(monkeypatch, playlists):
    listings = {
        f"{DISC}/STREAM/": [("00001.m2ts", 5), ("00009.m2ts", 9)],
        f"{DISC}/PLAYLIST/": [(name, 1) for name in playlists],
    }
    monkeypatch.setattr(
        scanner,
        "propfind",
        lambda _url, _auth, path, depth: [
            {"path": path + name, "size": size, "is_dir": False}
            for name, size in listings[path]
        ],
    )

    def urlopen(request, timeout):
        assert request.full_url == f"http://dav.test{DISC}/PLAYLIST/00800.mpls"
        return io.BytesIO(playlists["00800.mpls"])

    monkeypatch.setattr(scanner.urllib.request, "urlopen", urlopen)


def test_a_remote_disc_is_judged_by_its_main_feature(monkeypatch):
    largest = {"path": f"{DISC}/STREAM/00009.m2ts", "size": 9}
    _remote_disc(monkeypatch, {"00800.mpls": make_playlist(("00001", 0, 9))})

    assert scanner.remote_main_feature("http://dav.test", "Basic x", largest) == {
        "path": f"{DISC}/STREAM/00001.m2ts",
        "size": 5,
    }

    _remote_disc(monkeypatch, {})
    monkeypatch.setattr(scanner, "find_local_media", lambda _path: None)
    monkeypatch.setattr(scanner, "find_largest_video", lambda *_a, **_k: largest)
    result = scanner.scan_movie(
        "http://dav.test",
        "Basic x",
        {"movie_path": "/completed-symlinks/Movie/"},
        timeout=30,
        max_dirs=20,
    )
    assert (result["verdict"], result["reason"]) == ("unknown", "main_feature_unknown")


def test_a_local_disc_is_judged_by_its_main_feature(monkeypatch, tmp_path):
    streams = tmp_path / "Movie/BDMV/STREAM"
    streams.mkdir(parents=True)
    (streams / "00001.m2ts").write_bytes(b"movie")
    (streams / "00009.m2ts").write_bytes(b"long bonus")
    monkeypatch.setattr(scanner, "LOCAL_COMPLETED_ROOTS", (tmp_path,))
    probed = []
    monkeypatch.setattr(
        scanner,
        "probe_local_media",
        lambda path, timeout: probed.append(path) or {"verdict": "fel"},
    )

    def scan():
        return scanner.scan_movie(
            "http://dav.test",
            "Basic x",
            {"movie_path": "/completed-symlinks/Movie/"},
            timeout=30,
            max_dirs=20,
        )

    assert scan()["reason"] == "main_feature_unknown"

    playlists = streams.parent / "PLAYLIST"
    playlists.mkdir()
    (playlists / "00800.mpls").write_bytes(make_playlist(("00001", 0, 9)))
    assert scan()["verdict"] == "fel"
    assert probed == [streams / "00001.m2ts"]
