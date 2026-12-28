"""Fill gaps on new movie rows only. Never create releases or change evidence."""

import json
import os
import sys
from pathlib import Path

import httpx

from bluray import DISC, _raise_if_blocked, verified_disc
from fetcher import DomainRateLimiter
from enrich import download_poster, fetch_tmdb_details

SEARCH = "https://www.blu-ray.com/search/quicksearch.php"


def alternate(client, key, title, year):
    # Only a search hint. Never accept model-generated metadata or URLs.
    reply = (
        client.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
            json={
                "model": "claude-opus-5-6",
                "max_tokens": 64,
                "system": "Return just one alternate title for a Blu-ray search, or NONE if uncertain.",
                "messages": [{"role": "user", "content": json.dumps([title, year])}],
            },
        )
        .raise_for_status()
        .json()
    )
    return reply["content"][0]["text"].strip()


def lookup(client, term):
    response = client.post(
        SEARCH,
        data={
            "section": "bluraymovies",
            "userid": "-1",
            "country": "all",
            "keyword": term,
        },
    ).raise_for_status()
    _raise_if_blocked(response.text)
    # A quicksearch with a 4K suffix may return an empty 200. Retry the
    # plain title, but never treat an empty plain search as a valid result.
    if not response.text.strip() and term.endswith(" 4K"):
        return []
    if "var urls" not in response.text and not DISC.search(response.text):
        raise ValueError("No search response")
    return list(dict.fromkeys(DISC.findall(response.text)))


def verify(client, url, row):
    page = client.get(url).raise_for_status()
    _raise_if_blocked(page.text)
    disc = verified_disc(page.content, url, row["movie_title"], row["release_date"][:4])
    return disc if disc and disc.matches_country(row["source_url"]) else None


def recover(client, rows, base, poster_dir, tmdb, opus):
    existing = {
        str(r["tmdb_id"]) for r in base if r.get("media_type", "movie") == "movie"
    }
    for row in rows:
        mid = str(row.get("tmdb_id", ""))
        if (
            not mid.isdecimal()
            or mid in existing
            or row.get("media_type", "movie") != "movie"
            or row["fel_evidence"]["evidence_type"] == "maintainer-attestation"
            or "hybrid" in row["fel_evidence"]["quote"].lower()
        ):
            continue
        unknown = row.get("production_company", "") in ("", "Unknown")
        if tmdb and (unknown or not row["poster_path"]):
            try:
                details = fetch_tmdb_details(client, tmdb, mid)
                if unknown and details["production_company"]:
                    row["production_company"] = details["production_company"]
                dest = poster_dir / f"{mid}.jpg"
                if not row["poster_path"] and details["poster_path"]:
                    download_poster(client, details["poster_path"], dest)
                    if dest.is_file():
                        row["poster_path"] = str(dest)
            except httpx.HTTPError:
                print("TMDB metadata unavailable")
        url, date = row["bluray_url"], row["bluray_release_date"]
        if (url and date and row["studio"] not in ("", "Unknown")) or (
            url and not DISC.fullmatch(url)
        ):
            continue
        try:
            title = row["movie_title"]
            urls = [url] if url else lookup(client, title + " 4K")
            if not url and not any("-4K-Blu-ray/" in u for u in urls):
                urls = list(dict.fromkeys(urls + lookup(client, title)))
            if not urls and opus:
                key, opus = opus, ""
                hint = alternate(client, key, title, row["release_date"][:4])
                if (
                    hint
                    and hint.upper() != "NONE"
                    and hint.casefold() != title.casefold()
                ):
                    urls = lookup(client, hint[:100] + " 4K")
            # The all-country response can mix a single UHD into a full
            # page of ordinary discs. Never sample a subset for uniqueness.
            if len(urls) > 10 or sum("-4K-Blu-ray/" in u for u in urls) > 6:
                continue
            matches = [
                d
                for u in urls
                if (d := verify(client, u, row))
                and (not date or d.bluray_release_date == date)
            ]
            if len(matches) == 1:
                disc = matches[0]
                row["bluray_url"] = disc.url
                row["bluray_release_date"] = disc.bluray_release_date
                row["studio"] = disc.distributor or row["studio"]
        except (
            httpx.HTTPError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
        ):
            print("Disc metadata unavailable")


def main(base):
    path = Path("data/releases.json")
    rows = json.loads(path.read_text())
    limiter = DomainRateLimiter()
    with httpx.Client(
        timeout=12,
        event_hooks={"request": [lambda request: limiter.wait(str(request.url))]},
    ) as client:
        recover(
            client,
            rows,
            json.loads(Path(base).read_text()),
            Path("data/posters"),
            os.getenv("TMDB_API_KEY"),
            os.getenv("ANTHROPIC_API_KEY"),
        )
    path.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
