"""Parse Reddit P7-FEL list pages into FelRelease objects.

Only clean, whole-line entries are extracted: a line must be a title
followed by a bracketed year ("Title [2024]" or "Title (2024)"),
optionally preceded by a comment lead-in such as "You forgot ". Titles
embedded mid-sentence in prose are intentionally not extracted, to avoid
false positives.
"""

from __future__ import annotations

from datetime import datetime, timezone
import html
from html.parser import HTMLParser
import json
import os
import socket
from bs4 import BeautifulSoup
from fetcher import Fetcher
import re

from models import FelEvidence, FelRelease
from normalize import normalize_fel_title


# A clean list line is one or more "<title> [YYYY]"/"<title> (YYYY)" segments
# joined by commas. A single segment is the common case; comma-joined segments
# (e.g. "Walking Tall (2004), Tron: Ares (2025)") are split into one release
# each. Segments must tile the whole line, so prose with a trailing year is
# still rejected.
_LIST_SEGMENT_RE = re.compile(
    r"\s*(?P<title>.+?)\s*[\[(](?P<year>(?:19|20)\d{2})[\])]\s*(?:,\s*|$)"
)
# Comment lead-ins that precede a title in discussion replies, e.g.
# "You forgot Sicario [2015]" -> the title is "Sicario".
_COMMENT_PREFIX_RE = re.compile(
    r"^(?:you forgot one:?|you forgot|you missed|don'?t forget|missing:?|also:?|add(?:ed)?:?)\s+",
    re.IGNORECASE,
)
# MEL (Minimal Enhancement Layer) lines are not FEL; skip them. Matched as a
# whole uppercase word so titles like "Melancholia" are not affected.
_MEL_RE = re.compile(r"\bMEL\b")
# Discussion/question lines that happen to end in a bracketed year are comment
# prose, not list entries (e.g. "Are you sure about Joker: Folie a Deux [2024]").
# Anchored multi-word interrogative openers no real film title uses, so genuine
# titles such as "Are We There Yet", "Is Paris Burning?", "What Women Want", and
# "Did You Hear About the Morgans?" are kept.
_QUESTION_PROSE_RE = re.compile(
    r"^(?:"
    r"are\s+you\s+sure\b|"
    r"(?:is|are)\s+(?:this|that|these|those|it|there)\b|"
    r"(?:where\s+)?do\s+you\b|does\s+anyone\b|did\s+anyone\b|"
    r"anyone\s+(?:know|knows|got|have|has|confirm|confirmed)\b|"
    r"(?:can|could|would|should)\s+(?:anyone|someone)\b|"
    r"what\s+about\b|how\s+about\b|"
    r"why\s+(?:is|are|does|do)\b"
    r")",
    re.IGNORECASE,
)


class _RedditUserTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.text: list[str] = []
        self.in_usertext = False
        self.div_depth = 0
        self.usertext_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br":
            if self.in_usertext:
                self.text.append("\n")
            return
        if tag != "div":
            return
        self.div_depth += 1
        for name, value in attrs:
            if name == "class" and value and "usertext-body" in value:
                self.in_usertext = True
                self.usertext_depth = self.div_depth

    def handle_endtag(self, tag: str) -> None:
        if tag == "p" and self.in_usertext:
            self.text.append("\n")
        elif tag == "div":
            if self.in_usertext and self.div_depth == self.usertext_depth:
                self.in_usertext = False
                self.text.append("\n")
            self.div_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.in_usertext:
            self.text.append(data)


def parse_reddit_releases(html: str, url: str) -> list[FelRelease]:
    """Extract FelRelease objects from a Reddit P7-FEL list page.

    Only clean whole-line "Title [Year]" entries (optionally with a
    leading comment phrase) are extracted; see the module docstring.
    """
    parser = _RedditUserTextParser()
    parser.feed(html)
    collected_at = datetime.now(timezone.utc).isoformat()
    seen: set[tuple[str, str]] = set()
    releases: list[FelRelease] = []
    for raw_line in "".join(parser.text).splitlines():
        line = raw_line.strip()
        if not line or _MEL_RE.search(line):
            continue
        candidate = _COMMENT_PREFIX_RE.sub("", line)
        if _QUESTION_PROSE_RE.match(candidate):
            continue
        for title, year in _split_list_line(candidate):
            title = normalize_fel_title(title)
            if not title:
                continue  # pragma: no cover - normalized title empty

            key = (title.casefold(), year)
            if key in seen:
                continue
            seen.add(key)
            releases.append(
                FelRelease(
                    movie_title=title,
                    release_date=year,
                    fel_evidence=FelEvidence(
                        source_url=url,
                        quote=line,
                        evidence_type="reddit-list",
                    ),
                    source_label="reddit",
                    collected_at=collected_at,
                )
            )
    return releases


def _split_list_line(candidate: str) -> list[tuple[str, str]]:
    """Split a clean list line into its (title, year) segments.

    Returns one tuple per "<title> (YYYY)" segment when the segments tile the
    whole line (single or comma-joined). Returns an empty list if any part of
    the line falls outside a segment, so mid-sentence prose is not extracted.
    """
    segments: list[tuple[str, str]] = []
    position = 0
    for match in _LIST_SEGMENT_RE.finditer(candidate):
        if match.start() != position:  # pragma: no cover - defensive; the leading
            return []  # `.+?` makes finditer matches contiguous, so never hit
        segments.append((match.group("title"), match.group("year")))
        position = match.end()
    if position != len(candidate):
        return []
    return segments


