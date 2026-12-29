"""Fill gaps on new release rows only. Never create releases or change evidence."""

import json
import os
import sys
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path

import httpx
from crw import CrwError

from bluray import disc_get, BlurayDetails, DISC, _raise_if_blocked, verified_disc
from credits import Sources, known
from enrich import download_poster, fetch_tmdb_details
from fetcher import DomainRateLimiter
from merge import season_identity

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


def verify(client, url, row, sources=None):
    if sources:

        def load():
            result = _verify_disc(client, url, row, sources)
            return asdict(result) if result else None

        record = sources.cached(
            (
                "disc",
                url,
                row["movie_title"],
                row["release_date"][:4],
                row["source_url"],
            ),
            load,
            ["distributor", "bluray_release_date", "url"],
        )
        return BlurayDetails(**record) if record else None
    return _verify_disc(client, url, row, sources)


def _verify_disc(client, url, row, sources):
    page = (
        disc_get(client, url, sources=sources)
        if os.getenv("FEL_DISC_CACHE")
        else client.get(url)
    ).raise_for_status()
    _raise_if_blocked(page.text)
    disc = verified_disc(page.content, url, row["movie_title"], row["release_date"][:4])
    return disc if disc and disc.matches_country(row["source_url"]) else None


def identity(row):
    media = row.get("media_type") or "movie"
    mid = str(row.get("tmdb_id") or "")
    title = row["movie_title"]
    season = (season_identity(title) or title) if media == "tv" else None
    key = mid if mid.isdecimal() else row.get("imdb_id") or (title, row["release_date"])
    return media, key, season


def recover(client, rows, base, poster_dir, tmdb, opus, *, sources=None):
    existing = {identity(r) for r in base}
    additions = []
    for row in rows:
        if identity(row) in existing:
            continue
        additions.append(row)
        evidence = row["fel_evidence"]
        if (
            evidence["evidence_type"] == "maintainer-attestation"
            or "hybrid" in evidence.get("quote", "").lower()
        ):
            continue
        mid = str(row.get("tmdb_id") or "")
        media = row.get("media_type") or "movie"
        tv = media == "tv"
        needs_studio = not known(row.get("film_studio"))
        needs_company = not known(row.get("production_company"))
        if sources and needs_studio and media == "movie":
            try:
                name = sources.movie_studio(client, row)
                if known(name):
                    row["film_studio"] = name
            except (
                httpx.HTTPError,
                CrwError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
            ):
                print("Film distributor unavailable")
        if (
            tmdb
            and mid.isdecimal()
            and (needs_company or (tv and needs_studio) or not row["poster_path"])
        ):
            try:

                def load_details():
                    return fetch_tmdb_details(client, tmdb, mid, media)

                required = (
                    ["production_company", "network"] if tv else ["production_company"]
                )
                details = (
                    sources.cached(("tmdb", media, mid), load_details, required)
                    if sources
                    else load_details()
                )
                if needs_company and known(details["production_company"]):
                    row["production_company"] = details["production_company"]
                if tv and needs_studio and known(details["network"]):
                    row["film_studio"] = details["network"]
                dest = poster_dir / (f"tv-{mid}.jpg" if tv else f"{mid}.jpg")
                if not row["poster_path"] and details["poster_path"]:
                    download_poster(client, details["poster_path"], dest)
                    if dest.is_file():
                        row["poster_path"] = str(dest)
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                print("TMDB metadata unavailable")
        url, date = row["bluray_url"], row["bluray_release_date"]
        if (url and date and known(row.get("studio"))) or (
            url and not DISC.fullmatch(url)
        ):
            continue
        try:
            title = row["movie_title"]
            urls = [url] if url else lookup(client, title + " 4K")
            if not url and not any("-4K-Blu-ray/" in u for u in urls):
                urls = list(dict.fromkeys(urls + lookup(client, title)))
            if not urls and opus and sources is None:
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
                if (d := verify(client, u, row, sources))
                and (not date or d.bluray_release_date == date)
            ]
            if len(matches) == 1:
                disc = matches[0]
                row["bluray_url"] = disc.url
                row["bluray_release_date"] = disc.bluray_release_date
                if not known(row.get("studio")) and known(disc.distributor):
                    row["studio"] = disc.distributor
        except (
            httpx.HTTPError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
        ):
            print("Disc metadata unavailable")

    return additions


def require_complete(additions):
    missing = []
    for row in additions:
        gaps = [
            label
            for field, label in (
                ("film_studio", "Studio"),
                ("studio", "Disc distributor"),
                ("production_company", "Production company"),
            )
            if not known(row.get(field))
        ]
        if gaps:
            missing.append((row["movie_title"], gaps))
    print(
        f"Complete credits for {len(additions) - len(missing)}/{len(additions)} new releases"
    )
    if missing:
        for title, gaps in missing:
            print("Missing credits", json.dumps(title), ", ".join(gaps))
        raise SystemExit("Incomplete release credits. Refresh PR update stopped.")


def main(base, *, require_credits=False):
    path = Path("data/releases.json")
    rows = json.loads(path.read_text())
    limiter = DomainRateLimiter()
    cache = Path(os.getenv("FEL_CREDIT_CACHE", "~/.cache/fel-credits-v1")).expanduser()
    with (
        Sources(cache) if require_credits else nullcontext() as sources,
        httpx.Client(
            timeout=12,
            event_hooks={"request": [lambda request: limiter.wait(str(request.url))]},
        ) as client,
    ):
        additions = recover(
            client,
            rows,
            json.loads(Path(base).read_text()),
            Path("data/posters"),
            os.getenv("TMDB_API_KEY"),
            None if require_credits else os.getenv("ANTHROPIC_API_KEY"),
            sources=sources,
        )
    if require_credits:
        require_complete(additions)
    path.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], require_credits="--require-credits" in sys.argv[2:])
