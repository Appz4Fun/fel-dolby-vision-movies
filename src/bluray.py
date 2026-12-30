from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import os
from contextlib import ExitStack
from credits import Sources
from crw import CrwError
import html
import json
from pathlib import Path
import re
import time
from typing import Protocol
import urllib.parse

import httpx
from bs4 import BeautifulSoup

from enrich import _get_with_retry
from merge import canonical_title_key

_FREQ_RE = re.compile(r"\s*\([^)]*\)")
_ABBREVIATIONS = (
    ("Dolby Digital Plus", "DD+"),
    ("Dolby Digital", "DD"),
    ("DTS-HD Master Audio", "DTS-HD MA"),
    ("DTS-HD High-Resolution Audio", "DTS-HD HRA"),
)
# An audio line is a real track only when its format starts with one of these.
KNOWN_CODECS = (
    "Dolby Atmos",
    "Dolby TrueHD",
    "Dolby Digital Plus",
    "Dolby Digital",
    "DTS:X",
    "DTS-HD Master Audio",
    "DTS-HD High-Resolution Audio",
    "DTS",
    "LPCM",
    "PCM",
)
KNOWN_HDR = ("Dolby Vision", "HDR10+", "HDR10", "HLG")
# Blu-ray.com audio blocks sometimes carry prose lines ("Note: Atmos is French
# only", "Music: ...") that split into a fake "language: codec" pair. The codec
# filter alone lets them through when the remainder starts with a real codec, so
# reject these label words on the language side.
_NON_LANGUAGE_LABELS = frozenset(
    {"note", "notes", "comment", "comments", "subtitle", "subtitles", "music"}
)


def parse_hdr(hdr_text: str) -> list[str]:
    out: list[str] = []
    for token in (hdr_text or "").split(","):
        candidate = token.strip()
        if candidate in KNOWN_HDR and candidate not in out:
            out.append(candidate)
    return out


def _strip_freq(fmt: str) -> str:
    return _FREQ_RE.sub("", fmt).strip()


def _abbreviate(fmt: str) -> str:
    for long_name, short_name in _ABBREVIATIONS:
        if fmt.startswith(long_name):
            return short_name + fmt[len(long_name) :]
    return fmt


def normalize_bluray_audio(tracks: list[tuple[str, str]]) -> list[str]:
    """Canonicalize (language, raw_format) audio tracks into a deduped list."""
    by_language: dict[str, list[str]] = {}
    for language, raw_format in tracks:
        fmt = _abbreviate(_strip_freq(raw_format))
        by_language.setdefault(language, []).append(fmt)

    result: list[str] = []
    for formats in by_language.values():
        has_atmos = "Dolby Atmos" in formats
        has_dtsx = "DTS:X" in formats
        language_out: list[str] = []
        for fmt in formats:
            if fmt in ("Dolby Atmos", "DTS:X"):
                continue  # merged into the core track below
            if has_atmos and fmt.startswith("Dolby TrueHD "):
                fmt = (
                    "Dolby TrueHD/Atmos " + fmt[len("Dolby TrueHD ") :]
                )  # pragma: no cover
            elif has_atmos and fmt.startswith("DD+ "):
                fmt = "DD+/Atmos " + fmt[len("DD+ ") :]  # pragma: no cover
            elif has_dtsx and fmt.startswith("DTS-HD MA "):
                fmt = "DTS:X " + fmt[len("DTS-HD MA ") :]
            language_out.append(fmt)
        if has_atmos and not any("Atmos" in f for f in language_out):
            language_out.append(
                "Dolby Atmos"
            )  # pragma: no cover - standalone Atmos fallback
        if has_dtsx and not any(f.startswith("DTS:X") for f in language_out):
            language_out.append("DTS:X")  # pragma: no cover - standalone DTS:X fallback
        for fmt in language_out:
            if fmt not in result:
                result.append(fmt)
    return result


