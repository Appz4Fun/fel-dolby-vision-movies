from __future__ import annotations

import ctypes
import http.client
import shutil
import struct
import subprocess
import types
from typing import ClassVar

import pytest

import sparse_udf
from bdmv_playlist import main_feature_clips, playlist_clips
from sparse_udf import (
    HttpRangeReader,
    RangeResponse,
    SparseRangeError,
    SparseReadError,
    SparseUdfParseError,
    SparseUdfUnavailable,
    UdfFile,
    http_range_fetcher,
    load_libudfread,
    probe_udf_bdmv,
    select_largest_m2ts,
)


def make_playlist(*clips: tuple[str, int, int]) -> bytes:
    items = b""
    for clip_id, time_in, time_out in clips:
        item = (
            clip_id.encode()
            + b"M2TS"
            + b"\0" * 3
            + struct.pack(">II", time_in, time_out)
        )
        items += struct.pack(">H", len(item)) + item
    header = b"MPLS0300" + struct.pack(">I", 40) + b"\0" * 28
    return header + struct.pack(">IHHH", len(items) + 6, 0, len(clips), 0) + items


def make_response(start: int, end: int, total: int = 1_000_000) -> RangeResponse:
    return RangeResponse(
        status=206,
        content_range=f"bytes {start}-{end}/{total}",
        body=bytes(offset % 251 for offset in range(start, end + 1)),
    )


def test_small_reads_share_one_aligned_cache_window():
    calls: list[tuple[int, int]] = []

    def fetch(start: int, end: int) -> RangeResponse:
        calls.append((start, end))
        return make_response(start, end)

    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000_000,
        fetch=fetch,
        window_bytes=64 * 1024,
    )

    first = reader.read(16 * 2048, 2048)
    second = reader.read(17 * 2048, 2048)

    assert calls == [(16 * 2048, 16 * 2048 + 64 * 1024 - 1)]
    assert first == make_response(16 * 2048, 17 * 2048 - 1).body
    assert second == make_response(17 * 2048, 18 * 2048 - 1).body
    assert reader.request_count == 1
    assert reader.fetched_bytes == 64 * 1024


def test_read_in_another_window_makes_another_request():
    calls: list[tuple[int, int]] = []

    def fetch(start: int, end: int) -> RangeResponse:
        calls.append((start, end))
        return make_response(start, end)

    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000_000,
        fetch=fetch,
        window_bytes=64 * 1024,
    )

    reader.read(0, 2048)
    reader.read(256 * 2048, 2048)

    assert calls == [(0, 64 * 1024 - 1), (8 * 64 * 1024, 9 * 64 * 1024 - 1)]


def test_unaligned_small_read_starts_cache_at_requested_offset():
    calls: list[tuple[int, int]] = []

    def fetch(start: int, end: int) -> RangeResponse:
        calls.append((start, end))
        return make_response(start, end)

    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000_000,
        fetch=fetch,
        window_bytes=64 * 1024,
    )

    result = reader.read(63 * 1024, 2048)

    assert calls == [(63 * 1024, 127 * 1024 - 1)]
    assert result == make_response(63 * 1024, 65 * 1024 - 1).body


def test_reader_does_not_repeat_requests_after_terminal_range_failure():
    calls = 0

    def fetch(_start: int, _end: int) -> RangeResponse:
        nonlocal calls
        calls += 1
        raise sparse_udf.SparseRangeError("range attempts exhausted")

    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000_000,
        fetch=fetch,
        window_bytes=64 * 1024,
    )

    with pytest.raises(sparse_udf.SparseRangeError, match="attempts exhausted"):
        reader.read(0, 2048)
    with pytest.raises(sparse_udf.SparseRangeError, match="attempts exhausted"):
        reader.read(256 * 2048, 2048)

    assert calls == 1


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (
            RangeResponse(status=200, content_range="", body=b"x" * 2048),
            "HTTP 206",
        ),
        (
            RangeResponse(
                status=206,
                content_range="bytes 1-65536/1000000",
                body=b"x" * (64 * 1024),
            ),
            "Content-Range",
        ),
        (
            RangeResponse(
                status=206,
                content_range="bytes 0-65535/1000000",
                body=b"x" * 2048,
            ),
            "short range response",
        ),
    ],
)
def test_invalid_range_response_is_rejected(response: RangeResponse, message: str):
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000_000,
        fetch=lambda _start, _end: response,
        window_bytes=64 * 1024,
    )

    with pytest.raises(SparseReadError, match=message):
        reader.read(0, 2048)


