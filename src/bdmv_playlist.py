"""Find a Blu-ray's main feature from its MPLS playlists."""

from __future__ import annotations

import re
import struct
from collections.abc import Callable, Iterable
from pathlib import PurePosixPath

_DISC_STREAM_RE = re.compile(r"^(.*/BDMV)/STREAM/[^/]+\.m2ts$", re.IGNORECASE)


def playlist_clips(data: bytes) -> list[tuple[str, int]]:
    """Return the clips of an MPLS playlist as (clip id, duration in 45 kHz ticks).

    A clip played more than once counts once, so a looping menu playlist does
    not look longer than the movie. Raises ValueError if this isn't a playlist.
    """
    try:
        if data[:4] != b"MPLS":
            raise ValueError("not an MPLS playlist")
        (start,) = struct.unpack_from(">I", data, 8)
        (count,) = struct.unpack_from(">H", data, start + 6)
        offset = start + 10
        clips: dict[tuple[str, int, int], None] = {}
        for _ in range(count):
            (length,) = struct.unpack_from(">H", data, offset)
            clip_id = struct.unpack_from("5s", data, offset + 2)[0].decode("ascii")
            time_in, time_out = struct.unpack_from(">II", data, offset + 14)
            clips[(clip_id, time_in, time_out)] = None
            offset += 2 + length
    except (struct.error, UnicodeDecodeError) as exc:
        raise ValueError(f"damaged MPLS playlist: {exc}") from exc
    return [(clip_id, max(0, end - begin)) for clip_id, begin, end in clips]


def main_feature_clips(playlists: Iterable[bytes]) -> set[str]:
    """Return the clip ids of the longest playlist, or an empty set if none is readable."""
    best: list[tuple[str, int]] = []
    for data in playlists:
        try:
            clips = playlist_clips(data)
        except ValueError:
            continue
        if sum(ticks for _, ticks in clips) > sum(ticks for _, ticks in best):
            best = clips
    return {clip_id for clip_id, _ in best}


def resolve_main_feature(
    path: str,
    size: int,
    *,
    list_files: Callable[[str], Iterable[tuple[str, int]]],
    read_file: Callable[[str], bytes],
) -> tuple[str, int] | None:
    """Return the (path, size) of the video to probe, given the largest one found.

    On a disc, the largest stream can belong to a bonus feature, so only the
    clips of the longest playlist can speak for the movie. Returns None if no
    playlist identifies them. A video that isn't part of a disc is returned
    as it is.
    """
    match = _DISC_STREAM_RE.match(path)
    if match is None:
        return path, size
    disc = match.group(1)
    clips = main_feature_clips(
        read_file(entry)
        for entry, _ in list_files(f"{disc}/PLAYLIST/")
        if entry.lower().endswith(".mpls")
    )
    streams = [
        (entry, entry_size)
        for entry, entry_size in list_files(f"{disc}/STREAM/")
        if entry.lower().endswith(".m2ts") and PurePosixPath(entry).stem in clips
    ]
    return max(streams, key=lambda stream: stream[1], default=None)
