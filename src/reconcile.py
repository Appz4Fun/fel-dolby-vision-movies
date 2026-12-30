from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, replace
from itertools import chain
from pathlib import Path

from merge import (
    canonical_key,
    canonical_title_key,
    canonical_url_key,
    dedupe_tmdb_release_groups,
    has_season_descriptor,
    merge_releases,
    season_identity,
)
from models import FelRelease


@dataclass(frozen=True)
class ReviewItem:
    release: FelRelease
    reason: str
    candidate_titles: tuple[str, ...] = ()


@dataclass
class ReconciliationResult:
    releases: list[FelRelease]
    additions: list[FelRelease]
    review_items: list[ReviewItem]
    merged_count: int


@dataclass(frozen=True)
class _MatchDecision:
    index: int | None = None
    reason: str = ""
    candidate_titles: tuple[str, ...] = ()


# The archived CoreELEC list has separate entries 143 and 144. The US UHD
# listing establishes a possible pressing, not which disc supplied the FEL.
_REVIEW_DISCS = {
    (
        "movie/242",
        "the godfather part iii coda the death of michael corleone",
        "1990",
    ): "https://www.blu-ray.com/movies/The-Godfather-Coda-The-Death-of-Michael-Corleone-4K-Blu-ray/310619/",
}


# These yearless sheet names identify films only. Never copy the sheet's
# brightness notes to a specific pressing or create a new catalog entry.
_SHEET_FILMS = {
    "evil dead ii": ("movie/765", "tt0092991", "1987"),
    "f9": ("movie/385128", "tt5433138", "2021"),
}


def review_disc(row: FelRelease) -> str:
    if row.fel_evidence.evidence_type == "google-sheet-row" and canonical_key(row) == (
        "paddington 2 ger",
        "2017",
    ):
        return "https://www.blu-ray.com/movies/Paddington-2-4K-Blu-ray/193791/"
    return (
        ""
        if row.bluray_url
        else _REVIEW_DISCS.get((row.tmdb_identity, *canonical_key(row)), "")
    )


def _archived_coda_covered(row: FelRelease, catalog: list[FelRelease]) -> bool:
    # review_disc already matched the film ID, exact cut, year and lack of a
    # disc URL. Only the archived list lead is covered, never a new pressing.
    if (
        row.source_url
        != "https://web.archive.org/web/20250308162437/https://discourse.coreelec.org/t/list-of-dolby-vision-p7-fel-films/52523"
        or row.fel_evidence.evidence_type != "discourse-list"
        or row.tmdb_identity != "movie/242"
    ):
        return False
    matches = [r for r in catalog if r.tmdb_identity == row.tmdb_identity]
    if len(matches) != 1 or not _ids_are_consistent(row, matches[0]):
        return False
    path = Path(__file__).resolve().parents[1] / "data/disc_evidence.json"
    record = json.loads(path.read_text()).get(row.tmdb_identity, {})
    return any(
        cut.get("title") == "The Godfather, Coda: The Death of Michael Corleone"
        and cut.get("disc")
        == "https://www.blu-ray.com/movies/The-Godfather-Trilogy-4K-Blu-ray/307780/"
        and cut.get("kbps") == 6282
        and "6282 kbps" in cut.get("report", "")
        for cut in record.get("editions", [])
    )


def reconcile_releases(
    existing: Iterable[FelRelease],
    incoming: Iterable[FelRelease],
) -> ReconciliationResult:
    existing_rows = list(existing)
    incoming_rows = list(incoming)
    catalog = [release for release in existing_rows if _year(release)]
    catalog_is_addition = [False] * len(catalog)
    existing_yearless = [release for release in existing_rows if not _year(release)]
    incoming_dated = [release for release in incoming_rows if _year(release)]
    incoming_yearless = [release for release in incoming_rows if not _year(release)]
    review_items: list[ReviewItem] = []
    merged_count = 0

    candidates = chain(
        ((release, False, True) for release in incoming_dated),
        ((release, True, False) for release in existing_yearless),
        ((release, False, False) for release in incoming_yearless),
    )
    for candidate, is_existing, track_addition in candidates:
        review_item, merged = _process_candidate(
            candidate, is_existing, track_addition, catalog, catalog_is_addition
        )
        if review_item is not None:
            review_items.append(review_item)
        if merged:
            merged_count += 1

    finalized = dedupe_tmdb_release_groups(catalog)
    releases = [release for release, _ in finalized]
    additions = [
        release
        for release, source_indices in finalized
        if all(catalog_is_addition[index] for index in source_indices)
    ]
    # Keep the established review contract: merged_count covers matches made in
    # the candidate loop. Proven AKA cleanup only finalizes catalog/addition
    # identity and does not retroactively change that diagnostic count.
    return ReconciliationResult(releases, additions, review_items, merged_count)