def test_http_fetcher_caps_response_when_server_ignores_range(monkeypatch):
    class Response:
        status = 200
        headers: ClassVar[dict[str, str]] = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, limit: int) -> bytes:
            assert limit == 2049
            return b"x" * limit

    def urlopen(request, timeout):
        assert request.get_header("Range") == "bytes=0-2047"
        assert timeout == 30
        return Response()

    monkeypatch.setattr(sparse_udf.urllib.request, "urlopen", urlopen)
    fetch = http_range_fetcher(
        "http://example.test/disc.iso",
        auth_header="Basic redacted",
        timeout=30,
    )

    response = fetch(0, 2047)

    assert response.status == 200
    assert len(response.body) == 2049


@pytest.mark.parametrize(
    "error", [TimeoutError("transient stall"), http.client.IncompleteRead(b"x")]
)
def test_http_fetcher_retries_transient_errors(monkeypatch, error):
    calls = 0
    monkeypatch.setattr(sparse_udf.time, "sleep", lambda _seconds: None)

    class Response:
        status = 206
        headers: ClassVar[dict[str, str]] = {"Content-Range": "bytes 0-2047/1000000"}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit: int) -> bytes:
            return b"x" * 2048

    def urlopen(_request, timeout):
        nonlocal calls
        calls += 1
        assert timeout == 5
        if calls == 1:
            raise error
        return Response()

    monkeypatch.setattr(sparse_udf.urllib.request, "urlopen", urlopen)
    fetch = http_range_fetcher(
        "http://example.test/disc.iso",
        auth_header="Basic redacted",
        timeout=5,
        attempts=2,
    )

    response = fetch(0, 2047)

    assert response.status == 206
    assert calls == 2


def test_http_fetcher_reports_retry_exhaustion(monkeypatch):
    calls = 0
    monkeypatch.setattr(sparse_udf.time, "sleep", lambda _seconds: None)

    def urlopen(_request, timeout):
        nonlocal calls
        assert timeout == 5
        calls += 1
        raise TimeoutError("stalled")

    monkeypatch.setattr(sparse_udf.urllib.request, "urlopen", urlopen)
    fetch = http_range_fetcher(
        "http://example.test/disc.iso",
        auth_header="Basic redacted",
        timeout=5,
        attempts=3,
    )

    with pytest.raises(sparse_udf.SparseRangeError, match="after 3 attempts"):
        fetch(0, 2047)

    assert calls == 3


def test_select_largest_m2ts_is_case_insensitive():
    entries = [
        UdfFile(path="/BDMV/STREAM/00001.M2TS", size_bytes=100, lba=30),
        UdfFile(path="/BDMV/STREAM/00002.m2ts", size_bytes=300, lba=40),
        UdfFile(path="/BDMV/STREAM/notes.txt", size_bytes=500, lba=50),
    ]

    selected = select_largest_m2ts(entries)

    assert selected == entries[1]


def test_load_libudfread_tries_candidates_in_order():
    calls: list[str] = []
    loaded = object()

    def loader(path: str):
        calls.append(path)
        if path == "first":
            raise OSError("missing")
        return loaded

    result = load_libudfread(loader=loader, candidates=("first", "second"))

    assert result is loaded
    assert calls == ["first", "second"]


def test_load_libudfread_discovers_default_candidates(monkeypatch):
    monkeypatch.setattr(
        sparse_udf.ctypes.util, "find_library", lambda _name: "discovered.so"
    )
    seen: list[str] = []

    def loader(path: str):
        seen.append(path)
        if path == "discovered.so":
            return object()
        raise OSError(path)

    load_libudfread(loader=loader)

    assert seen[0] == "discovered.so"


def test_load_libudfread_reports_unavailable():
    with pytest.raises(SparseUdfUnavailable, match="libudfread"):
        load_libudfread(
            loader=lambda path: (_ for _ in ()).throw(OSError(path)),
            candidates=("missing",),
        )


def _has_libudfread() -> bool:
    try:
        load_libudfread()
    except SparseUdfUnavailable:
        return False
    return True


