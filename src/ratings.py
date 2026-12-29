"""Refresh a public, score-only OMDb snapshot for the FEL catalog."""

from __future__ import annotations

from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import time

from models import FelRelease, release_from_dict

SCALES = {"imdb": 10, "tomatoes": 100, "metacritic": 100}
OMDB_TYPES = {"movie": "movie", "tv": "series"}


class RatingsError(Exception):
    """Only fixed diagnostics are safe to log. Request URLs contain the key."""


class QuotaReached(Exception):
    pass


def eligible(release: FelRelease) -> bool:
    return (
        release.fel_confirmed
        and release.media_type in OMDB_TYPES
        and bool(re.fullmatch(r"tt[0-9]{7,10}", release.imdb_id or ""))
    )


def read_cache(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def scores(release: FelRelease, cache: dict) -> dict:
    entry = cache.get(release.imdb_id, {})
    if not eligible(release) or entry.get("media_type") != release.media_type:
        return {}
    return {
        key: value
        for key, maximum in SCALES.items()
        if type(value := entry.get(key)) in (int, float) and 0 <= value <= maximum
    }


def parse_scores(payload: dict, release: FelRelease) -> dict:
    if (
        payload.get("imdbID") != release.imdb_id
        or payload.get("Type") != OMDB_TYPES[release.media_type]
    ):
        raise RatingsError("OMDb returned a different identity or media type")
    entries = payload.get("Ratings") or []
    if not isinstance(entries, list):
        raise RatingsError("Invalid OMDb ratings")
    ratings = {
        str(item.get("Source")): item.get("Value")
        for item in entries
        if isinstance(item, dict)
    }
    result = {}
    for key, field, source, suffix in (
        ("imdb", "imdbRating", "Internet Movie Database", "/10"),
        ("tomatoes", None, "Rotten Tomatoes", "%"),
        ("metacritic", "Metascore", "Metacritic", "/100"),
    ):
        raw = str(payload.get(field, ""))
        number = r"[0-9]{1,3}(?:\.[0-9])?" if key == "imdb" else r"[0-9]{1,3}"
        if not re.fullmatch(number, raw):
            match = re.fullmatch(f"({number}){suffix}", str(ratings.get(source)))
            if not match:
                continue
            raw = match[1]
        value = float(raw) if key == "imdb" else int(raw)
        if value <= SCALES[key]:
            result[key] = value
    return result


def lookup(client, release: FelRelease) -> dict:
    import httpx

    for attempt in range(3):
        try:
            with client.stream("GET", "/", params={"i": release.imdb_id}) as response:
                if response.status_code == 429:
                    raise QuotaReached
                if response.status_code >= 500:
                    response.raise_for_status()
                body = bytearray()
                for chunk in response.iter_bytes(65536):
                    body.extend(chunk)
                    if len(body) > 262144:
                        raise RatingsError("Oversized OMDb response")
                payload = json.loads(body)
            if not isinstance(payload, dict):
                raise RatingsError("Invalid OMDb response")
            error = payload.get("Error")
            if error == "Request limit reached!":
                raise QuotaReached
            if response.is_success and error in (
                "Movie not found!",
                "Incorrect IMDb ID.",
            ):
                return {}
            if not response.is_success or payload.get("Response") != "True":
                raise RatingsError(
                    f"OMDb rejected request (HTTP {response.status_code})"
                )
            return parse_scores(payload, release)
        except (httpx.HTTPError, ValueError):
            if attempt == 2:
                raise RatingsError(
                    "OMDb unavailable or returned invalid JSON"
                ) from None
            time.sleep(2**attempt)


def refresh(client, releases: list[FelRelease], path: Path, today: date) -> None:
    old = read_cache(path)
    titles = {r.imdb_id: r for r in releases if eligible(r)}
    cache = {
        key: old[key]
        for key, row in titles.items()
        if old.get(key, {}).get("media_type") == row.media_type
    }
    cutoff = (today - timedelta(days=30)).isoformat()
    pending = sorted(
        (key for key in titles if cache.get(key, {}).get("checked", "") <= cutoff),
        key=lambda key: cache.get(key, {}).get("checked", ""),
    )
    count = 0
    try:
        for key in pending:
            row = titles[key]
            time.sleep(0.2)
            result = lookup(client, row)
            cache[key] = {
                "media_type": row.media_type,
                "checked": today.isoformat(),
                **result,
            }
            count += 1
    except QuotaReached:
        print("OMDb quota reached. Resume with this snapshot after reset.")
    finally:
        path.write_text(
            json.dumps(cache, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(
            f"OMDb checked {count}, pending {len(pending) - count}, cached {len(cache)}"
        )
        for name in SCALES:
            print(f"{name}: {sum(name in item for item in cache.values())} titles")
    if pending and not count:
        raise RatingsError("OMDb quota exhausted before the first lookup")


def main(root: Path = Path("data")) -> int:
    import httpx

    key = os.getenv("OMDB_API_KEY", "").strip()
    if not key:
        print("Missing OMDB_API_KEY")
        return 1
    catalog = json.loads((root / "releases.json").read_text(encoding="utf-8"))
    try:
        with httpx.Client(
            base_url="https://www.omdbapi.com", params={"apikey": key}, timeout=15
        ) as client:
            refresh(
                client,
                [release_from_dict(r) for r in catalog],
                root / "ratings.json",
                date.today(),
            )
    except RatingsError as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