_AUDIO_BLOCK_RE = re.compile(r'<div id="longaudio"[^>]*>(.*?)</div>', re.S)
_HDR_RE = re.compile(r"HDR:\s*([^<]+)")
_RELEASE_DATE_RE = re.compile(r"Release Date ([A-Z][a-z]+ \d{1,2}, \d{4})")
_TAG_RE = re.compile(r"<[^>]+>")
_SEARCH_URL = (
    "https://www.blu-ray.com/search/?quicksearch=1&section=bluraymovies"
    "&quicksearch_keyword={keyword}"
)
DISC = re.compile(r"https://www\.blu-ray\.com/movies/[A-Za-z0-9%.:-]+-Blu-ray/\d+/")
_RESULT_ANCHOR_RE = re.compile(
    rf'href="({DISC.pattern})"'
    r'[^>]*?title="([^"]*)"',
    re.S,
)
_DIRECT_4K_URL_RE = re.compile(
    r"^https://www\.blu-ray\.com/movies/([^/?#]+)-4K-Blu-ray/\d+/?$"
)
_YEAR_IN_TITLE_RE = re.compile(r"\((\d{4})\)")
_BLOCK_BODY_RE = re.compile(r"error\d+")
DEFAULT_BLURAY_CACHE = Path(".cache/bluray.json")
# A cached miss only proves the title was unmatched when it was recorded --
# the disc may not have existed yet, or the site was serving degraded pages
# -- so misses are retried after this window. Hits never expire.
_MISS_TTL = timedelta(days=7)
_MISS_CACHED_AT_KEY = "miss_cached_at"
BLURAY_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
)
_TITLE_ALIASES = {
    canonical_title_key("The Fantastic 4: First Steps"): (
        "The Fantastic Four: First Steps",
    ),
}


@dataclass(frozen=True)
class BlurayDetails:
    url: str
    bluray_release_date: str = ""
    audio_formats: list[str] = field(default_factory=list)
    audio_languages: list[str] = field(default_factory=list)
    hdr_formats: list[str] = field(default_factory=list)
    country: str = ""
    distributor: str = ""

    @property
    def generic_link(self) -> bool:
        return bool(DISC.fullmatch(self.url)) and "-4K-Blu-ray/" not in self.url

    def matches_country(self, source_url: str) -> bool:
        return all(
            f"-{marker}-" not in source_url.lower() or code == self.country
            for marker, code in (
                ("aus", "AU"),
                ("aut", "AT"),
                ("jpn", "JP"),
                ("fra", "FR"),
                ("usa", "US"),
                ("ger", "DE"),
                ("gbr", "UK"),
                ("ita", "IT"),
                ("can", "CA"),
            )
        )


def _parse_release_date(text: str) -> str:
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            date = datetime.strptime(text, fmt).date()
        except ValueError:
            continue
        # UHD discs first shipped in 2016. Some tooltips contain epoch dates.
        return date.isoformat() if date.year >= 2016 else ""
    return ""


def _disc_date(soup: BeautifulSoup) -> str:
    anchor = soup.select_one('a[alt*="Release Date "], a[title*="Release Date "]')
    if not anchor:
        return ""
    tooltip = _RELEASE_DATE_RE.search(
        f"{anchor.get('alt', '')} {anchor.get('title', '')}"
    )
    stated = _parse_release_date(tooltip[1]) if tooltip else ""
    visible = _parse_release_date(anchor.get_text(" ", strip=True))
    if not visible or visible == stated:
        return stated

    # Plausible dates can refer to separate pressings. Leave disagreements
    # unresolved, even if the visible date also appears in the calendar URL.
    if stated:
        return ""

    # Recover missing or impossible tooltips only from the same calendar link.
    date = datetime.fromisoformat(visible)
    calendar = (
        f"/movies/releasedates.php?year={date.year}&month={date.month}#{date:%B%d}"
    )
    href = anchor.get("href")
    return visible if href in (calendar, "https://www.blu-ray.com" + calendar) else ""


# Raised when blu-ray.com answers with an anti-bot block body instead of a
# page; subclassing httpx.HTTPError keeps enrichment's existing failure
# handling (count bluray_failed, cache nothing) in charge of it.
class BlurayBlockedError(httpx.HTTPError):
    pass


class BlurayBlockToken(BlurayBlockedError):
    """Explicit provider refusal. Stop live requests for this resolver."""