@pytest.mark.skipif(
    not shutil.which("hdiutil") or not _has_libudfread(),
    reason="needs hdiutil to make the UDF image and libudfread to read it",
)
def test_probe_udf_bdmv_reads_the_main_features_largest_stream(tmp_path):
    disc = tmp_path / "disc"
    stream_dir = disc / "BDMV" / "STREAM"
    stream_dir.mkdir(parents=True)
    (stream_dir / "00001.m2ts").write_bytes(b"A" * (128 * 1024))
    (stream_dir / "00002.M2TS").write_bytes(b"B" * (256 * 1024))
    # The largest stream belongs to a short bonus feature.
    (stream_dir / "00003.m2ts").write_bytes(b"C" * (512 * 1024))
    playlist_dir = disc / "BDMV" / "PLAYLIST"
    playlist_dir.mkdir()
    (playlist_dir / "00800.mpls").write_bytes(
        make_playlist(("00001", 0, 90_000), ("00002", 0, 900_000))
    )
    (playlist_dir / "00900.mpls").write_bytes(make_playlist(("00003", 0, 45_000)))
    image = tmp_path / "disc.iso"
    subprocess.run(
        [
            "hdiutil",
            "makehybrid",
            "-quiet",
            "-udf",
            "-udf-volume-name",
            "SPARSE_TEST",
            "-o",
            str(image),
            str(disc),
        ],
        check=True,
    )
    image_data = image.read_bytes()

    def fetch(start: int, end: int) -> RangeResponse:
        return RangeResponse(
            status=206,
            content_range=f"bytes {start}-{end}/{len(image_data)}",
            body=image_data[start : end + 1],
        )

    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=len(image_data),
        fetch=fetch,
        window_bytes=64 * 1024,
    )

    result = probe_udf_bdmv(reader, sample_bytes=64 * 1024)

    assert result.path == "/BDMV/STREAM/00002.M2TS"
    assert result.size_bytes == 256 * 1024
    assert result.lba > 0
    assert result.sample == b"B" * (64 * 1024)
    assert result.fetched_bytes < len(image_data)


def test_for_http_builds_reader_backed_by_range_fetcher(monkeypatch):
    captured = {}

    def fake_http_range_fetcher(url, *, auth_header, timeout, attempts):
        captured["args"] = (url, auth_header, timeout, attempts)
        return lambda start, end: make_response(start, end)

    monkeypatch.setattr(sparse_udf, "http_range_fetcher", fake_http_range_fetcher)

    reader = HttpRangeReader.for_http(
        "http://example.test/disc.iso",
        image_size=1_000_000,
        auth_header="Basic redacted",
        timeout=30,
        attempts=5,
        window_bytes=8192,
    )

    assert reader.url == "http://example.test/disc.iso"
    assert reader.image_size == 1_000_000
    assert reader.window_bytes == 8192
    assert captured["args"] == (
        "http://example.test/disc.iso",
        "Basic redacted",
        30,
        5,
    )
    assert reader.read(0, 16) == make_response(0, 8191).body[:16]


def test_read_rejects_out_of_bounds_range():
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000,
        fetch=lambda _start, _end: make_response(0, 0),
        window_bytes=64 * 1024,
    )

    with pytest.raises(SparseRangeError, match="invalid range"):
        reader.read(-1, 10)
    with pytest.raises(SparseRangeError, match="invalid range"):
        reader.read(0, 0)
    with pytest.raises(SparseRangeError, match="invalid range"):
        reader.read(995, 10)


def test_out_of_bounds_range_does_not_poison_later_reads():
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000,
        fetch=lambda start, end: make_response(start, end),
        window_bytes=64 * 1024,
    )

    with pytest.raises(SparseRangeError, match="invalid range"):
        reader.read(995, 10)

    # A single bad range request must not latch a terminal error -- the
    # reader should still be usable for an in-bounds read afterward.
    assert reader.read(0, 16) == make_response(0, 999).body[:16]


def test_read_larger_than_window_bypasses_cache():
    calls: list[tuple[int, int]] = []

    def fetch(start: int, end: int) -> RangeResponse:
        calls.append((start, end))
        return make_response(start, end)

    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000_000,
        fetch=fetch,
        window_bytes=64 * 1024,
    )

    result = reader.read(0, 128 * 1024)

    assert calls == [(0, 128 * 1024 - 1)]
    assert result == make_response(0, 128 * 1024 - 1).body


def test_http_range_fetcher_rejects_non_positive_attempts():
    with pytest.raises(ValueError, match="attempts must be positive"):
        http_range_fetcher(
            "http://example.test/disc.iso",
            auth_header="Basic redacted",
            timeout=5,
            attempts=0,
        )


