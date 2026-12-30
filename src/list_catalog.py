"""Validate confirmed movie identities before syncing external lists."""

import json
from pathlib import Path
import re

from artifacts import _catalog_inputs, _sort_key
from models import release_from_dict


class SyncError(Exception):
    """Safe diagnostic without authenticated request URLs or response bodies."""


def catalog_movies(path: Path, *, apply_withheld: bool = False) -> list[int]:
    # Validate before the general loader applies permissive legacy defaults.
    rows = []
    for data in json.loads(path.read_text(encoding="utf-8")):
        media_type = data.get("media_type", "movie")
        if media_type == "tv":
            continue
        if (
            media_type != "movie"
            or data.get("fel_confirmed") is not True
            or not re.fullmatch(r"[1-9][0-9]*", str(data.get("tmdb_id")))
        ):
            raise SyncError("Invalid movie in catalog")
        rows.append(release_from_dict(data))
    if apply_withheld:
        rows, _ = _catalog_inputs(rows, [])
    movies = {
        row.tmdb_identity: int(row.tmdb_id) for row in sorted(rows, key=_sort_key)
    }
    if not movies:
        raise SyncError("Empty movie catalog")
    return list(movies.values())