def disc_get(client, url, *, sources=None, **kwargs):
    root = os.getenv("FEL_DISC_CACHE")
    if not root:
        return _get_with_retry(client, url, **kwargs)
    if not (DISC.fullmatch(url) or url.startswith("https://www.blu-ray.com/search/?")):
        raise BlurayBlockedError("Unexpected disc address")
    try:
        with ExitStack() as stack:
            sources = (
                sources
                or getattr(client, "_fel_sources", None)
                or stack.enter_context(Sources(Path(root)))
            )
            final, body = sources.public_page(
                url, None if DISC.fullmatch(url) else DISC
            )
    except (CrwError, ValueError, KeyError, TypeError):
        raise BlurayBlockedError("Local CRW unavailable") from None
    _raise_if_blocked(body or "")
    if not body or "<html" not in body.lower() or "blu-ray.com" not in body.lower():
        raise BlurayBlockedError("Incomplete Blu-ray.com response")
    return httpx.Response(200, text=body, request=httpx.Request("GET", final))


def _raise_if_blocked(html_text: str) -> None:
    """Raise BlurayBlockedError when the body is a bare block token."""
    # Under rate limiting, blu-ray.com returns HTTP 200 with a body like
    # "error42". Parsing that as a page finds no results, which resolve()
    # would record as a permanent miss for a title the site does carry --
    # poisoning the cache. Surfacing it as an httpx error instead means
    # enrichment counts a bluray_failed lookup and nothing is cached.
    if _BLOCK_BODY_RE.fullmatch(html_text.strip()):
        raise BlurayBlockToken(
            f"blu-ray.com served a block page: {html_text.strip()!r}"
        )


def disc_distributor(soup: BeautifulSoup, url: str) -> str:
    """Read the label linked in the disc subheading, never a film or retailer credit."""
    overview = soup.select_one("#menu_overview_link[href]")
    if (
        overview
        and str(overview["href"]).split("#")[0].rstrip("/").split("/")[-1]
        != url.rstrip("/").split("/")[-1]
    ):
        return ""
    labels = {
        link.get_text(" ", strip=True)
        for link in soup.select('.subheading a[href*="movies.php?studioid="]')
        if re.fullmatch(
            r"(?:https?://(?:www\.)?blu-ray\.com)?(?:/movies/)?movies\.php\?studioid=\d+",
            str(link["href"]),
        )
    }
    if len(labels) != 1:
        return ""
    name = labels.pop()
    return "The Criterion Collection" if name == "Criterion" else name


def fetch_bluray_details(client: httpx.Client, url: str) -> BlurayDetails:
    response = disc_get(client, url)
    html_text = response.text
    _raise_if_blocked(html_text)
    soup = BeautifulSoup(response.content, "html.parser")

    hdr_match = _HDR_RE.search(html_text)
    hdr_formats = parse_hdr(hdr_match.group(1)) if hdr_match else []

    tracks: list[tuple[str, str]] = []
    block = _AUDIO_BLOCK_RE.search(html_text)
    if block:
        for line in re.split(r"<br\s*/?>", block.group(1)):
            text = html.unescape(_TAG_RE.sub("", line)).replace("\xa0", " ").strip()
            if ":" not in text:
                continue
            language, fmt = text.split(":", 1)
            language, fmt = language.strip(), fmt.strip()
            if language.casefold() in _NON_LANGUAGE_LABELS:
                continue
            if not fmt.startswith(KNOWN_CODECS):
                continue  # pragma: no cover - unrecognized audio codec skip
            tracks.append((language, fmt))

    return BlurayDetails(
        url=url,
        bluray_release_date=_disc_date(soup),
        distributor=disc_distributor(soup, url),
        audio_formats=normalize_bluray_audio(tracks),
        audio_languages=list(dict.fromkeys(lang for lang, _ in tracks)),
        hdr_formats=hdr_formats,
    )


def verified_disc(
    content: bytes, url: str, title: str, year: str
) -> BlurayDetails | None:
    """Check the product itself. A normal Blu-ray URL can also describe a UHD."""
    soup = BeautifulSoup(content, "html.parser")
    info = soup.select_one("#movie_info")
    video = soup.find(class_="subheading", string="Video")
    expected = tuple(f"{title}{marker} ({year})".casefold() for marker in ("", " 4K"))
    if not (
        year.isdigit()
        and len(year) == 4
        and info
        and video
        and info.get_text(" ", strip=True).casefold().startswith(expected)
    ):
        return None
    specs = video.parent.get_text(" ", strip=True).split("Audio", 1)[0]
    if "Dolby Vision" not in specs or "2160p" not in specs:
        return None
    flag = soup.select_one("h1")
    country = flag.parent.parent.select_one('img[src*="/flags/"]') if flag else None
    country_code = (
        country["src"].rsplit("/", 1)[-1].removesuffix(".png") if country else ""
    )
    released = _disc_date(soup)
    return (
        BlurayDetails(
            url=url,
            bluray_release_date=released,
            country=country_code,
            distributor=disc_distributor(soup, url),
        )
        if released
        else None
    )