def test_probe_udf_bdmv_rejects_non_positive_sample_bytes():
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000,
        fetch=lambda _start, _end: make_response(0, 0),
        window_bytes=64 * 1024,
    )

    with pytest.raises(SparseReadError, match="sample_bytes must be positive"):
        probe_udf_bdmv(reader, sample_bytes=0)


def _make_fake_lib(**overrides) -> types.SimpleNamespace:
    """A stand-in libudfread with harmless defaults for every entry point.

    `_configure_libudfread` unconditionally sets `.argtypes`/`.restype` on
    every one of these, so all of them must exist even when a given test
    never calls most of them.
    """
    lib = types.SimpleNamespace(
        udfread_init=lambda: 1,
        udfread_open_input=lambda udf, block_input: 0,
        udfread_opendir=lambda udf, path: 2 if path.endswith(b"PLAYLIST") else 1,
        udfread_readdir=lambda stream_dir, dirent: 0,
        udfread_closedir=lambda stream_dir: 0,
        udfread_file_openat=lambda stream_dir, name: 1,
        udfread_file_open=lambda udf, path: 1,
        udfread_file_size=lambda handle: 2048,
        udfread_file_lba=lambda handle, offset: 10,
        udfread_read_blocks=_read_blocks,
        udfread_file_close=lambda handle: 0,
        udfread_close=lambda udf: 0,
    )
    for name, fn in overrides.items():
        setattr(lib, name, fn)
    return lib


@pytest.fixture
def byref_identity(monkeypatch):
    """Make `ctypes.byref(x)` return `x` itself.

    The fakes below are plain Python callables standing in for a real C
    library, so there is no foreign-call boundary to marshal a `byref()`
    reference through. Returning the object itself lets a fake
    `udfread_readdir`/`udfread_open_input` mutate/call the real
    `_Dirent`/`_BlockInput` structures `probe_udf_bdmv` builds internally.
    """
    monkeypatch.setattr(sparse_udf.ctypes, "byref", lambda obj: obj)


def _reader_with_failing_fetch() -> HttpRangeReader:
    def fetch(_start: int, _end: int) -> RangeResponse:
        raise sparse_udf.SparseRangeError("range attempts exhausted")

    return HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=10_000_000,
        fetch=fetch,
        window_bytes=64 * 1024,
    )


def _single_entry_readdir(name: bytes, playlist: bytes = b"00800.mpls"):
    """List one file in STREAM (handle 1) and one in PLAYLIST (handle 2)."""
    listed = set()

    def readdir(directory, dirent):
        if directory in listed:
            return 0
        listed.add(directory)
        dirent.d_name = playlist if directory == 2 else name
        return 1

    return readdir


def _read_blocks(_handle, buffer, _start, blocks, _flags):
    """Every file reads as a playlist of clip 00001."""
    data = make_playlist(("00001", 0, 45_000))
    buffer[: len(data)] = data
    return blocks


def test_probe_udf_bdmv_reports_init_failure(byref_identity):
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000,
        fetch=lambda _start, _end: make_response(0, 0),
        window_bytes=64 * 1024,
    )
    lib = _make_fake_lib(udfread_init=lambda: 0)

    with pytest.raises(SparseReadError, match="udfread_init failed"):
        probe_udf_bdmv(reader, sample_bytes=1024, library=lib)


def test_probe_udf_bdmv_reports_open_input_failure(byref_identity):
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000,
        fetch=lambda _start, _end: make_response(0, 0),
        window_bytes=64 * 1024,
    )
    lib = _make_fake_lib(udfread_open_input=lambda udf, block_input: -1)

    with pytest.raises(SparseUdfParseError, match="could not open UDF image"):
        probe_udf_bdmv(reader, sample_bytes=1024, library=lib)


def test_probe_udf_bdmv_reraises_range_error_surfaced_during_open(byref_identity):
    reader = _reader_with_failing_fetch()

    def open_input(_udf, block_input):
        # A real libudfread issues block reads (and queries the image size)
        # while opening the volume; drive those same callbacks here so a
        # range failure surfaced through them is exercised and propagated.
        assert block_input.size(None) == reader.image_size // 2048
        result = block_input.read(None, 0, ctypes.create_string_buffer(2048), 1, 0)
        assert result == -1
        return -1

    lib = _make_fake_lib(udfread_open_input=open_input)

    with pytest.raises(SparseRangeError, match="attempts exhausted"):
        probe_udf_bdmv(reader, sample_bytes=1024, library=lib)


