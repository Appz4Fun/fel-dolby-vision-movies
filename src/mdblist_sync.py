"""Mirror the merged FEL movie catalog to the existing static MDBList list."""

import argparse
from itertools import batched
import json
import os
from pathlib import Path
import re
import sys

import httpx

from artifacts import _sort_key
from models import release_from_dict

LIST_ID = 261876
ITEMS = f"/lists/{LIST_ID}/items"


# PR #113 withdrew 19 movies. Two have verified replacement discs, so
# leave both in place. Only this exact migration can exceed ten removals.
REVIEWED_REMOVALS = frozenset(
    {
        9453,
        9665,
        18501,
        75656,
        154207,
        157350,
        166424,
        193756,
        257088,
        262500,
        278924,
        292674,
        296524,
        324552,
        616747,
        696393,
        804150,
    }
)


class SyncError(Exception):
    """Safe diagnostic without authenticated request URLs or response bodies."""


def catalog_movies(path: Path) -> list[int]:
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
    movies = {
        row.tmdb_identity: int(row.tmdb_id) for row in sorted(rows, key=_sort_key)
    }
    if not movies:
        raise SyncError("Empty movie catalog")
    return list(movies.values())


def request(http: httpx.Client, method: str, path: str, **kwargs):
    response = http.request(method, path, **kwargs)
    if not response.is_success:
        raise SyncError(f"MDBList returned HTTP {response.status_code}")
    if method == "GET":
        return response.json()


def read_movies(http: httpx.Client) -> list[int]:
    owned = request(http, "GET", "/lists/user")
    if not isinstance(owned, list):
        raise SyncError("Invalid list metadata")
    targets = [entry for entry in owned if entry.get("id") == LIST_ID]
    if (
        len(targets) != 1
        or targets[0].get("user_name") != "xbmc4lyfe"
        or targets[0].get("slug") != "dolby-vision-7-fel"
        or targets[0].get("dynamic") is not False
        or type(targets[0].get("items")) is not int
    ):
        raise SyncError("Expected owned static list missing or changed")
    total = targets[0]["items"]
    params = {"sort": "usort", "limit": 1000}
    movies = {}
    cursors = set()
    while True:
        page = request(http, "GET", ITEMS, params=params)
        pagination = page["pagination"]
        if (
            pagination.get("total") != total
            or type(pagination.get("has_more")) is not bool
            or not isinstance(page.get("movies"), list)
            or any(page.get(key) != [] for key in ("shows", "seasons", "episodes"))
        ):
            raise SyncError("Unexpected content or inconsistent list totals")
        for item in page["movies"]:
            tmdb = item["ids"]["tmdb"]
            if (
                item.get("mediatype") != "movie"
                or type(tmdb) is not int
                or tmdb <= 0
                or tmdb in movies
            ):
                raise SyncError("Unexpected or duplicate movie")
            movies[tmdb] = None
        cursor = pagination.get("next_cursor")
        if not pagination["has_more"]:
            if cursor or len(movies) != total:
                raise SyncError("Incomplete list")
            return list(movies)
        if (
            not page["movies"]
            or len(movies) >= total
            or not cursor
            or cursor in cursors
        ):
            raise SyncError("Invalid pagination")
        cursors.add(cursor)
        params["cursor"] = cursor


def change_movies(
    http: httpx.Client, action: str, ids: list[int], expected: set[int]
) -> list[int]:
    for batch in batched(ids, 400):
        request(
            http,
            "POST",
            f"{ITEMS}/{action}",
            json={"movies": [{"tmdb": i} for i in batch]},
        )
    actual = read_movies(http)
    if set(actual) != expected:
        raise SyncError(f"Membership mismatch after {action}")
    return actual


def run_sync(http: httpx.Client, releases_path: Path, *, dry_run: bool) -> None:
    desired = catalog_movies(releases_path)
    current = read_movies(http)
    wanted, existing = set(desired), set(current)
    add = [i for i in desired if i not in existing]
    remove = [i for i in current if i not in wanted]
    print(
        f"MDBList movies={len(current)} target={len(desired)} add={len(add)} remove={len(remove)}"
    )
    reviewed = (
        len(existing) == 1327
        and not add
        and {76600, 14069} <= wanted
        and set(remove) == REVIEWED_REMOVALS
    )
    if len(remove) * 20 > len(current) or (len(remove) > 10 and not reviewed):
        raise SyncError("Refusing to remove more than 10 movies or 5% of the list")
    if dry_run:
        print(f"Order and membership match={current == desired}")
        return
    if add:
        current = change_movies(http, "add", add, existing | wanted)
    if remove:
        current = change_movies(http, "remove", remove, wanted)
    if current != desired:
        # Each batch moves to the front, so send the oldest batch first.
        for batch in reversed(list(batched(desired, 1000))):
            items = [{"mediatype": "movie", "ids": {"tmdb": i}} for i in batch]
            request(
                http,
                "POST",
                f"{ITEMS}/reorder",
                json={"items": items, "position": "top"},
            )
        if read_movies(http) != desired:
            raise SyncError("Final list order mismatch")
    print(f"MDBList verified movies={len(desired)} in catalog order")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--releases", type=Path, default=Path("data/releases.json"))
    args = parser.parse_args(argv)
    key = os.environ.get("MDBLIST_API_KEY")
    if not key:
        print("Missing MDBLIST_API_KEY", file=sys.stderr)
        return 1
    try:
        with httpx.Client(
            base_url="https://api.mdblist.com",
            params={"apikey": key},
            timeout=30,
            trust_env=False,
        ) as http:
            run_sync(http, args.releases, dry_run=args.dry_run)
    except SyncError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (
        httpx.HTTPError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
    ) as exc:
        # httpx exceptions may contain the API key in the query string.
        print(f"MDBList sync failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