def search_bluray(client: httpx.Client, title: str, year: str) -> str | None:
    """Return the blu-ray.com 4K Blu-ray URL for a confident match."""
    disc = _search_disc(client, title, year)
    return disc.url if disc else None


def _search_disc(client: httpx.Client, title: str, year: str) -> BlurayDetails | None:
    generic: dict[str, bytes | None] = {}
    for keyword, match_titles in _search_keywords(title):
        if os.getenv("FEL_DISC_CACHE"):
            url = (
                _SEARCH_URL.format(keyword=urllib.parse.quote_plus(keyword))
                + "&country=all"
            )
        else:
            url = _SEARCH_URL.format(keyword=urllib.parse.quote(keyword))
        match = _search_bluray_keyword(client, url, match_titles, year, generic)
        if match is not None:
            return BlurayDetails(url=match)
    # Defer ordinary-looking links until the explicit 4K searches are exhausted.
    if not year[:4].isdigit() or len(generic) > 10:
        return None
    matches = []
    for href, content in generic.items():
        if content is None:
            page = disc_get(client, href)
            _raise_if_blocked(page.text)
            content = page.content
        if disc := verified_disc(content, href, title, year[:4]):
            matches.append(disc)
    return matches[0] if len(matches) == 1 else None


def _search_keywords(title: str) -> list[tuple[str, tuple[str, ...]]]:
    keywords: list[tuple[str, tuple[str, ...]]] = [(title, (title,))]
    if "4k" not in title.casefold():
        keywords.append((f"{title} 4K", (title,)))
    for alias in _TITLE_ALIASES.get(canonical_title_key(title), ()):
        keywords.append((alias, (title, alias)))
    return keywords


def _search_bluray_keyword(
    client: httpx.Client,
    url: str,
    match_titles: tuple[str, ...],
    year: str,
    generic: dict[str, bytes | None],
) -> str | None:
    response = disc_get(client, url, follow_redirects=True)
    direct_url = _direct_4k_url_if_confident(str(response.url), match_titles)
    if direct_url is not None:
        return direct_url
    html_text = response.text
    _raise_if_blocked(html_text)
    want_titles = {canonical_title_key(title) for title in match_titles}
    want_year = int(year[:4]) if year[:4].isdigit() else None

    if DISC.fullmatch(str(response.url)):
        # Product pages include recommendations, not search results.
        href = str(response.url)
        slug = href.split("/")[-3].removesuffix("-Blu-ray")
        if (
            "-4K-Blu-ray/" not in href
            and canonical_title_key(slug.replace("-", " ")) in want_titles
        ):
            generic[href] = response.content
        return None
    for href, anchor_title in _RESULT_ANCHOR_RE.findall(html_text):
        slug = href.split("/")[-3].removesuffix("-Blu-ray").removesuffix("-4K")
        if canonical_title_key(slug.replace("-", " ")) not in want_titles:
            continue
        year_match = _YEAR_IN_TITLE_RE.search(anchor_title)
        if want_year and year_match:
            if abs(int(year_match.group(1)) - want_year) > 1:
                continue
        if "-4K-Blu-ray/" in href:
            return href
        generic.setdefault(href, None)
    return None


def _direct_4k_url_if_confident(url: str, match_titles: tuple[str, ...]) -> str | None:
    match = _DIRECT_4K_URL_RE.match(url)
    if match is None:
        return None
    slug = match.group(1).replace("-", " ")
    if canonical_title_key(slug) not in {
        canonical_title_key(title) for title in match_titles
    }:
        return None  # pragma: no cover - direct-URL title mismatch
    return url


class BlurayMatcher(Protocol):
    def resolve(self, title: str, year: str) -> BlurayDetails | None: ...


class StaticBlurayResolver:
    def __init__(self, records: dict[tuple[str, str], BlurayDetails]) -> None:
        self.records = records

    def resolve(self, title: str, year: str) -> BlurayDetails | None:
        return self.records.get((title, year))


