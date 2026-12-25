"""Query nzbhydra2 for 2160p movies and queue to SABnzbd."""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

import httpx
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from dotenv import load_dotenv

logger = logging.getLogger(__name__)
load_dotenv()

CHECKPOINT_FILE = Path(".nzbhydra_checkpoint.json")
_WEB_SOURCE_RE = re.compile(r"\b(web[- .]?dl|webrip|web)\b")
_ENCODE_RE = re.compile(r"\bencode\b")


class SearchResult(TypedDict):
    """nzbhydra2 search result."""

    title: str
    link: str
    guid: str
    resolution: str | None


class HydraSearchError(Exception):
    """A search that failed, as opposed to one that found nothing."""


def _describe_http_error(error: httpx.HTTPError) -> str:
    """Describe an error without its URL, which carries the API key."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code}"
    return type(error).__name__


class NzbHydra2Client:
    """Client for nzbhydra2 Newznab API."""

    def __init__(
        self,
        host: str,
        port: int,
        api_key: str,
        timeout: float = 600.0,
        submission_delay: float = 1.0,
    ):
        self.base_url = f"http://{host}:{port}"
        self.api_key = api_key
        self.timeout = timeout
        self.submission_delay = submission_delay
        self.session = httpx.Client(timeout=timeout)

    def search(
        self, query: str, category: str = "2000", limit: int = 500
    ) -> list[SearchResult]:
        """Search nzbhydra2 for 2160p movies.

        Raises HydraSearchError if the search itself failed.
        """
        params = {
            "apikey": self.api_key,
            "t": "search",
            "q": query,
            "cat": category,
            "limit": str(limit),
        }

        try:
            response = self.session.get(f"{self.base_url}/api", params=params)
            response.raise_for_status()

            results = []
            seen_links = set()

            root = fromstring(response.content)
            # Hydra reports its own errors, such as a wrong key, with HTTP 200.
            if root.tag == "error":
                raise HydraSearchError(
                    f"error {root.get('code')}: {root.get('description')}"
                )

            for item in root.findall(".//item"):
                title_elem = item.find("title")
                link_elem = item.find("link")
                guid_elem = item.find("guid")

                if title_elem is None or title_elem.text is None:
                    continue

                title = title_elem.text
                resolution = self._extract_resolution(title)

                if resolution == "2160p":
                    link = (
                        link_elem.text
                        if link_elem is not None and link_elem.text
                        else ""
                    )
                    guid = (
                        guid_elem.text
                        if guid_elem is not None and guid_elem.text
                        else ""
                    )
                    if link and link not in seen_links:
                        seen_links.add(link)
                        results.append(
                            SearchResult(
                                title=title,
                                link=link,
                                guid=guid,
                                resolution=resolution,
                            )
                        )

            return results

        except httpx.HTTPError as e:
            raise HydraSearchError(_describe_http_error(e)) from None
        except (ET.ParseError, DefusedXmlException) as e:
            raise HydraSearchError(f"malformed response: {e}") from None

    def send_to_downloader(
        self, result: SearchResult, downloader_name: str = "nzbdav"
    ) -> bool:
        """Send search result to SABnzbd via nzbhydra2's internal API."""
        try:
            payload = {
                "downloaderName": downloader_name,
                "searchResults": [
                    {
                        "searchResultId": result["guid"],
                        "originalCategory": "Movies HD",
                        "mappedCategory": "Movies HD",
                    }
                ],
                "category": "movies",
                "reason": None,
            }

            response = self.session.put(
                f"{self.base_url}/internalapi/downloader/addNzbs",
                json=payload,
            )
            response.raise_for_status()
            # Hydra answers HTTP 200 even if the downloader refused the NZB.
            answer = response.json()
            if not isinstance(answer, dict) or answer.get("successful") is not True:
                message = answer.get("message") if isinstance(answer, dict) else None
                logger.error(f"Failed to queue '{result['title'][:70]}': {message}")
                return False

            logger.info(f"✓ Queued to SABnzbd: {result['title'][:70]}")
            time.sleep(self.submission_delay)
            return True

        except httpx.HTTPError as e:
            logger.error(
                f"Failed to queue '{result['title'][:70]}': {_describe_http_error(e)}"
            )
            return False
        except ValueError:
            logger.error(f"Failed to queue '{result['title'][:70]}': malformed answer")
            return False

    def close(self) -> None:
        self.session.close()

    @staticmethod
    def _extract_resolution(title: str) -> str | None:
        title_lower = title.lower()
        if "2160p" not in title_lower and "uhd" not in title_lower:
            return None

        # Must be REMUX or BDMV
        if "remux" not in title_lower and "bdmv" not in title_lower:
            return None

        # Exclude web sources and encodes
        if _WEB_SOURCE_RE.search(title_lower) or _ENCODE_RE.search(title_lower):
            return None

        return "2160p"


