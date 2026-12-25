from __future__ import annotations

import ctypes
import ctypes.util
import http.client
import re
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from bdmv_playlist import main_feature_clips

# Real playlists are a few kilobytes.
MAX_PLAYLIST_BYTES = 1024 * 1024


class SparseReadError(RuntimeError):
    pass


class SparseUdfUnavailable(SparseReadError):
    pass


class SparseRangeError(SparseReadError):
    pass


class SparseUdfParseError(SparseReadError):
    pass


@dataclass(frozen=True)
class RangeResponse:
    status: int
    content_range: str
    body: bytes


RangeFetcher = Callable[[int, int], RangeResponse]
LibraryLoader = Callable[[str], Any]


@dataclass(frozen=True)
class UdfFile:
    path: str
    size_bytes: int
    lba: int


@dataclass(frozen=True)
class UdfProbeResult:
    path: str
    size_bytes: int
    lba: int
    sample: bytes
    request_count: int
    fetched_bytes: int


class HttpRangeReader:
    def __init__(
        self,
        url: str,
        *,
        image_size: int,
        fetch: RangeFetcher,
        window_bytes: int = 64 * 1024,
    ) -> None:
        self.url = url
        self.image_size = image_size
        self._fetch = fetch
        self.window_bytes = window_bytes
        self.request_count = 0
        self.fetched_bytes = 0
        self._cache: dict[int, bytes] = {}
        self._terminal_error: SparseRangeError | None = None

    @classmethod
    def for_http(
        cls,
        url: str,
        *,
        image_size: int,
        auth_header: str,
        timeout: int,
        attempts: int = 3,
        window_bytes: int = 64 * 1024,
    ) -> HttpRangeReader:
        return cls(
            url,
            image_size=image_size,
            fetch=http_range_fetcher(
                url,
                auth_header=auth_header,
                timeout=timeout,
                attempts=attempts,
            ),
            window_bytes=window_bytes,
        )

    @property
    def failure(self) -> SparseRangeError | None:
        """The failed request that ended all reading, if any."""
        return self._terminal_error

    def read(self, offset: int, length: int) -> bytes:
        if self._terminal_error is not None:
            raise self._terminal_error
        if offset < 0 or length < 1 or offset + length > self.image_size:
            # Not a transport failure -- don't latch _terminal_error, so a
            # single out-of-range request (e.g. libudfread probing near the
            # end of the image) doesn't poison every later read.
            raise SparseRangeError(
                f"invalid range offset={offset} length={length} image_size={self.image_size}"
            )

        if length <= self.window_bytes:
            result = b""
            for range_start, payload in self._cache.items():
                relative = offset - range_start
                if relative >= 0 and relative + length <= len(payload):
                    result = payload[relative : relative + length]
                    break
            if not result:
                range_start = offset
                range_end = min(
                    self.image_size - 1,
                    range_start + self.window_bytes - 1,
                )
                payload = self._request(range_start, range_end)
                self._cache[range_start] = payload
                result = payload[:length]
        else:
            result = self._request(offset, offset + length - 1)

        if (
            len(result) != length
        ):  # pragma: no cover - _request already guarantees length
            self._fail(
                f"short cached range response: expected {length} bytes, got {len(result)}"
            )
        return result

    def _request(self, start: int, end: int) -> bytes:
        try:
            response = self._fetch(start, end)
        except SparseRangeError as exc:
            self._terminal_error = exc
            raise
        expected_length = end - start + 1
        if response.status != 206:
            self._fail(
                f"expected HTTP 206 for bytes {start}-{end}, got {response.status}"
            )

        match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+|\*)", response.content_range)
        if not match or (int(match.group(1)), int(match.group(2))) != (start, end):
            self._fail(
                f"invalid Content-Range {response.content_range!r} for bytes {start}-{end}"
            )
        if len(response.body) != expected_length:
            self._fail(
                f"short range response: expected {expected_length} bytes, "
                f"got {len(response.body)}"
            )

        self.request_count += 1
        self.fetched_bytes += len(response.body)
        return response.body

    def _fail(self, message: str) -> None:
        error = SparseRangeError(message)
        self._terminal_error = error
        raise error