def _details_to_record(details: BlurayDetails | None) -> dict[str, object] | None:
    if details is None:
        # Timestamped so the miss can be retried after _MISS_TTL instead of
        # sticking forever (legacy caches stored a bare null here).
        return {_MISS_CACHED_AT_KEY: datetime.now(timezone.utc).isoformat()}
    return {
        "url": details.url,
        "country": details.country,
        "distributor": details.distributor,
        "bluray_release_date": details.bluray_release_date,
        "audio_formats": details.audio_formats,
        "audio_languages": details.audio_languages,
        "hdr_formats": details.hdr_formats,
        # Lets spec-incomplete hits (announced discs whose Audio is still
        # "TBA" on the page) be refreshed after the same TTL as misses.
        _MISS_CACHED_AT_KEY: datetime.now(timezone.utc).isoformat(),
    }


def _details_from_record(record: dict[str, object] | None) -> BlurayDetails | None:
    # Hit records are distinguished by their "url"; both misses and hits may
    # carry the retry timestamp.
    if record is None or "url" not in record:
        return None
    return BlurayDetails(
        url=str(record.get("url") or ""),
        country=str(record.get("country") or ""),
        distributor=str(record.get("distributor") or ""),
        bluray_release_date=str(record.get("bluray_release_date") or ""),
        audio_formats=list(record.get("audio_formats") or []),
        audio_languages=list(record.get("audio_languages") or []),
        hdr_formats=list(record.get("hdr_formats") or []),
    )


def _cache_record_expired(record: dict[str, object] | None) -> bool:
    """True when a cached record is stale (or legacy) and must be retried."""
    if record is None:
        return True
    # Recheck impossible legacy dates even if audio was already complete.
    released = record.get("bluray_release_date")
    if isinstance(released, str) and released and released[:4] < "2016":
        return True
    # Other hits with published audio and a distributor never expire. Misses and
    # spec-incomplete hits (a disc page whose Audio section is still "TBA")
    # are retried after _MISS_TTL: the disc may appear, or its specs may be
    # published, later. Legacy caches recorded misses as bare nulls with no
    # timestamp; treating those as already expired retries them immediately,
    # which also heals caches poisoned by pre-guard block pages.
    if "url" in record and record.get("audio_formats") and record.get("distributor"):
        return False
    if _MISS_CACHED_AT_KEY not in record:
        return True
    try:
        cached_at = datetime.fromisoformat(str(record[_MISS_CACHED_AT_KEY]))
        return datetime.now(timezone.utc) - cached_at > _MISS_TTL
    except (ValueError, TypeError):
        return True


class BlurayResolver:
    def __init__(
        self,
        client: httpx.Client | None = None,
        cache_path: Path = DEFAULT_BLURAY_CACHE,
        delay_seconds: float = 0.025,
    ) -> None:
        self.client = client or httpx.Client(
            timeout=httpx.Timeout(20.0),
            headers={"User-Agent": BLURAY_USER_AGENT},
        )
        self._owns_client = client is None
        self.sources = Sources(Path(os.getenv("FEL_DISC_CACHE") or ".cache"))
        if self._owns_client:
            self.client._fel_sources = self.sources
        self.blocks = 0
        self.cache_path = cache_path
        self.delay_seconds = delay_seconds
        self.cache: dict[str, dict[str, object] | None] = self._read_cache()

    def resolve(self, title: str, year: str) -> BlurayDetails | None:
        key = f"{title}\0{year}"
        if key in self.cache and not _cache_record_expired(self.cache[key]):
            return _details_from_record(self.cache[key])
        if self.blocks >= 3:
            raise BlurayBlockedError("Live disc lookups paused after provider block")
        try:
            details = _search_disc(self.client, title, year)
            if details and not details.generic_link:
                details = fetch_bluray_details(self.client, details.url)
        except BlurayBlockToken:
            self.blocks = 3
            raise
        except BlurayBlockedError:
            self.blocks += 1
            raise
        self.blocks = 0
        if not details and os.getenv("FEL_DISC_CACHE"):
            return None
        self.cache[key] = _details_to_record(details)
        self._write_cache()
        time.sleep(self.delay_seconds)
        return details

    def _read_cache(
        self,
    ) -> dict[str, dict[str, object] | None]:  # pragma: no cover - cache read
        if not self.cache_path.exists():
            return {}
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(data, dict):
            return {}
        return {
            str(key): value if isinstance(value, dict) else None
            for key, value in data.items()
        }

    def _write_cache(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(
            json.dumps(self.cache, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def close(self) -> None:
        self.sources.close()
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> BlurayResolver:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