@dataclass
class MovieSource:
    """Movie source configuration."""

    name: str
    path: str
    type: str


def load_movie_titles(sources: list[MovieSource]) -> set[str]:
    """Load movie titles from configured sources."""
    titles = set()

    for source in sources:
        source_path = Path(source.path)

        if source.type == "list" and source_path.exists():
            logger.info(f"Loading titles from {source.name}")
            with open(source_path) as f:
                for line in f:
                    line = line.strip()
                    if line:
                        titles.add(line)

        elif source.type == "csv" and source_path.exists():
            logger.info(f"Loading titles from {source.name}")
            with open(source_path) as f:
                reader = csv.DictReader(f)
                for row in reader:
                    title = row.get("title") or row.get("Title")
                    if title:
                        titles.add(title)

    return titles


def save_checkpoint(
    searched: set[str], sent: list[tuple[str, str]], not_found: list[str]
) -> None:
    """Save progress checkpoint to file."""
    checkpoint = {
        "searched": list(searched),
        "sent": sent,
        "not_found": not_found,
    }
    CHECKPOINT_FILE.write_text(json.dumps(checkpoint, indent=2))
    logger.info(f"Checkpoint saved: {len(searched)} searched, {len(sent)} sent")


def load_checkpoint() -> tuple[set[str], list[tuple[str, str]], list[str]] | None:
    """Load progress checkpoint from file."""
    if not CHECKPOINT_FILE.exists():
        return None
    try:
        data = json.loads(CHECKPOINT_FILE.read_text())
        return set(data["searched"]), data["sent"], data["not_found"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as e:
        logger.warning(f"Failed to load checkpoint: {e}")
        return None


def validate_scope(scope: str) -> None:
    """Reject search scopes that are not implemented yet.

    Only local-file scanning is wired up today; the tmdb-* and all scopes
    exist in the CLI surface but silently behaved as "local" until this
    check was added.
    """
    if scope != "local":
        raise SystemExit(
            f"--scope {scope!r} is not implemented yet; only 'local' is currently supported"
        )


def main() -> None:  # pragma: no cover - CLI entrypoint
    """Main entry point."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
    )
    # httpx logs every request's URL at INFO, and Hydra's has the API key in it.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    parser = argparse.ArgumentParser(
        description="Query nzbhydra2 for 2160p movies and queue to SABnzbd"
    )
    parser.add_argument(
        "--scope",
        choices=["local", "tmdb-popular", "tmdb-toprated", "all"],
        default="local",
        help="Movie source scope (default: local)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Search only, don't queue to SABnzbd",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume from last checkpoint",
    )
    parser.add_argument(
        "--submission-delay",
        type=float,
        default=1.0,
        help="Seconds to wait after each successful queue submission (default: 1.0)",
    )

    args = parser.parse_args()
    validate_scope(args.scope)

    # Configuration
    NZBHYDRA_HOST = os.environ["NZBHYDRA_HOST"]
    NZBHYDRA_PORT = int(os.environ.get("NZBHYDRA_PORT", "5076"))
    NZBHYDRA_API_KEY = os.environ["NZBHYDRA_API_KEY"]

    # Movie sources
    sources = [
        MovieSource("FEL Movies Title List", "fel_movies_title.list", "list"),
        MovieSource("FEL Movies List", "fel_movies.list", "list"),
        MovieSource("Mass Scan Results", "mass_scan_results.csv", "csv"),
        MovieSource("Test Results", "test2.csv", "csv"),
    ]

    # Load checkpoint if resuming
    searched_titles = set()
    sent_releases = []
    not_found = []

    if args.resume:
        checkpoint = load_checkpoint()
        if checkpoint:
            searched_titles, sent_releases, not_found = checkpoint
            logger.info(
                f"Resumed from checkpoint: {len(searched_titles)} searched, "
                f"{len(sent_releases)} sent, {len(not_found)} not found"
            )
        else:
            logger.warning("No checkpoint found, starting fresh")

    # Load titles
    logger.info("Loading local movie titles...")
    titles = load_movie_titles(sources)
    logger.info(f"Loaded {len(titles)} titles")

    # Remove already-searched titles
    titles -= searched_titles
    if searched_titles:
        logger.info(f"Skipping {len(searched_titles)} already-searched titles")

    # Initialize client
    client = NzbHydra2Client(
        host=NZBHYDRA_HOST,
        port=NZBHYDRA_PORT,
        api_key=NZBHYDRA_API_KEY,
        submission_delay=args.submission_delay,
    )

    # Search and queue
    total_searched = len(searched_titles)
    total_sent = len(sent_releases)
    checkpoint_counter = 0
    failed_searches = 0
    batch_queue = []

    def checkpoint():
        # A dry run queues nothing, so it must not mark anything as done.
        if not args.dry_run:
            save_checkpoint(searched_titles, sent_releases, not_found)

    def flush_batch():
        """Submit batched results to SABnzbd.

        A title is only checkpointed as searched once every one of its
        results has been queued successfully.
        A title with any failed submission is left out of searched_titles
        so a later --resume retries it instead of silently dropping it.
        """
        nonlocal total_sent
        title_ok: dict[str, bool] = {}
        for title, result in batch_queue:
            title_ok.setdefault(title, True)
            ok = True if args.dry_run else client.send_to_downloader(result)
            if ok:
                total_sent += 1
                sent_releases.append((title, result["title"]))
            else:
                title_ok[title] = False
        for title, ok in title_ok.items():
            if ok:
                searched_titles.add(title)
        batch_queue.clear()

    try:
        for title in sorted(titles):
            if title in searched_titles:
                continue

            total_searched += 1
            checkpoint_counter += 1

            logger.info(f"Searching: {title} ({total_searched} total)")

            try:
                results = client.search(title)
            except HydraSearchError as e:
                # Not marked as searched, so --resume tries it again.
                logger.error(f"Failed to search nzbhydra2 for '{title}': {e}")
                failed_searches += 1
                continue

            if results:
                logger.info(f"  → Found {len(results)} 2160p release(s)")
                for result in results:
                    batch_queue.append((title, result))
            else:
                not_found.append(title)
                searched_titles.add(title)

            # Flush batch every 1 NZB (one at a time with 15s delay)
            if len(batch_queue) >= 1:
                flush_batch()

            # Save checkpoint periodically
            if checkpoint_counter >= 50:
                if batch_queue:
                    flush_batch()
                checkpoint()
                checkpoint_counter = 0

        # Flush any remaining
        if batch_queue:
            flush_batch()

    finally:
        # Save final checkpoint
        checkpoint()
        client.close()

    # Report results
    logger.info("=" * 80)
    logger.info("SEARCH & QUEUE SUMMARY")
    logger.info("=" * 80)
    logger.info(f"Total movie titles searched: {total_searched}")
    logger.info(f"✓ Total releases queued: {total_sent}")
    logger.info(f"Titles with no 2160p: {len(not_found)}")
    if failed_searches:
        logger.info(f"Failed searches, retried by --resume: {failed_searches}")

    if sent_releases:
        logger.info("\n✓ Queued to SABnzbd:")
        for movie, release in sent_releases[-30:]:
            logger.info(f"  ✓ {movie} → {release[:65]}")
        if len(sent_releases) > 30:
            logger.info(f"  ... and {len(sent_releases) - 30} more")


if __name__ == "__main__":
    main()
