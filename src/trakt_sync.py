"""Sync the FEL releases dataset across a Trakt list and its managed overflow lists."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, TypedDict

import httpx


PROTECTED_LIST_ID = 34854686
PROTECTED_SLUGS = {"dolby-vision-fel", "dolby-vision-fel-1"}
TRAKT_BASE_URL = "https://api.trakt.tv"
TRAKT_REDIRECT_URI = "urn:ietf:wg:oauth:2.0:oob"
TRAKT_API_VERSION = "2"

# Cap CI-blocking sleep when Trakt reports a long Retry-After. The actual
# rate-limit window for /oauth/token can be ~45 minutes, which is too long to
# block a workflow; we fail fast and let the next scheduled run retry.
MAX_RETRY_SLEEP_SECONDS = 10
DEFAULT_RETRY_SLEEP_SECONDS = 5
_RETRY_AFTER_BODY_RE = re.compile(r"wait\s+(\d+)\s+seconds", re.IGNORECASE)

# Trakt paginates list-item responses. We ask for the max allowed page size to
# minimize round-trips. The safety cap protects against a misbehaving server
# that never advances the page-count header.
LIST_FETCH_PAGE_LIMIT = 100
MAX_LIST_FETCH_PAGES = 100


class TraktError(RuntimeError):
    """Base class for Trakt sync errors."""


class TraktAuthError(TraktError):
    """OAuth refresh failed."""


class TraktRateLimitError(TraktError):
    """Trakt returned HTTP 429."""

    def __init__(self, message: str, retry_after_seconds: int | None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


def _parse_retry_after(response: httpx.Response) -> int | None:
    header = response.headers.get("Retry-After")
    if header and header.strip().isdigit():
        return int(header.strip())
    match = _RETRY_AFTER_BODY_RE.search(response.text or "")
    if match:
        return int(match.group(1))
    return None


def _rate_limit_error(response: httpx.Response, context: str) -> TraktRateLimitError:
    retry_after = _parse_retry_after(response)
    suffix = f" retry-after={retry_after}s" if retry_after is not None else ""
    return TraktRateLimitError(
        f"trakt {context} rate limit hit: {response.status_code} {response.text}"
        f"{suffix}",
        retry_after_seconds=retry_after,
    )


def _sleep_for_retry(response: httpx.Response) -> None:
    retry_after = _parse_retry_after(response)
    delay = retry_after if retry_after is not None else DEFAULT_RETRY_SLEEP_SECONDS
    time.sleep(float(min(delay, MAX_RETRY_SLEEP_SECONDS)))


@dataclass(frozen=True)
class TraktTokens:
    access_token: str
    refresh_token: str


def refresh_access_token(
    *,
    http: httpx.Client,
    client_id: str,
    client_secret: str,
    refresh_token: str,
) -> TraktTokens:
    response = http.post(
        "/oauth/token",
        json={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": TRAKT_REDIRECT_URI,
        },
    )
    if response.status_code == 429:
        # Wait window can be ~45 min — too long to block CI; fail fast and let
        # the next scheduled run retry.
        raise _rate_limit_error(response, "refresh")
    if response.status_code >= 400:
        raise TraktAuthError(
            f"trakt refresh failed: {response.status_code} {response.text}"
        )
    payload = response.json()
    return TraktTokens(
        access_token=payload["access_token"],
        refresh_token=payload["refresh_token"],
    )


def _auth_headers(access_token: str, client_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
        "trakt-api-version": TRAKT_API_VERSION,
        "trakt-api-key": client_id,
    }


def _parse_pagination_total_pages(response: httpx.Response) -> int | None:
    raw = response.headers.get("X-Pagination-Page-Count")
    if raw and raw.strip().isdigit():
        return int(raw.strip())
    return None


def _get_list_page(
    *,
    http: httpx.Client,
    path: str,
    headers: dict[str, str],
    page: int,
) -> httpx.Response:
    params = {"page": page, "limit": LIST_FETCH_PAGE_LIMIT}
    response = http.get(path, headers=headers, params=params)
    if response.status_code == 429:
        _sleep_for_retry(response)
        response = http.get(path, headers=headers, params=params)
        if response.status_code == 429:
            raise _rate_limit_error(response, f"GET {path} page {page}")
    if response.status_code >= 400:
        raise TraktError(
            f"trakt list fetch failed on page {page}: "
            f"{response.status_code} {response.text}"
        )
    return response


class _MovieIds:
    """Match Trakt IMDb aliases only through unique catalog movie TMDB IDs."""

    def __init__(self, releases: list[dict], desired: set[str]):
        self.desired = desired
        self.by_tmdb: dict[int, str] = {}
        self.by_imdb: dict[str, int] = {}
        for row in releases:
            imdb = row.get("imdb_id")
            raw = str(row.get("tmdb_id"))
            if (
                row.get("media_type", "movie") != "movie"
                or not isinstance(imdb, str)
                or imdb not in desired
                or not raw.isdecimal()
                or not int(raw)
            ):
                continue
            tmdb = int(raw)
            if (
                self.by_tmdb.setdefault(tmdb, imdb) != imdb
                or self.by_imdb.setdefault(imdb, tmdb) != tmdb
            ):
                raise TraktError("ambiguous movie IDs in catalog")

    def resolve(self, ids: dict) -> str | None:
        imdb = ids.get("imdb")
        match = self.by_tmdb.get(ids.get("tmdb"))
        if (match and imdb in self.desired and match != imdb) or (
            imdb in self.by_imdb
            and ids.get("tmdb") is not None
            and ids["tmdb"] != self.by_imdb[imdb]
        ):
            raise TraktError("ambiguous movie IDs on Trakt")
        return match or imdb

    def payload(self, imdb: str) -> dict:
        if imdb in self.by_imdb:
            return {"tmdb": self.by_imdb[imdb]}
        return {"imdb": imdb}


def fetch_list_imdb_ids(
    *,
    http: httpx.Client,
    user: str,
    slug: str,
    access_token: str,
    client_id: str,
    movie_ids: _MovieIds | None = None,
) -> set[str]:
    headers = _auth_headers(access_token, client_id)
    headers["Cache-Control"] = "no-cache"
    path = f"/users/{user}/lists/{slug}/items/movies"
    imdb_ids: set[str] = set()
    for page in range(1, MAX_LIST_FETCH_PAGES + 1):
        response = _get_list_page(http=http, path=path, headers=headers, page=page)
        items = response.json()
        for item in items:
            ids = item.get("movie", {}).get("ids", {})
            imdb = movie_ids.resolve(ids) if movie_ids else ids.get("imdb")
            if movie_ids and (
                not isinstance(imdb, str)
                or not _IMDB_ID_RE.fullmatch(imdb)
                or imdb in imdb_ids
            ):
                raise TraktError(f"unidentified or duplicate Trakt movie in {slug}")
            if imdb:
                imdb_ids.add(imdb)
        total_pages = _parse_pagination_total_pages(response)
        if total_pages is not None:
            if page >= total_pages:
                break
        else:
            # Trakt convention: a partial page means we're on the last page.
            # Defensive fallback when the page-count header is missing.
            if len(items) < LIST_FETCH_PAGE_LIMIT:
                break
    else:
        # Loop exhausted without natural termination — Trakt's pagination is
        # either misbehaving or the list is larger than we can safely fetch.
        # Fail closed rather than return an incomplete set (which would cause
        # the sync to re-POST "missing" entries forever).
        raise TraktError(
            f"trakt list fetch exceeded {MAX_LIST_FETCH_PAGES} pages "
            f"({len(imdb_ids)} items collected) without pagination terminating"
        )
    count = response.headers.get("X-Pagination-Item-Count")
    if movie_ids and count is not None and count != str(len(imdb_ids)):
        raise TraktError(f"incomplete Trakt movie inventory for {slug}")
    return imdb_ids


_IMDB_ID_RE = re.compile(r"^tt\d+$")

# TV season rows carry the *series* IMDb id (a show id). This sync mirrors
# the catalog through Trakt's movie-only endpoints, so posting a show id
# under "movies" can never match: Trakt reports it not-found and the diff
# would re-add it on every scheduled run forever. TV rows are identified by
# the media_type field the catalog persists for every row (legacy rows
# without the field predate TV support and are movies).


def extract_imdb_ids(releases: Iterable[dict]) -> tuple[list[str], list[str]]:
    valid: list[str] = []
    skipped: list[str] = []
    for release in releases:
        imdb_id = release.get("imdb_id")
        is_tv = release.get("media_type") == "tv"
        if not is_tv and isinstance(imdb_id, str) and _IMDB_ID_RE.match(imdb_id):
            valid.append(imdb_id)
        else:
            skipped.append(str(release.get("movie_title", "<unknown>")))
    return valid, skipped


def compute_diff(
    *, current: set[str], desired: set[str]
) -> tuple[list[str], list[str]]:
    to_add = sorted(desired - current)
    to_remove = sorted(current - desired)
    return to_add, to_remove


BATCH_SIZE = 500


def _batched(seq: list[str], size: int) -> Iterable[list[str]]:
    for start in range(0, len(seq), size):
        yield seq[start : start + size]


def _post_movies(
    *,
    http: httpx.Client,
    path: str,
    access_token: str,
    client_id: str,
    imdb_ids: list[str],
    movie_ids: _MovieIds | None = None,
) -> None:
    if not imdb_ids:
        return
    headers = _auth_headers(access_token, client_id)
    for i, batch in enumerate(_batched(imdb_ids, BATCH_SIZE), start=1):
        body = {
            "movies": [
                {"ids": movie_ids.payload(imdb) if movie_ids else {"imdb": imdb}}
                for imdb in batch
            ]
        }
        response = http.post(path, headers=headers, json=body)
        if response.status_code == 429:
            _sleep_for_retry(response)
            response = http.post(path, headers=headers, json=body)
            if response.status_code == 429:
                raise _rate_limit_error(response, f"POST {path} batch {i}")
        if response.status_code >= 400:
            raise TraktError(
                f"trakt {path} failed on batch {i}: {response.status_code} {response.text}"
            )


def add_items(
    *,
    http: httpx.Client,
    user: str,
    slug: str,
    access_token: str,
    client_id: str,
    imdb_ids: list[str],
    movie_ids: _MovieIds | None = None,
) -> None:
    _post_movies(
        http=http,
        path=f"/users/{user}/lists/{slug}/items",
        access_token=access_token,
        client_id=client_id,
        imdb_ids=imdb_ids,
        movie_ids=movie_ids,
    )


def remove_items(
    *,
    http: httpx.Client,
    user: str,
    slug: str,
    access_token: str,
    client_id: str,
    imdb_ids: list[str],
    movie_ids: _MovieIds | None = None,
) -> None:
    _post_movies(
        http=http,
        path=f"/users/{user}/lists/{slug}/items/remove",
        access_token=access_token,
        client_id=client_id,
        imdb_ids=imdb_ids,
        movie_ids=movie_ids,
    )


@dataclass(frozen=True)
class SyncSummary:
    added: int
    removed: int
    unchanged: int
    skipped: list[str]
    rotated_refresh_token: str


@dataclass
class _Part:
    number: int
    slug: str
    current: set[str]
    additions: list[str]
    removals: list[str]


class _ListAPI(TypedDict):
    movie_ids: _MovieIds
    http: httpx.Client
    user: str
    access_token: str
    client_id: str


def _account_lists(
    http: httpx.Client, headers: dict[str, str], user: str
) -> tuple[int, int, list[dict]]:
    settings = http.get("/users/settings", headers=headers)
    if not settings.is_success:
        raise TraktError(f"cannot read Trakt account limits ({settings.status_code})")
    limits = settings.json().get("limits", {}).get("list", {})
    capacity, maximum = limits.get("item_count"), limits.get("count")
    if any(type(value) is not int or value <= 0 for value in (capacity, maximum)):
        raise TraktError("missing or invalid Trakt list limits")
    lists = []
    for page in range(1, MAX_LIST_FETCH_PAGES + 1):
        response = _get_list_page(
            http=http, path=f"/users/{user}/lists", headers=headers, page=page
        )
        rows = response.json()
        lists.extend(rows)
        pages = _parse_pagination_total_pages(response)
        if (pages is not None and page >= pages) or (
            pages is None and len(rows) < LIST_FETCH_PAGE_LIMIT
        ):
            slugs = [row["ids"].get("slug") for row in lists]
            if not all(slugs) or len(set(slugs)) != len(slugs):
                raise TraktError("ambiguous Trakt list inventory")
            return capacity, maximum, lists
    raise TraktError("incomplete Trakt list inventory")


def _quarantined_movies(path: Path) -> list[dict]:
    """Only whole movies under quarantine can authorize a Part 1 removal."""
    if not path.exists():
        return []
    movies = []
    for key, entry in json.loads(path.read_text())["quarantined"].items():
        if not key.startswith("movie/"):
            continue
        row = entry["release"]
        tmdb = str(row.get("tmdb_id"))
        if (
            row.get("media_type", "movie") != "movie"
            or not tmdb.isdecimal()
            or not int(tmdb)
            or key != f"movie/{tmdb}"
            or not _IMDB_ID_RE.fullmatch(str(row.get("imdb_id")))
        ):
            raise TraktError(f"invalid quarantine identity for {key}")
        movies.append(row)
    return movies


def _plan_parts(
    lists: list[dict],
    slug: str,
    second_slug: str | None,
    desired: set[str],
    quarantined: set[str],
    capacity: int,
    maximum: int,
    api: _ListAPI,
) -> tuple[list[_Part], str, str]:
    # Explicit slugs and exact managed descriptions are the only ownership signals.
    marker = f"Managed FEL catalog overflow for {slug}, part "
    primary = [row for row in lists if row["ids"]["slug"] == slug]
    if len(primary) != 1 or primary[0].get("privacy") not in (
        "private",
        "friends",
        "public",
        "link",
    ):
        raise TraktError("cannot identify primary Trakt list and visibility")
    privacy = primary[0]["privacy"]
    managed = {1: primary[0]}
    if second_slug is not None:
        second = next((row for row in lists if row["ids"]["slug"] == second_slug), None)
        if (
            not second
            or second_slug == slug
            or (
                privacy != "public"
                and second.get("privacy") not in {"private", privacy}
            )
        ):
            raise TraktError("cannot identify a distinct, compatible second Trakt list")
        managed[2] = second
    for row in lists:
        match = re.fullmatch(
            re.escape(marker) + r"([0-9]+)", row.get("description") or ""
        )
        if not match:
            continue
        number = int(match[1])
        if number == 2 and row["ids"]["slug"] == second_slug:
            continue
        if (
            number < 2
            or number in managed
            or row["privacy"] != privacy
            or row in managed.values()
        ):
            raise TraktError("ambiguous Trakt overflow list or visibility mismatch")
        managed[number] = row

    paired = second_slug is not None
    if paired and len(managed) != 2:
        raise TraktError("configured Trakt pair has additional managed lists")
    if primary[0]["ids"].get("trakt") == PROTECTED_LIST_ID and not paired:
        raise TraktError("protected primary requires a configured second Trakt list")
    if slug in PROTECTED_SLUGS and primary[0]["ids"].get("trakt") != PROTECTED_LIST_ID:
        raise TraktError("unexpected Trakt primary list ID")
    missing = set(desired)
    parts = []
    for number, row in sorted(managed.items()):
        key = row["ids"]["slug"]
        if number != 1 and (
            key in PROTECTED_SLUGS or row["ids"].get("trakt") == PROTECTED_LIST_ID
        ):
            raise TraktError("protected Trakt list configured as overflow")
        current = fetch_list_imdb_ids(slug=key, **api)
        if row.get("item_count", len(current)) != len(current):
            raise TraktError(f"incomplete Trakt movie inventory for part {number}")
        # Keep the first copy of any duplicate. A missing catalog row alone
        # cannot authorize deleting a movie from the grandfathered list.
        removals = current - missing
        if paired and number == 1:
            unknown = removals - quarantined
            if unknown:
                raise TraktError(
                    f"unexplained Trakt Part 1 movies: {sorted(unknown)[:5]}"
                )
            if removals and any(r.get("item_count") is None for r in managed.values()):
                raise TraktError("missing Trakt list counts before Part 1 removal")
        parts.append(_Part(number, key, current, [], sorted(removals)))
        missing -= current

    existing = len(parts)
    unassigned = sorted(missing)
    for part in parts[1:] if paired else parts:
        space = max(0, capacity - len(part.current))
        part.additions = unassigned[:space]
        del unassigned[:space]
    if paired and unassigned:
        raise TraktError(f"Trakt Part 2 lacks space for {len(unassigned)} movies")
    for batch in _batched(unassigned, capacity):
        parts.append(_Part(parts[-1].number + 1 if parts else 2, "", set(), batch, []))
    extra = len(parts) - existing
    if extra and len(lists) + extra > maximum:
        raise TraktError(
            f"need {extra} more Trakt lists, account allows {maximum} total"
        )
    return parts, marker, privacy


def _verify_part(part: _Part, api: _ListAPI, *, after_removals: bool) -> set[str]:
    # Trakt may serve pre-write pages briefly, or accept a batch but leave
    # movies in not_found. Retry only the reads and require an exact match.
    expected = part.current | set(part.additions)
    if after_removals:
        expected.difference_update(part.removals)
    # Part 2 can serve old membership for over a minute after successful
    # additions. Allow five minutes total without replaying POST.
    for delay in (0, 3, 12, 45, 90, 150):
        if delay:
            time.sleep(delay)
        observed = fetch_list_imdb_ids(slug=part.slug, **api)
        if observed == expected:
            return observed
    phase = "removals" if after_removals else "additions"
    raise TraktError(
        f"Trakt part {part.number} verification failed after {phase} "
        f"({len(expected - observed)} missing, {len(observed - expected)} unexpected). "
        f"Missing additions: {sorted(set(part.additions) - observed)[:5]}"
    )


def _apply_parts(
    parts: list[_Part],
    marker: str,
    privacy: str,
    slug: str,
    api: _ListAPI,
    desired: set[str],
) -> None:
    for part in parts:
        if not part.slug:
            response = api["http"].post(
                f"/users/{api['user']}/lists",
                headers=_auth_headers(api["access_token"], api["client_id"]),
                json={
                    "name": f"{slug} (Part {part.number})",
                    "description": f"{marker}{part.number}",
                    "privacy": privacy,
                },
            )
            if response.status_code != 201 or response.json().get("privacy") != privacy:
                raise TraktError(
                    f"could not create Trakt part {part.number} ({response.status_code})"
                )
            part.slug = response.json()["ids"]["slug"]
        if part.additions:
            add_items(slug=part.slug, imdb_ids=part.additions, **api)
            _verify_part(part, api, after_removals=False)
    # Finish and verify overflow changes before touching the primary.
    for part in reversed(parts):
        if part.removals:
            remove_items(slug=part.slug, imdb_ids=part.removals, **api)
            if part.number != 1 and parts[0].removals:
                _verify_part(part, api, after_removals=True)

    # Re-read even unchanged parts after the last write, including no-op runs.
    seen: set[str] = set()
    for part in parts:
        actual = _verify_part(part, api, after_removals=True)
        if seen & actual:
            raise TraktError("duplicate Trakt movies across lists")
        seen.update(actual)
        print(
            f"Trakt list {part.slug} movies={len(actual)} removed={len(part.removals)}"
        )
    if seen != desired:
        raise TraktError("combined Trakt membership differs from the FEL catalog")
    print(
        f"Trakt verified movies={len(seen)} lists={len(parts)} missing=0 extra=0 duplicates=0"
    )


def run_sync(
    *,
    http: httpx.Client,
    client_id: str,
    client_secret: str,
    refresh_token: str,
    user: str,
    slug: str,
    releases_path: Path,
    refresh_token_out: Path | None,
    dry_run: bool,
    allow_empty: bool,
    second_slug: str | None = None,
) -> SyncSummary:
    releases = json.loads(releases_path.read_text())
    desired_ids, skipped = extract_imdb_ids(releases)
    if not desired_ids and not allow_empty:
        raise TraktError(
            "refusing to sync an empty desired set; "
            "pass --allow-empty to wipe the trakt list"
        )

    desired = set(desired_ids)
    if slug in PROTECTED_SLUGS and second_slug is None:
        second_slug = "dolby-vision-fel-2"
    holds = []
    if second_slug is not None:
        if any(
            row.get("media_type", "movie") != "tv"
            and (
                row.get("media_type", "movie") != "movie"
                or not _IMDB_ID_RE.fullmatch(str(row.get("imdb_id")))
            )
            for row in releases
        ):
            raise TraktError("invalid movie identity in paired Trakt catalog")
        holds = _quarantined_movies(releases_path.with_name("withheld.json"))
    quarantined = {row["imdb_id"] for row in holds}
    if desired & quarantined:
        raise TraktError("quarantined movie still present in FEL catalog")
    movie_ids = _MovieIds(releases + holds, desired | quarantined)
    tokens = refresh_access_token(
        http=http,
        client_id=client_id,
        client_secret=client_secret,
        refresh_token=refresh_token,
    )

    if refresh_token_out is not None:
        refresh_token_out.write_text(tokens.refresh_token)

    api = _ListAPI(
        movie_ids=movie_ids,
        http=http,
        user=user,
        access_token=tokens.access_token,
        client_id=client_id,
    )
    capacity, maximum, lists = _account_lists(
        http, _auth_headers(tokens.access_token, client_id), user
    )
    capacity = min(capacity, 1000)
    parts, marker, privacy = _plan_parts(
        lists, slug, second_slug, desired, quarantined, capacity, maximum, api
    )
    added = sum(len(part.additions) for part in parts)
    print(f"Trakt plan movies={len(desired)} per_list={capacity} lists={len(parts)}")
    if not dry_run:
        _apply_parts(parts, marker, privacy, slug, api, desired)
    return SyncSummary(
        added=added,
        removed=sum(len(part.removals) for part in parts),
        unchanged=len(desired) - added,
        skipped=skipped,
        rotated_refresh_token=tokens.refresh_token,
    )