def http_range_fetcher(
    url: str,
    *,
    auth_header: str,
    timeout: int,
    attempts: int = 3,
) -> RangeFetcher:
    if attempts < 1:
        raise ValueError("attempts must be positive")
    clean_auth = auth_header.replace("\r", "").replace("\n", "")

    def fetch(start: int, end: int) -> RangeResponse:
        headers = {"Range": f"bytes={start}-{end}"}
        if clean_auth:
            headers["Authorization"] = clean_auth
        request = urllib.request.Request(url, headers=headers)
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    body = response.read(end - start + 2)
                    return RangeResponse(
                        status=int(response.status),
                        content_range=response.headers.get("Content-Range", ""),
                        body=body,
                    )
            except (OSError, http.client.HTTPException) as exc:
                last_error = exc
                if attempt < attempts:
                    time.sleep(min(2 ** (attempt - 1), 10))
        assert last_error is not None
        raise SparseRangeError(
            f"range bytes={start}-{end} failed after {attempts} attempts: "
            f"{type(last_error).__name__}: {last_error}"
        ) from last_error

    return fetch


def select_largest_m2ts(entries: list[UdfFile]) -> UdfFile | None:
    candidates = [entry for entry in entries if entry.path.lower().endswith(".m2ts")]
    return max(candidates, key=lambda entry: entry.size_bytes, default=None)


def load_libudfread(
    *,
    loader: LibraryLoader = ctypes.CDLL,
    candidates: tuple[str, ...] | None = None,
) -> Any:
    if candidates is None:
        discovered = ctypes.util.find_library("udfread")
        candidates = tuple(
            dict.fromkeys(
                candidate
                for candidate in (
                    discovered,
                    "/opt/homebrew/lib/libudfread.dylib",
                    "/usr/local/lib/libudfread.dylib",
                    "libudfread.so.0",
                    "libudfread.so",
                )
                if candidate
            )
        )
    errors = []
    for candidate in candidates:
        try:
            return loader(candidate)
        except OSError as exc:
            errors.append(f"{candidate}: {exc}")
    detail = "; ".join(errors) if errors else "no library candidates"
    raise SparseUdfUnavailable(f"libudfread is unavailable: {detail}")


class _BlockInput(ctypes.Structure):
    pass


_CloseCallback = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(_BlockInput))
_ReadCallback = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.POINTER(_BlockInput),
    ctypes.c_uint32,
    ctypes.c_void_p,
    ctypes.c_uint32,
    ctypes.c_int,
)
_SizeCallback = ctypes.CFUNCTYPE(ctypes.c_uint32, ctypes.POINTER(_BlockInput))
_BlockInput._fields_ = [
    ("close", _CloseCallback),
    ("read", _ReadCallback),
    ("size", _SizeCallback),
]


class _Dirent(ctypes.Structure):
    _fields_ = [
        ("d_type", ctypes.c_uint),
        ("d_name", ctypes.c_char_p),
    ]