def _process_candidate(
    candidate: FelRelease,
    is_existing: bool,
    track_addition: bool,
    catalog: list[FelRelease],
    catalog_is_addition: list[bool],
) -> tuple[ReviewItem | None, bool]:
    """Match one candidate against the catalog, updating it in place.

    Returns (review_item, merged): review_item is set when the candidate
    needs human review; merged is True when it was folded into an existing
    catalog row (otherwise it was appended as a new row or sent to review).
    """
    if (
        not _year(candidate)
        and candidate.fel_evidence.evidence_type == "google-sheet-row"
        and candidate.media_type == "tv"
    ):
        if (
            candidate.movie_title == "Stranger Things"
            and candidate.fel_evidence.quote == "Stranger Things | BD FEL"
            and not (
                candidate.tmdb_id
                or candidate.imdb_id
                or candidate.bluray_url
                or candidate.release_url
                or candidate.additional_characteristics
            )
        ):
            # Grade Check C288 and D288 refer only to this disc.
            path = Path(__file__).resolve().parents[1] / "data/tv_disc_evidence.json"
            disc = json.loads(path.read_text()).get("tv/66732/season/3/disc/2", {})
            if (
                candidate.source_url
                == candidate.fel_evidence.source_url
                == disc.get("sheet")
                and disc.get("kbps") == 7388
                and "7388 kbps" in disc.get("report", "")
            ):
                print("Archived disc: Stranger Things Season 3 Disc 2 (00006.MPLS)")
                return None, True
        return ReviewItem(candidate, "missing-season"), False
    if (
        candidate.fel_evidence.evidence_type == "google-sheet-list"
        and candidate.media_type == "movie"
        and not (
            _year(candidate)
            or candidate.tmdb_id
            or candidate.imdb_id
            or candidate.bluray_url
            or candidate.release_url
        )
    ):
        title = canonical_title_key(candidate.movie_title)
        if title == "scream":
            # Both possible films are covered. Do not assign the note to either.
            if (
                candidate.source_url
                == candidate.fel_evidence.source_url
                == "https://docs.google.com/spreadsheets/d/1WiD-lECLFdOhCTW8_o9z92_-frsT-CSgo9xPuCcEpmQ/edit?usp=sharing"
                and candidate.fel_evidence.quote == "Scream | Yes"
                and not candidate.additional_characteristics
                and {
                    (r.tmdb_identity, r.imdb_id, _year(r))
                    for r in catalog
                    if canonical_title_key(r.movie_title) == title
                    and r.media_type == "movie"
                }
                == {
                    ("movie/4232", "tt0117571", "1996"),
                    ("movie/646385", "tt11245972", "2022"),
                }
            ):
                return None, True
            titles = tuple(
                r.movie_title + " (" + _year(r) + ")"
                for r in catalog
                if r.media_type == "movie"
                and canonical_title_key(r.movie_title) == title
            )
            return ReviewItem(candidate, "ambiguous-yearless-title", titles), False
        identity = _SHEET_FILMS.get(title)
        if identity:
            matches = [
                r for r in catalog if (r.tmdb_identity, r.imdb_id, _year(r)) == identity
            ]
            if len(matches) == 1:
                return None, True
            return ReviewItem(candidate, "missing-year-no-match"), False
    if url := review_disc(candidate):
        if _archived_coda_covered(candidate, catalog):
            # Count the lead without merging its metadata into Part III.
            print("Already verified: The Godfather Coda (US trilogy UHD 307780)")
            return None, True
        pending = replace(
            candidate,
            additional_characteristics={
                **candidate.additional_characteristics,
                "candidate_disc_url": url,
            },
        )
        matches = tuple(
            r.movie_title for r in catalog if r.tmdb_identity == candidate.tmdb_identity
        )
        return ReviewItem(pending, "ambiguous-edition", matches), False
    if (
        candidate.fel_evidence.evidence_type == "google-sheet-row"
        and candidate.additional_characteristics.get("disc_country") == "DE"
    ):
        return ReviewItem(candidate, "ambiguous-edition"), False
    decision = _match_candidate(candidate, catalog)
    if decision.reason:
        return (
            ReviewItem(candidate, decision.reason, decision.candidate_titles),
            False,
        )
    if decision.index is not None:
        if is_existing and catalog_is_addition[decision.index]:
            target = catalog[decision.index]
            catalog[decision.index] = replace(
                merge_releases(candidate, target), movie_title=target.movie_title
            )
            catalog_is_addition[decision.index] = False
        else:
            target = catalog[decision.index]
            catalog[decision.index] = replace(
                merge_releases(target, candidate), movie_title=target.movie_title
            )
        return None, True
    if not _year(candidate):
        return ReviewItem(candidate, "missing-year-no-match"), False
    catalog.append(candidate)
    catalog_is_addition.append(track_addition)
    return None, False


