"""Find a Blu-ray's main feature from its MPLS playlists."""

from __future__ import annotations

import struct
from collections.abc import Iterable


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
