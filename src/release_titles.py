"""Match release names to movie titles."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from urllib.parse import unquote

# Letters that Unicode doesn't split into a plain letter and an accent.
_LETTERS = str.maketrans(
    {"ø": "o", "æ": "ae", "œ": "oe", "ß": "ss", "ł": "l", "đ": "d", "ð": "d", "þ": "th"}
)

# Words of encodes and streaming releases, which aren't the disc's own video.
_NOT_FROM_A_DISC = {"web", "webdl", "webrip", "hdrip", "hdtv", "bdrip", "brrip"}
_NOT_FROM_A_DISC |= {"x264", "x265", "av1", "encode", "1080p", "720p", "uhdrip"}
_ENCODE = re.compile(r"\b([hx] ?26[45]|(8|10) ?bit|rip)\b")
# A TV show can have the title of a movie, and even its year.
_SEASON = re.compile(r"season|s\d{1,2}(e\d+)*")


class AmbiguousTitle(Exception):
    """A title without a year that fits movies of several years."""


def words(value: str) -> list[str]:
    """Split a title into plain lowercase words, the way release names spell them."""
    text = unicodedata.normalize("NFKD", unquote(value).lower().translate(_LETTERS))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"['’‘`´]", "", text).replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    # Some names write "Daddy's" as "Daddy.s".
    return re.sub(r"(?<=[a-z]) s\b", "s", text).split()


def title_and_year(value: str) -> tuple[list[str], str]:
    """Split a release name into its title words and its year ("" if none).

    The last year counts, because a title can hold one too: "Blade Runner
    2049 2017", "1917 2019".
    """
    value_words = words(value)
    for index in range(len(value_words) - 1, 0, -1):
        if re.fullmatch(r"(19|20)\d{2}", value_words[index]):
            return value_words[:index], value_words[index]
    return value_words, ""


def same_movie(title: str, release: str) -> bool:
    """Whether a release is of the movie: the whole title must match, not some words of it.

    Otherwise "Home 2015" would match "Daddys.Home.2015" and "It" would match
    "It.Follows.2014", and one movie would get another one's verdict.
    """
    release_title, release_year = title_and_year(release)
    tags = words(release)[len(release_title) + 1 :]
    if not release_year or any(_SEASON.fullmatch(tag) for tag in tags):
        return False
    # The title may have no year, or end in a number that looks like one.
    return title_and_year(title) == (release_title, release_year) or (
        words(title) == release_title
    )


def check_one_movie(title: str, releases: Iterable[str]) -> None:
    """Raise AmbiguousTitle if the releases of a title are of several movies.

    Only a match on the title alone leaves the year open. "Wonder Woman 1984"
    fits "Wonder.Woman.1984.2020" that way, and "Wonder.Woman.1984" by its year.
    """
    title_words = words(title)
    years = {
        year
        for release_title, year in map(title_and_year, releases)
        if year and release_title == title_words
    }
    if len(years) > 1:
        raise AmbiguousTitle(f"{title}: add a year, one of {', '.join(sorted(years))}")


def release_kind(release: str) -> str:
    """Return "bdmv", "remux", or "" for a release that isn't an untouched 4K disc."""
    # Not the title: "Madame Web 2024" isn't a web release.
    title_words, _year = title_and_year(release)
    tags = words(release)[len(title_words) + 1 :]
    word_set = set(tags)
    text = " ".join(tags)
    if _NOT_FROM_A_DISC & word_set or not {"2160p", "uhd"} & word_set:
        return ""
    if {"remux", "bdremux"} & word_set:
        return "remux"
    is_disc = {"bluray", "bdmv", "bd66", "bd100"} & word_set or "blu ray" in text
    return "bdmv" if is_disc and not _ENCODE.search(text) else ""