def _match_candidate(
    candidate: FelRelease, catalog: list[FelRelease]
) -> _MatchDecision:
    signal_decision = _match_by_strong_signals(candidate, catalog)
    if signal_decision is not None:
        return signal_decision
    if _year(candidate):
        return _match_by_title_year(candidate, catalog)
    return _match_by_yearless_title(candidate, catalog)


def _match_by_strong_signals(
    candidate: FelRelease, catalog: list[FelRelease]
) -> _MatchDecision | None:
    """Match by Blu-ray URL, TMDB id, or IMDb id; None if none of them hit."""
    candidate_url = canonical_url_key(candidate.bluray_url)
    url_matches = [
        index
        for index, release in enumerate(catalog)
        if candidate_url and canonical_url_key(release.bluray_url) == candidate_url
    ]
    tmdb_matches = _tmdb_id_matches(candidate, catalog)
    imdb_matches = _id_matches(candidate.imdb_id, "imdb_id", catalog)
    signal_matches = [
        matches for matches in (url_matches, tmdb_matches, imdb_matches) if matches
    ]
    if not signal_matches:
        return None

    implicated_matches = sorted(set().union(*signal_matches))
    if not _match_sets_are_connected(signal_matches):
        return _review_decision("identity-conflict", catalog, implicated_matches)
    if len(url_matches) == 1:
        return _target_decision(candidate, catalog, url_matches[0])

    common_matches = sorted(set(signal_matches[0]).intersection(*signal_matches[1:]))
    target_matches = common_matches or implicated_matches
    consistent_matches = [
        index
        for index in target_matches
        if _ids_are_consistent(candidate, catalog[index])
    ]
    if not consistent_matches:
        return _review_decision("identity-conflict", catalog, target_matches)
    consistent_matches = _without_series_id_conflicts(
        candidate, catalog, consistent_matches
    )
    if not consistent_matches:
        # Every id hit is a different season of the same series (a catalog
        # already holding several seasons matches them all); the new season
        # is fresh evidence to append, not an ambiguity to review.
        return _MatchDecision()
    if len(consistent_matches) == 1:
        return _target_decision(candidate, catalog, consistent_matches[0])

    candidate_year = _year(candidate)
    if candidate_year:
        candidate_key = canonical_key(candidate)
        narrowed = [
            index
            for index in consistent_matches
            if canonical_key(catalog[index]) == candidate_key
        ]
        if len(narrowed) == 1:
            return _target_decision(candidate, catalog, narrowed[0])
    return _review_decision("ambiguous-edition", catalog, consistent_matches)


