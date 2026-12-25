"""Search NZBHydra2 for the 2160p Blu-ray releases of movies and queue them."""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TypedDict

import httpx
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from dotenv import load_dotenv

from release_titles import AmbiguousTitle, check_one_movie, same_movie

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
        """Queue a release through nzbhydra2's internal API."""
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

            logger.info(f"✓ Queued: {result['title'][:70]}")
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


def load_movie_titles(paths: list[Path]) -> set[str]:
    """Load titles from CSV files with a title column, or text files with one per line."""
    titles = set()
    for path in paths:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            if path.suffix.lower() == ".csv":
                rows = csv.DictReader(handle)
                titles |= {row.get("title") or row.get("Title") or "" for row in rows}
            else:
                titles |= {line.strip() for line in handle}
    return titles - {""}


def releases_of(title: str, results: list[SearchResult]) -> list[SearchResult]:
    """Keep the results that are of this movie, and not of one with a similar title.

    Raises AmbiguousTitle if the title fits several movies.
    """
    matches = [result for result in results if same_movie(title, result["title"])]
    check_one_movie(title, [result["title"] for result in matches])
    return matches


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


def main() -> None:  # pragma: no cover - CLI entrypoint
    """Main entry point."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
    )
    # httpx logs every request's URL at INFO, and Hydra's has the API key in it.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        action="append",
        required=True,
        help="CSV file with a title column, or text file with a title on each line. "
        "Can be repeated",
    )
    parser.add_argument(
        "--downloader",
        default="nzbdav",
        help="The downloader's name in NZBHydra2. Default: %(default)s",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Search only, don't queue anything",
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

    searched: set[str] = set()
    sent: list[tuple[str, str]] = []
    not_found: list[str] = []
    if args.resume:
        checkpoint = load_checkpoint()
        if checkpoint:
            searched, sent, not_found = checkpoint
            logger.info(f"Resumed: {len(searched)} searched, {len(sent)} sent")
        else:
            logger.warning("No checkpoint found, starting fresh")
    already_sent = {release for _title, release in sent}

    titles = sorted(load_movie_titles(args.input) - searched)
    logger.info(f"{len(titles)} titles to search")
    client = NzbHydra2Client(
        host=os.environ["NZBHYDRA_HOST"],
        port=int(os.environ.get("NZBHYDRA_PORT", "5076")),
        api_key=os.environ["NZBHYDRA_API_KEY"],
        submission_delay=args.submission_delay,
    )
    queued = 0
    failed: list[str] = []

    def queue(title: str, release: SearchResult) -> bool:
        """Queue a release unless an earlier run did. Returns False if that failed."""
        nonlocal queued
        if release["title"] in already_sent:
            return True
        if args.dry_run:
            logger.info(f"Would queue: {release['title']}")
        elif client.send_to_downloader(release, args.downloader):
            sent.append((title, release["title"]))
        else:
            return False
        already_sent.add(release["title"])
        queued += 1
        return True

    try:
        for count, title in enumerate(titles, start=1):
            logger.info(f"Searching: {title} ({count} of {len(titles)})")
            try:
                releases = releases_of(title, client.search(title))
            except (HydraSearchError, AmbiguousTitle) as e:
                logger.error(f"Skipped '{title}': {e}")
                failed.append(title)
                continue
            if not releases:
                not_found.append(title)
            # A title with a failure isn't marked as searched, so --resume tries it again.
            if all([queue(title, release) for release in releases]):
                searched.add(title)
            else:
                failed.append(title)
            if count % 50 == 0 and not args.dry_run:
                save_checkpoint(searched, sent, not_found)
    finally:
        # A dry run queues nothing, so it must not mark anything as done.
        if not args.dry_run:
            save_checkpoint(searched, sent, not_found)
        client.close()

    logger.info(f"{'Would queue' if args.dry_run else 'Queued'}: {queued} releases")
    logger.info(f"Without a 2160p release: {len(not_found)} titles")
    if failed:
        logger.info(f"To try again with --resume: {', '.join(failed)}")


if __name__ == "__main__":
    main()
