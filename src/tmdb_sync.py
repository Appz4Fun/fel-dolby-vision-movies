"""Mirror the merged movie catalog to the existing public TMDB v4 list."""

import argparse
from itertools import batched
import os
from pathlib import Path
import sys
import time

import httpx

from list_catalog import SyncError, catalog_movies

LIST_ID = 8744334
LIST_PATH = f"/4/list/{LIST_ID}"
LIST_NAME = "Dolby Vision Profile 7 FEL Blu-rays"
OWNER = "RainBoots"


def request(http: httpx.Client, method: str, **kwargs) -> dict:
    path = LIST_PATH if method == "GET" else LIST_PATH + "/items"
    for attempt in range(3):
        time.sleep(0.1)
        response = http.request(method, path, **kwargs)
        if response.is_success:
            return response.json()
        # Never replay a write whose outcome is uncertain.
        if (
            method != "GET"
            or attempt == 2
            or response.status_code not in (429, 502, 503, 504)
        ):
            raise SyncError(f"TMDB {method} returned HTTP {response.status_code}")
        delay = int(response.headers.get("Retry-After", 2**attempt))
        if not 0 <= delay <= 120:
            raise SyncError("TMDB requested a longer wait. Retry on the next run.")
        time.sleep(delay)


def movie_ids(items: list, *, write: bool = False) -> set[int]:
    ids = set()
    for item in items:
        movie = item["media_id" if write else "id"]
        if (
            item["media_type"] != "movie"
            or type(movie) is not int
            or movie <= 0
            or movie in ids
            or (write and item.get("success") is not True)
        ):
            raise SyncError("Unexpected, duplicate or unsuccessful TMDB movie")
        ids.add(movie)
    return ids


def read_movies(http: httpx.Client) -> set[int]:
    movies = set()
    page = 1
    expected = None
    while True:
        data = request(http, "GET", params={"page": page})
        if (
            data["id"] != LIST_ID
            or data["public"] is not True
            or data["name"] != LIST_NAME
            or data["created_by"]["username"] != OWNER
        ):
            raise SyncError("Expected public TMDB list or owner changed")
        pages, total = data["total_pages"], data["total_results"]
        if (
            any(
                type(data[key]) is not int
                for key in ("page", "total_pages", "total_results", "item_count")
            )
            or data["page"] != page
            or not page <= pages <= 500
            or total != data["item_count"]
            or total <= 0
            or (expected and expected != (pages, total))
            or not data["results"]
        ):
            raise SyncError("Inconsistent TMDB list pagination")
        expected = pages, total
        batch = movie_ids(data["results"])
        if movies & batch:
            raise SyncError("Repeated TMDB movie across pages")
        movies.update(batch)
        if page == pages:
            if len(movies) != total:
                raise SyncError("Incomplete TMDB list")
            return movies
        page += 1


def change_movies(
    http: httpx.Client, method: str, movies: list[int], expected: set[int]
) -> None:
    for batch in batched(movies, 20):
        items = [{"media_type": "movie", "media_id": movie} for movie in batch]
        result = request(http, method, json={"items": items})
        if result["success"] is not True or movie_ids(
            result["results"], write=True
        ) != set(batch):
            raise SyncError(f"TMDB did not confirm every {method} item")
    # A successful response can precede list visibility. Re-read without writing.
    for delay in (1, 5, 15):
        time.sleep(delay)
        if read_movies(http) == expected:
            return
    raise SyncError(f"TMDB membership mismatch after {method}")


def sync(http: httpx.Client, path: Path, *, dry_run: bool) -> None:
    desired = catalog_movies(path, apply_withheld=True)
    target = set(desired)
    current = read_movies(http)
    additions = [movie for movie in desired if movie not in current]
    stale = sorted(current - target)
    print(
        f"TMDB movies={len(current)} target={len(target)} add={len(additions)} remove={len(stale)}"
    )
    if len(stale) > 10 or 20 * len(stale) > len(current):
        raise SyncError("Refusing to remove more than 10 movies or 5% of the list")
    if dry_run:
        print("TMDB dry run. No changes made.")
        return
    if additions:
        change_movies(http, "POST", additions, current | target)
    if stale:
        change_movies(http, "DELETE", stale, target)
    print(f"TMDB verified movies={len(target)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--releases", type=Path, default=Path("data/releases.json"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    token = os.environ.get("TMDB_USER_ACCESS_TOKEN", "").strip()
    if not token or not token.isascii() or not token.isprintable() or " " in token:
        print(
            "Missing or invalid TMDB_USER_ACCESS_TOKEN. Run just tmdb-bootstrap.",
            file=sys.stderr,
        )
        return 1
    try:
        with httpx.Client(
            base_url="https://api.themoviedb.org",
            headers={"Authorization": f"Bearer {token}"},
            trust_env=False,
            timeout=30,
        ) as http:
            sync(http, args.releases, dry_run=args.dry_run)
    except SyncError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (
        httpx.HTTPError,
        OSError,
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        OverflowError,
    ) as exc:
        print(f"TMDB sync failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