def _match_by_title_year(
    candidate: FelRelease, catalog: list[FelRelease]
) -> _MatchDecision:
    """Match a dated candidate with no strong-signal hit by title and year."""
    candidate_key = canonical_key(candidate)
    title_year_matches = [
        index
        for index, release in enumerate(catalog)
        if canonical_key(release) == candidate_key
    ]
    if not title_year_matches:
        return _MatchDecision()
    if any(
        not _ids_are_consistent(candidate, catalog[index])
        for index in title_year_matches
    ):
        return _review_decision("identity-conflict", catalog, title_year_matches)
    if len(title_year_matches) == 1:
        return _target_decision(candidate, catalog, title_year_matches[0])
    return _review_decision("ambiguous-edition", catalog, title_year_matches)


def _match_by_yearless_title(
    candidate: FelRelease, catalog: list[FelRelease]
) -> _MatchDecision:
    """Match a yearless candidate with no strong-signal hit by title alone."""
    title_key = canonical_title_key(candidate.movie_title)
    yearless_title_matches = [
        index
        for index, release in enumerate(catalog)
        if _year(release) and canonical_title_key(release.movie_title) == title_key
    ]
    if len(yearless_title_matches) == 1:
        return _target_decision(candidate, catalog, yearless_title_matches[0])
    if len(yearless_title_matches) > 1:
        return _review_decision(
            "ambiguous-yearless-title", catalog, yearless_title_matches
        )
    return _MatchDecision()


def _target_decision(
    candidate: FelRelease,
    catalog: list[FelRelease],
    index: int,
) -> _MatchDecision:
    target = catalog[index]
    if not _ids_are_consistent(candidate, target):
        return _review_decision("identity-conflict", catalog, [index])
    # Enrichment can assign a remake's ID to a same-named original. Allow
    # adjacent festival/theatrical years, but never transfer a disc quote
    # across a larger film-year gap. TV seasons can share a series ID.
    if candidate.media_type == target.media_type == "movie":
        source_year, target_year = _year(candidate), _year(target)
        if source_year and target_year and abs(int(source_year) - int(target_year)) > 1:
            return _review_decision("identity-conflict", catalog, [index])
    # Season-conflict targets never reach here: _match_by_strong_signals
    # filters them out via _without_series_id_conflicts, and every other
    # caller matches on equal titles or a shared disc URL, where
    # _series_id_edition_conflict is False by construction.
    if _has_distinct_url(candidate, target) and not _same_release_despite_distinct_urls(
        candidate, target
    ):
        if _year(candidate):
            return _MatchDecision()
        return _review_decision("ambiguous-edition", catalog, [index])
    return _MatchDecision(index=index)


def _series_id_edition_conflict(candidate: FelRelease, target: FelRelease) -> bool:
    """Report whether shared strong ids prove only a shared series, not a disc."""
    # Every season disc of a show resolves to the same series-level TMDB and
    # IMDb ids, so a strong-id hit between two rows that both carry season
    # descriptors but name different seasons ("The Complete First Season"
    # vs "The Complete Second Season") is not evidence of the same physical
    # release -- folding them would silently swallow a new season into an
    # older one. Only *season* labels count: movie-edition wording ("Part
    # One" vs "Part 1") shares release-level ids, and blocking those would
    # leave duplicate rows for one film. A shared blu-ray.com page overrides
    # the stop signal: one disc page is one release no matter how the source
    # spelled the descriptor.
    candidate_url = canonical_url_key(candidate.bluray_url)
    if candidate_url and candidate_url == canonical_url_key(target.bluray_url):
        return False
    if canonical_title_key(candidate.movie_title) == canonical_title_key(
        target.movie_title
    ):
        return False
    if not (
        has_season_descriptor(candidate.movie_title)
        and has_season_descriptor(target.movie_title)
    ):
        return False
    # Two spellings of one season ("The Complete First Season" vs
    # "Season 1") or of one complete-series box name the same physical
    # release and may fold; an unparseable label ("The Complete Final
    # Season", a "Seasons 1-3" range) stays a conservative conflict.
    left_identity = season_identity(candidate.movie_title)
    right_identity = season_identity(target.movie_title)
    return left_identity is None or left_identity != right_identity


