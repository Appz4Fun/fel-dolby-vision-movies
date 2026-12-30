from __future__ import annotations

import csv
from datetime import datetime, timezone
from io import StringIO
import re
from urllib.parse import parse_qs, urlparse

from models import FelEvidence, FelRelease
from normalize import normalize_title


TITLE_HEADERS = {"movie name", "title", "movie", "film"}
FEL_HEADERS = {"dv source", "dv", "dolby vision", "layer", "source"}
FEL_SOURCE_RE = re.compile(r"(?:(?:BD|P7|Profile 7)[ -])?FEL", re.IGNORECASE)
YEAR_RE = re.compile(
    r"^(?P<title>.+?)[\s.(_-]+(?P<year>(?:19|20)\d{2})\)?[.\s_-]*"
    r"(?=$|(?:NEW|US|UK|FRA|ITA|EUR|BD)\b)",
    re.IGNORECASE,
)
COLLECTION_TITLE_RE = re.compile(
    r"\b(?:collection|trilogy|duology|quadrilogy|tetralogy|saga|box\s*set|boxset)$",
    re.IGNORECASE,
)


def google_sheet_csv_url(url: str) -> str:
    parsed = urlparse(url)
    path_parts = [part for part in parsed.path.split("/") if part]
    try:
        spreadsheet_id = path_parts[path_parts.index("d") + 1]
    except (ValueError, IndexError) as exc:
        raise ValueError(f"not a Google Sheets URL: {url}") from exc
    gid = _gid_from_url(parsed)
    return (
        f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/"
        f"gviz/tq?tqx=out:csv&gid={gid}"
    )


def parse_google_sheet_releases(csv_text: str, source_url: str) -> list[FelRelease]:
    rows = list(csv.reader(StringIO(csv_text)))
    releases: list[FelRelease] = []
    title_index: int | None = None
    fel_index: int | None = None

    for row in rows:
        header_indexes = _header_indexes(row)
        if header_indexes is not None:
            title_index, fel_index = header_indexes
            continue
        if title_index is None or fel_index is None:
            continue
        if max(title_index, fel_index) >= len(row):
            continue
        raw_title = normalize_title(row[title_index])
        raw_fel_source = normalize_title(row[fel_index])
        if not raw_title or not FEL_SOURCE_RE.fullmatch(raw_fel_source):
            continue
        # Preserve the territory through title/year deduplication. A generic
        # US lookup must not resolve an explicitly German pressing.
        german = raw_title.upper().endswith(" GER")
        title, year = _split_title_year(raw_title[:-4] if german else raw_title)
        if not title:
            continue  # pragma: no cover - empty post-split title
        if is_collection_title(title):
            continue
        quote = f"{raw_title} | {raw_fel_source}"
        release = _build_sheet_release(title, year, quote, source_url)
        if german:
            release.movie_title += " GER"
            release.additional_characteristics["disc_country"] = "DE"
        releases.append(release)

    return releases


def parse_always_fel_sheet(csv_text: str, source_url: str) -> list[FelRelease]:
    """Parse a curated FEL sheet where every listed film is Profile 7 FEL.

    Unlike parse_google_sheet_releases this needs no DV/FEL column -- the
    sheet itself is the evidence -- so every titled row becomes a release.
    """
    rows = list(csv.reader(StringIO(csv_text)))
    releases: list[FelRelease] = []
    title_index: int | None = None
    for row in rows:
        if title_index is None:
            normalized = [_normalize_header(cell) for cell in row]
            title_index = _first_header_index(normalized, TITLE_HEADERS)
            continue
        if title_index >= len(row):
            continue  # pragma: no cover - short row guard
        raw_title = normalize_title(row[title_index])
        if not raw_title:
            continue  # pragma: no cover - blank title row
        title, year = _split_title_year(raw_title)
        if not title or is_collection_title(title):
            continue  # pragma: no cover - collection/box-set skip
        quote = " | ".join(
            normalize_title(cell) for cell in row if normalize_title(cell)
        )
        releases.append(
            FelRelease(
                movie_title=title,
                release_date=year,
                fel_evidence=FelEvidence(
                    source_url=source_url,
                    quote=quote[:500],
                    evidence_type="google-sheet-list",
                ),
                source_label="google-sheet",
                collected_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            )
        )
    return releases


def _gid_from_url(parsed_url) -> str:
    query_gid = parse_qs(parsed_url.query).get("gid")
    if query_gid and query_gid[0]:
        return query_gid[0]
    fragment_gid = parse_qs(parsed_url.fragment).get("gid")
    if fragment_gid and fragment_gid[0]:
        return fragment_gid[0]
    return "0"  # pragma: no cover - default gid when none in URL


def is_collection_title(title: str) -> bool:
    # TMDB canonicalizes the individual film "Fast And Furious 9" to this title.
    return title.casefold() != "f9: the fast saga" and bool(
        COLLECTION_TITLE_RE.search(title)
    )


def has_parallel_dv_tables(csv_text: str) -> bool:
    """A flat text extractor cannot safely associate adjacent tables' columns."""
    return any(
        sum(_normalize_header(cell) in FEL_HEADERS for cell in row) > 1
        for row in csv.reader(StringIO(csv_text))
    )


def _header_indexes(row: list[str]) -> tuple[int, int] | tuple[None, None] | None:
    # A movie name or a note mentioning DV must never redefine the columns.
    # Only pair a source with the first title in its own table.
    title_index = None
    for index, cell in enumerate(row):
        value = _normalize_header(cell)
        if value in TITLE_HEADERS or (
            value.startswith("list of movies ") and value.endswith(" title")
        ):
            if title_index is not None:
                # A new, ambiguous block also invalidates the previous layout.
                return None, None
            title_index = index
        elif title_index is not None and value in FEL_HEADERS:
            return title_index, index
    return None


def _first_header_index(values: list[str], accepted: set[str]) -> int | None:
    for index, value in enumerate(values):
        if _header_matches(value, accepted):
            return index
    return None


def _header_matches(value: str, accepted: set[str]) -> bool:
    if value in accepted:
        return True
    return any(re.search(rf"\b{re.escape(header)}\b", value) for header in accepted)


def _normalize_header(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().casefold())


def _split_title_year(value: str) -> tuple[str, str]:
    match = YEAR_RE.match(value)
    if not match:
        return _clean_sheet_title(value), "Unknown"
    return _clean_sheet_title(match.group("title")), match.group("year")


def _clean_sheet_title(value: str) -> str:
    title = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", value)
    return normalize_title(title).strip(" -_()")


def _build_sheet_release(
    title: str, year: str, quote: str, source_url: str
) -> FelRelease:
    return FelRelease(
        movie_title=title,
        media_type="tv" if title == "Stranger Things" else "movie",
        release_date=year,
        fel_evidence=FelEvidence(
            source_url=source_url,
            quote=quote[:500],
            evidence_type="google-sheet-row",
        ),
        source_label="google-sheet",
        collected_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