def test_probe_udf_bdmv_reports_missing_stream_dir(byref_identity):
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000,
        fetch=lambda _start, _end: make_response(0, 0),
        window_bytes=64 * 1024,
    )
    lib = _make_fake_lib(udfread_opendir=lambda udf, path: 0)

    with pytest.raises(SparseUdfParseError, match="does not contain /BDMV/STREAM"):
        probe_udf_bdmv(reader, sample_bytes=1024, library=lib)


def test_probe_udf_bdmv_skips_non_m2ts_entries_and_reports_no_streams(byref_identity):
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000,
        fetch=lambda _start, _end: make_response(0, 0),
        window_bytes=64 * 1024,
    )
    lib = _make_fake_lib(udfread_readdir=_single_entry_readdir(b"clipinf.bin"))

    with pytest.raises(SparseUdfParseError, match="contains no BDMV .m2ts files"):
        probe_udf_bdmv(reader, sample_bytes=1024, library=lib)


def test_probe_udf_bdmv_skips_entries_that_fail_to_open(byref_identity):
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000,
        fetch=lambda _start, _end: make_response(0, 0),
        window_bytes=64 * 1024,
    )
    lib = _make_fake_lib(
        udfread_readdir=_single_entry_readdir(b"00001.m2ts"),
        udfread_file_openat=lambda stream_dir, name: 0,
    )

    with pytest.raises(SparseUdfParseError, match="contains no BDMV .m2ts files"):
        probe_udf_bdmv(reader, sample_bytes=1024, library=lib)


def test_probe_udf_bdmv_reports_reopen_failure(byref_identity):
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000,
        fetch=lambda _start, _end: make_response(0, 0),
        window_bytes=64 * 1024,
    )
    lib = _make_fake_lib(
        udfread_readdir=_single_entry_readdir(b"00001.m2ts"),
        udfread_file_open=lambda udf, path: 0,
    )

    with pytest.raises(SparseUdfParseError, match="could not reopen UDF file"):
        probe_udf_bdmv(reader, sample_bytes=1024, library=lib)


def test_probe_udf_bdmv_reports_sample_read_failure(byref_identity):
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000,
        fetch=lambda _start, _end: make_response(0, 0),
        window_bytes=64 * 1024,
    )
    lib = _make_fake_lib(
        udfread_readdir=_single_entry_readdir(b"00001.m2ts"),
        udfread_file_open=lambda udf, path: 3,
        udfread_read_blocks=lambda handle, buf, start, blocks, flags: (
            0 if handle == 3 else _read_blocks(handle, buf, start, blocks, flags)
        ),
    )

    with pytest.raises(SparseUdfParseError, match="could not read UDF stream sample"):
        probe_udf_bdmv(reader, sample_bytes=1024, library=lib)


def test_probe_udf_bdmv_succeeds_end_to_end_with_fake_library(byref_identity):
    # Exercises the full success path (no hdiutil/real libudfread required),
    # so it still covers this branch on platforms where the real-library
    # integration test below is skipped.
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000,
        fetch=lambda _start, _end: make_response(0, 0),
        window_bytes=64 * 1024,
    )
    lib = _make_fake_lib(udfread_readdir=_single_entry_readdir(b"00001.m2ts"))

    result = probe_udf_bdmv(reader, sample_bytes=1024, library=lib)

    assert result.path == "/BDMV/STREAM/00001.m2ts"
    assert result.size_bytes == 2048
    assert result.lba == 10
    assert len(result.sample) == 1024


def test_probe_udf_bdmv_open_input_callbacks_close_and_read_succeed(byref_identity):
    # Drives the block_input.close/read callbacks through their success
    # paths directly (a real libudfread does this while opening a volume),
    # covering close_callback's return and read_callback's return-block_count
    # path without requiring the real library.
    calls: list[tuple[int, int]] = []

    def fetch(start: int, end: int) -> RangeResponse:
        calls.append((start, end))
        return make_response(start, end)

    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=10_000_000,
        fetch=fetch,
        window_bytes=64 * 1024,
    )

    def open_input(_udf, block_input):
        assert block_input.close(None) == 0
        buffer = ctypes.create_string_buffer(2048)
        assert block_input.read(None, 0, buffer, 1, 0) == 1
        return 0

    lib = _make_fake_lib(
        udfread_open_input=open_input,
        udfread_readdir=_single_entry_readdir(b"00001.m2ts"),
    )

    result = probe_udf_bdmv(reader, sample_bytes=1024, library=lib)

    assert result.path == "/BDMV/STREAM/00001.m2ts"