def probe_udf_bdmv(
    reader: HttpRangeReader,
    *,
    sample_bytes: int,
    library: Any | None = None,
) -> UdfProbeResult:
    if sample_bytes < 1:
        raise SparseReadError("sample_bytes must be positive")
    lib = library or load_libudfread()
    _configure_libudfread(lib)
    callback_errors: list[Exception] = []

    @_CloseCallback
    def close_callback(_input: ctypes.POINTER(_BlockInput)) -> int:
        return 0

    @_ReadCallback
    def read_callback(
        _input: ctypes.POINTER(_BlockInput),
        lba: int,
        buffer: int,
        block_count: int,
        _flags: int,
    ) -> int:
        try:
            payload = reader.read(lba * 2048, block_count * 2048)
            ctypes.memmove(buffer, payload, len(payload))
            return block_count
        except Exception as exc:  # noqa: BLE001 - ctypes callback boundary: an
            # exception must never propagate out of a C callback (undefined
            # behavior / crash), so it's recorded and reported via a -1
            # return instead.
            callback_errors.append(exc)
            return -1

    @_SizeCallback
    def size_callback(_input: ctypes.POINTER(_BlockInput)) -> int:
        return reader.image_size // 2048

    block_input = _BlockInput(close_callback, read_callback, size_callback)
    udf = lib.udfread_init()
    if not udf:
        raise SparseReadError("udfread_init failed")

    stream_dir = None
    selected_file = None
    try:
        if lib.udfread_open_input(udf, ctypes.byref(block_input)) < 0:
            detail = f": {callback_errors[-1]}" if callback_errors else ""
            raise SparseUdfParseError(f"libudfread could not open UDF image{detail}")

        stream_dir = lib.udfread_opendir(udf, b"/BDMV/STREAM")
        if not stream_dir:
            raise SparseUdfParseError("UDF image does not contain /BDMV/STREAM")

        entries: list[UdfFile] = []
        dirent = _Dirent()
        while lib.udfread_readdir(stream_dir, ctypes.byref(dirent)):
            name_bytes = dirent.d_name or b""
            name = name_bytes.decode("utf-8", "replace")
            if not name.lower().endswith(".m2ts"):
                continue
            current_file = lib.udfread_file_openat(stream_dir, name_bytes)
            if not current_file:
                continue
            try:
                entries.append(
                    UdfFile(
                        path=f"/BDMV/STREAM/{name}",
                        size_bytes=int(lib.udfread_file_size(current_file)),
                        lba=int(lib.udfread_file_lba(current_file, 0)),
                    )
                )
            finally:
                lib.udfread_file_close(current_file)

        if not entries:
            raise SparseUdfParseError("UDF image contains no BDMV .m2ts files")
        # The largest stream can belong to a bonus feature, so only the clips
        # of the longest playlist can speak for the movie.
        main_clips = main_feature_clips(_read_playlists(lib, udf))
        selected = select_largest_m2ts(
            [entry for entry in entries if PurePosixPath(entry.path).stem in main_clips]
        )
        if selected is None:
            raise SparseUdfParseError("no playlist identifies the main feature")

        selected_file = lib.udfread_file_open(udf, selected.path.encode("utf-8"))
        if not selected_file:
            raise SparseUdfParseError(f"could not reopen UDF file {selected.path}")

        sample_length = min(sample_bytes, selected.size_bytes)
        sample_blocks = (sample_length + 2047) // 2048
        sample_buffer = ctypes.create_string_buffer(sample_blocks * 2048)
        blocks_read = int(
            lib.udfread_read_blocks(
                selected_file,
                sample_buffer,
                0,
                sample_blocks,
                0,
            )
        )
        # The library also counts the blocks that it got before a failed request.
        if blocks_read < 1 or reader.failure is not None:
            detail = f": {callback_errors[-1]}" if callback_errors else ""
            raise SparseUdfParseError(f"could not read UDF stream sample{detail}")
        sample = sample_buffer.raw[: min(sample_length, blocks_read * 2048)]
        return UdfProbeResult(
            path=selected.path,
            size_bytes=selected.size_bytes,
            lba=selected.lba,
            sample=sample,
            request_count=reader.request_count,
            fetched_bytes=reader.fetched_bytes,
        )
    except SparseUdfParseError as exc:
        # The library reports a failed request like a damaged image, but only
        # the image's own faults are final.
        if reader.failure is not None:
            raise reader.failure from exc
        raise
    finally:
        if selected_file:
            lib.udfread_file_close(selected_file)
        if stream_dir:
            lib.udfread_closedir(stream_dir)
        lib.udfread_close(udf)


def _read_playlists(lib: Any, udf: Any) -> list[bytes]:
    playlist_dir = lib.udfread_opendir(udf, b"/BDMV/PLAYLIST")
    if not playlist_dir:
        return []
    playlists = []
    try:
        dirent = _Dirent()
        while lib.udfread_readdir(playlist_dir, ctypes.byref(dirent)):
            name = dirent.d_name or b""
            if not name.lower().endswith(b".mpls"):
                continue
            handle = lib.udfread_file_openat(playlist_dir, name)
            if not handle:
                continue
            try:
                size = min(int(lib.udfread_file_size(handle)), MAX_PLAYLIST_BYTES)
                blocks = (size + 2047) // 2048
                buffer = ctypes.create_string_buffer(blocks * 2048)
                read = int(lib.udfread_read_blocks(handle, buffer, 0, blocks, 0))
                playlists.append(buffer.raw[: min(size, read * 2048)])
            finally:
                lib.udfread_file_close(handle)
    finally:
        lib.udfread_closedir(playlist_dir)
    return playlists


def _configure_libudfread(lib: Any) -> None:
    lib.udfread_init.restype = ctypes.c_void_p
    lib.udfread_open_input.argtypes = [ctypes.c_void_p, ctypes.POINTER(_BlockInput)]
    lib.udfread_open_input.restype = ctypes.c_int
    lib.udfread_opendir.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.udfread_opendir.restype = ctypes.c_void_p
    lib.udfread_readdir.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Dirent)]
    lib.udfread_readdir.restype = ctypes.POINTER(_Dirent)
    lib.udfread_closedir.argtypes = [ctypes.c_void_p]
    lib.udfread_file_openat.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.udfread_file_openat.restype = ctypes.c_void_p
    lib.udfread_file_open.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.udfread_file_open.restype = ctypes.c_void_p
    lib.udfread_file_size.argtypes = [ctypes.c_void_p]
    lib.udfread_file_size.restype = ctypes.c_int64
    lib.udfread_file_lba.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    lib.udfread_file_lba.restype = ctypes.c_uint32
    lib.udfread_read_blocks.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_int,
    ]
    lib.udfread_read_blocks.restype = ctypes.c_uint32
    lib.udfread_file_close.argtypes = [ctypes.c_void_p]
    lib.udfread_close.argtypes = [ctypes.c_void_p]