MASTER_URL = "https://old.reddit.com/r/CoreElecOS/comments/1j3lgw2/list_of_dolby_vision_p7fel_films/"
MIN_FILMS = (
    1220  # Reviewed post dated 2026-11-24. Investigate reductions before lowering.
)


def _post_items(text: str, mode: str) -> list[str]:
    if mode == "json":
        post = json.loads(text)[0]["data"]["children"][0]["data"]
        if post["id"] != "1j3lgw2":
            return []
        text = html.unescape(post["selftext_html"])
        selector = "ol > li"
    elif mode == "old":
        selector = '[data-fullname="t3_1j3lgw2"] .usertext-body ol > li'
    else:
        selector = 'shreddit-post[id="t3_1j3lgw2"] [slot="text-body"] ol > li'
    soup = BeautifulSoup(text, "html.parser")
    return [item.get_text(" ", strip=True) for item in soup.select(selector)]


def _rendered_post(path: str, url: str) -> str:
    """Read one fresh, fixed-post CRW response. Never forward caller input."""
    limit = 8 * 1024 * 1024
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(50)
        connection.connect(path)
        with connection.makefile("rb") as stream:
            raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Oversized render")
    result = json.loads(raw)
    data = result["data"]
    meta = data["metadata"]
    if (
        result["success"] is not True
        or meta["sourceURL"] != url
        or meta["statusCode"] != 200
        or meta["renderedWith"] != "lightpanda"
        or not isinstance(data["rawHtml"], str)
    ):
        raise ValueError("Invalid render")
    return data["rawHtml"]


def fetch_master_list(
    client: Fetcher, *, crw_only: bool = False, replies: list[FelRelease] | None = None
) -> list[FelRelease]:
    """Trust only numbered items in the approved post, never discussion replies."""
    modern = MASTER_URL.replace("old.", "www.")
    minimum = max(MIN_FILMS, int(os.getenv("FEL_REDDIT_MINIMUM") or "0"))
    path = os.getenv("FEL_CRW_SOCKET")
    formats = [("crw-js", modern)] if path else []
    if not crw_only:
        formats.extend(
            (
                ("old", MASTER_URL),
                ("www", modern),
                ("json", modern + ".json?limit=100"),
            )
        )
    for mode, url in formats:
        try:
            text = (
                _rendered_post(path, url)
                if mode == "crw-js"
                else client.fetch(url).text
            )
            items = _post_items(text, mode)
        except (
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
        ) as exc:
            print(f"CoreElecOS {mode} failed ({type(exc).__name__})")
            continue
        rows = {}
        valid = 0
        collected = datetime.now(timezone.utc).isoformat()
        for item in items:
            match = re.fullmatch(r"([^\[\]]+?)\s+\[((?:19|20)\d{2})\]", item)
            if not match or _MEL_RE.search(item):
                continue
            name, year = match.groups()
            title = normalize_fel_title(name)
            if title:
                valid += 1
                rows[title.casefold(), year] = FelRelease(
                    movie_title=name,
                    release_date=year,
                    fel_evidence=FelEvidence(
                        source_url=MASTER_URL, quote=item, evidence_type="reddit-list"
                    ),
                    source_label="reddit",
                    collected_at=collected,
                )
        complete = len(rows) == len(items) and len(rows) >= minimum
        print(
            f"CoreElecOS {mode} items={len(items)} parsed={len(rows)} minimum={minimum} "
            f"invalid={len(items) - valid} duplicates={valid - len(rows)} complete={complete}"
        )
        if complete:
            if replies is not None:
                bodies = _comments(text, mode)
                leads = parse_reddit_releases(
                    '<div class="usertext-body">'
                    + "".join("<p>" + html.escape(line) + "</p>" for line in bodies)
                    + "</div>",
                    MASTER_URL,
                )
                replies.extend(
                    r
                    for r in leads
                    if (r.movie_title.casefold(), r.release_date) not in rows
                )
                print(
                    f"CoreElecOS loaded_comment_lines={len(bodies)} additional_leads={len(replies)}"
                )
            return list(rows.values())
    return []


def _comments(text, mode):
    """Only visible replies on the validated post. Never follow links or more stubs."""
    if mode == "json":
        stack = json.loads(text)[1:]
        lines = []
        while stack:
            item = stack.pop()
            if not isinstance(item, dict) or not isinstance(
                data := item.get("data"), dict
            ):
                continue
            if item.get("kind") == "t1" and data.get("link_id") == "t3_1j3lgw2":
                lines.extend(
                    line
                    for line in str(data.get("body", "")).splitlines()
                    if not line.lstrip().startswith(">")
                )
                stack.append(data.get("replies"))
            elif isinstance(data.get("children"), list):
                stack.extend(reversed(data["children"]))
        return lines
    soup = BeautifulSoup(text, "html.parser")
    for br in soup.select("br"):
        br.replace_with("\n")
    for quote in soup.select("blockquote"):
        quote.decompose()
    selector = (
        ".comment .usertext-body p"
        if mode == "old"
        else 'shreddit-comment [slot="comment"] p'
    )
    return [
        line.strip()
        for p in soup.select(selector)
        for line in p.get_text(" ").splitlines()
        if line.strip()
    ]