def test_main_feature_is_the_longest_playlist():
    movie = make_playlist(("00010", 0, 500), ("00011", 100, 600))
    # Ten rounds of the same clip are one clip.
    loop = make_playlist(*[("00099", 0, 300)] * 10)

    assert playlist_clips(movie) == [("00010", 500), ("00011", 500)]
    assert playlist_clips(loop) == [("00099", 300)]
    assert main_feature_clips([loop, b"junk", movie[:60], movie]) == {"00010", "00011"}
    assert main_feature_clips([b"junk"]) == set()


@pytest.mark.parametrize(
    "overrides",
    [
        # No PLAYLIST folder, one without playlists, and one that won't open.
        {"udfread_opendir": lambda udf, path: 0 if path.endswith(b"PLAYLIST") else 1},
        {"udfread_readdir": _single_entry_readdir(b"00001.m2ts", b"notes.txt")},
        {
            "udfread_file_openat": lambda directory, name: (
                0 if name.endswith(b".mpls") else 1
            )
        },
        # The playlist names a clip the image doesn't hold.
        {"udfread_readdir": _single_entry_readdir(b"00002.m2ts")},
    ],
)
def test_probe_udf_bdmv_gives_no_answer_without_a_main_feature(
    byref_identity, overrides
):
    reader = HttpRangeReader(
        "http://example.test/disc.iso",
        image_size=1_000,
        fetch=lambda _start, _end: make_response(0, 0),
        window_bytes=64 * 1024,
    )
    lib = _make_fake_lib(
        **{"udfread_readdir": _single_entry_readdir(b"00001.m2ts"), **overrides}
    )

    with pytest.raises(SparseUdfParseError, match="no playlist identifies"):
        probe_udf_bdmv(reader, sample_bytes=1024, library=lib)


def test_probe_udf_bdmv_reraises_range_error_from_playlist_read(byref_identity):
    reader = _reader_with_failing_fetch()

    def open_input(_udf, block_input):
        block_input.read(None, 0, ctypes.create_string_buffer(2048), 1, 0)
        return 0

    lib = _make_fake_lib(
        udfread_open_input=open_input,
        udfread_readdir=_single_entry_readdir(b"00001.m2ts"),
        udfread_read_blocks=lambda handle, buf, start, blocks, flags: 0,
    )

    # A dropped connection isn't a disc without a main feature: it can be retried.
    with pytest.raises(SparseRangeError, match="attempts exhausted"):
        probe_udf_bdmv(reader, sample_bytes=1024, library=lib)


@pytest.mark.parametrize(
    "broken",
    [
        {"udfread_opendir": lambda udf, path: 0},
        {"udfread_readdir": lambda directory, dirent: 0},
        {
            "udfread_readdir": _single_entry_readdir(b"00001.m2ts"),
            "udfread_file_open": lambda udf, path: 0,
        },
        # The library got some blocks before the failure.
        {
            "udfread_readdir": _single_entry_readdir(b"00001.m2ts"),
            "udfread_read_blocks": _read_blocks,
        },
    ],
    ids=["stream folder", "stream listing", "stream", "sample"],
)
def test_a_failed_request_is_not_taken_for_a_damaged_image(byref_identity, broken):
    def open_input(_udf, block_input):
        block_input.read(None, 0, ctypes.create_string_buffer(2048), 1, 0)
        return 0

    lib = _make_fake_lib(udfread_open_input=open_input, **broken)

    with pytest.raises(SparseRangeError, match="attempts exhausted"):
        probe_udf_bdmv(_reader_with_failing_fetch(), sample_bytes=1024, library=lib)


def test_probe_udf_bdmv_reraises_range_error_from_sample_read(byref_identity):
    reader = _reader_with_failing_fetch()

    def open_input(_udf, block_input):
        # Surface (and swallow) one range failure so callback_errors is
        # populated, but report success so the scan reaches the sample read.
        block_input.read(None, 0, ctypes.create_string_buffer(2048), 1, 0)
        return 0

    lib = _make_fake_lib(
        udfread_open_input=open_input,
        udfread_readdir=_single_entry_readdir(b"00001.m2ts"),
        udfread_file_open=lambda udf, path: 3,
        udfread_read_blocks=lambda handle, buf, start, blocks, flags: (
            0 if handle == 3 else _read_blocks(handle, buf, start, blocks, flags)
        ),
    )

    with pytest.raises(SparseRangeError, match="attempts exhausted"):
        probe_udf_bdmv(reader, sample_bytes=1024, library=lib)