def _without_series_id_conflicts(
    candidate: FelRelease, catalog: list[FelRelease], matches: list[int]
) -> list[int]:
    """Drop id hits that only prove a shared series (other seasons' rows)."""
    return [
        index
        for index in matches
        if not _series_id_edition_conflict(candidate, catalog[index])
    ]


def _same_release_despite_distinct_urls(
    candidate: FelRelease, target: FelRelease
) -> bool:
    """Same canonical identity re-resolved to a different disc page."""
    # Multiple pressings of one cut share the canonical title+year, so the
    # URL difference is disc-page drift rather than a new edition -- but only
    # when a shared strong id proves both rows name the same film, or when
    # neither row has any id at all (two id-less same-title rows are
    # indistinguishable to readers, so publishing both is meaningless).
    # One-sided enrichment keeps the append path: the unresolved side may be
    # a different same-titled film whose TMDB resolution failed.
    if canonical_key(candidate) != canonical_key(target):
        return False
    if _shares_strong_id(candidate, target):
        return True
    return not _has_strong_id(candidate) and not _has_strong_id(target)


def _shares_strong_id(left: FelRelease, right: FelRelease) -> bool:
    return (bool(left.tmdb_id) and left.tmdb_identity == right.tmdb_identity) or (
        bool(left.imdb_id) and left.imdb_id == right.imdb_id
    )


def _has_strong_id(release: FelRelease) -> bool:
    return bool(release.tmdb_id or release.imdb_id)


def _id_matches(
    value: str,
    field: str,
    catalog: list[FelRelease],
) -> list[int]:
    if not value:
        return []
    return [
        index
        for index, release in enumerate(catalog)
        if getattr(release, field) == value
    ]


def _tmdb_id_matches(candidate: FelRelease, catalog: list[FelRelease]) -> list[int]:
    """TMDB id matches within one media namespace."""
    return [
        index
        for index in _id_matches(candidate.tmdb_id, "tmdb_id", catalog)
        if not _same_tmdb_id_different_media(candidate, catalog[index])
    ]


def _same_tmdb_id_different_media(left: FelRelease, right: FelRelease) -> bool:
    # TMDB movie and TV ids are independent sequences, so a movie row and a
    # TV row sharing one numeric id name two unrelated works, never one
    # identity -- even when title and year coincide too. The persisted
    # media_type field is authoritative: rows written before media typing
    # existed load as movies (release_from_dict's default), so a legacy row
    # can never bare-id-match a TV row.
    if not left.tmdb_id or left.tmdb_id != right.tmdb_id:
        return False
    return left.media_type != right.media_type


def _match_sets_are_connected(match_sets: list[list[int]]) -> bool:
    component = set(match_sets[0])
    pending = [set(matches) for matches in match_sets[1:]]
    while pending:
        overlapping = [matches for matches in pending if component & matches]
        if not overlapping:
            return False
        for matches in overlapping:
            component.update(matches)
            pending.remove(matches)
    return True


def _ids_are_consistent(left: FelRelease, right: FelRelease) -> bool:
    if _same_tmdb_id_different_media(left, right):
        return False
    return all(
        not left_value or not right_value or left_value == right_value
        for left_value, right_value in (
            (left.tmdb_id, right.tmdb_id),
            (left.imdb_id, right.imdb_id),
        )
    )


def _has_distinct_url(left: FelRelease, right: FelRelease) -> bool:
    left_url = canonical_url_key(left.bluray_url)
    right_url = canonical_url_key(right.bluray_url)
    return bool(left_url and right_url and left_url != right_url)


def _review_decision(
    reason: str,
    catalog: list[FelRelease],
    indices: list[int],
) -> _MatchDecision:
    return _MatchDecision(
        reason=reason,
        candidate_titles=tuple(catalog[index].movie_title for index in indices),
    )


def _year(release: FelRelease) -> str:
    return canonical_key(release)[1]
