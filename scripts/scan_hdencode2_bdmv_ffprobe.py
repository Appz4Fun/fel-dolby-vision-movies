#!/usr/bin/env python3
"""For each title in a CSV file, have NZBDav fetch a Blu-ray folder and check it.

A title whose first release still has to be fetched stays pending. Run the
command again to check it.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from xml.etree import ElementTree

import httpx
from defusedxml.ElementTree import fromstring as defused_fromstring

REPO_ROOT = Path(__file__).resolve().parents[1]
for folder in (REPO_ROOT / "src", REPO_ROOT / "scripts"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from bdmv_probe import REASON_NO_MAIN_FEATURE  # noqa: E402
from mass_scan_nzbdav import (  # noqa: E402
    basic_auth,
    propfind,
    require_tools,
    scan_movie,
)
from release_titles import (  # noqa: E402
    AmbiguousTitle,
    check_one_movie,
    release_kind,
    same_movie,
    title_and_year,
    words,
)

DEFAULT_ENV = REPO_ROOT / ".env"
# A title with one of these is finished. Every other one is tried again.
DONE_STATUSES = {"fel", "no_fel", "exhausted", "skipped"}
# These say something about the release itself. Any other reason, such as a
# timeout, is a failure to read it, so the release is tried again.
FINAL_REASONS = {
    REASON_NO_MAIN_FEATURE,
    "bdmv_enhancement_stream_not_found",
    "bdmv_rpu_not_found",
    "dolby_vision_profile_unknown",
    "no_video_file_found",
    "not_profile_7",
    "profile_7_without_el",
    "remote_iso_direct_probe_unsupported",
    "rpu_el_type_unknown",
    "sparse_udf_parse_failed",
}
# Longer than this, another run is a better way to wait for an indexer.
MAX_RETRY_AFTER = 300


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    require_tools(iso_images=True)
    env = load_env(args.env)
    results = load_results(args.output)
    todo = titles_to_scan(load_rows(args.input), results)

    with httpx.Client(timeout=120, follow_redirects=True) as client:
        for row_index, title in todo[: args.limit]:
            with saved_outcome(args.output, results, row_index, title) as outcome:
                outcome.update(process_row(row_index, title, env, client, args))
            print(
                f"row {row_index}: {title}: {outcome['status']} {outcome['reason']}",
                flush=True,
            )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--wait-timeout", type=float, default=1800)
    parser.add_argument("--poll-interval", type=float, default=20)
    parser.add_argument("--probe-timeout", type=int, default=75)
    return parser


def titles_to_scan(
    rows: list[dict[str, str]], results: dict[str, dict[str, str]]
) -> list[tuple[int, str]]:
    """Return the unfinished titles, those tried least first.

    Otherwise --limit would stop at the same unfinished titles on every run.
    """
    titles: dict[str, int] = {}
    for row_index, row in enumerate(rows, start=1):
        titles.setdefault(release_title(row["title"]), row_index)
    todo = [
        (row_index, title)
        for title, row_index in titles.items()
        if results.get(title, {}).get("status") not in DONE_STATUSES
    ]
    return sorted(todo, key=lambda item: times_tried(results, item[1]))


def times_tried(results: dict[str, dict[str, str]], title: str) -> int:
    return int(results[title].get("tries") or 1) if title in results else 0


def record_outcome(
    results: dict[str, dict[str, str]], title: str, outcome: dict[str, str]
) -> None:
    results[title] = {**outcome, "tries": str(times_tried(results, title) + 1)}


@contextmanager
def saved_outcome(
    output: Path, results: dict[str, dict[str, str]], row_index: int, title: str
) -> Iterator[dict[str, str]]:
    """Save what is learned about a title, also when an error stops the run.

    The next run then starts with another title, not with the same error.
    """
    outcome = base_result(row_index, title, status="pending", reason="run_stopped")
    try:
        yield outcome
    finally:
        record_outcome(results, title, outcome)
        write_results(output, results)


def process_row(
    row_index: int,
    title: str,
    env: dict[str, str],
    client: httpx.Client,
    args: argparse.Namespace,
) -> dict[str, str]:
    queue, history = nzbdav_slots(client, env)
    try:
        candidates = find_candidates(client, env, title, {"bdmv"}, queue + history)
    except AmbiguousTitle as exc:
        return base_result(row_index, title, status="skipped", reason=str(exc))
    if not candidates:
        return base_result(
            row_index, title, status="exhausted", reason="no_hydra_bdmv_candidates"
        )

    attempted: list[str] = []
    retry_reason = ""
    unreadable: dict[str, str] | None = None

    def result(status: str, reason: str, **fields: str) -> dict[str, str]:
        return base_result(
            row_index,
            title,
            status=status,
            reason=reason,
            attempted=" | ".join(attempted),
            **fields,
        )

    for candidate in candidates:
        name = str(candidate["title"])
        attempted.append(name)
        queue, history = nzbdav_slots(client, env)
        slot = find_slot(queue + history, name)
        if slot is None:
            if unreadable:
                # Another release would only be one more download to fail the same way.
                return unreadable
            retry_reason = submit_candidate(client, env, candidate)
            if not retry_reason:
                return result("pending", "submitted_or_waiting", candidate=name)
            continue
        if not is_finished(slot):
            slot = wait_for_candidate(
                client, env, name, args.poll_interval, args.wait_timeout
            )
            if slot is None:
                return result("pending", "waiting_for_nzbdav", candidate=name)
        if has_failed(slot):
            continue

        judged = judge_download(env, slot, args.probe_timeout)
        if judged["verdict"] in {"fel", "mel"}:
            return result(
                "fel" if judged["verdict"] == "fel" else "no_fel",
                judged["reason"],
                verdict=judged["verdict"],
                candidate=name,
                webdav_path=judged["movie_path"],
                m2ts_path=judged["video_path"],
            )
        # Any other answer, such as Profile 8, says nothing about the disc.
        if judged["reason"] not in FINAL_REASONS:
            unreadable = result("pending", judged["reason"], candidate=name)

    if unreadable:
        return unreadable
    if retry_reason:
        return result("pending", retry_reason)
    return result("exhausted", "all_candidates_failed_or_not_exposed_bdmv")


def judge_download(
    env: dict[str, str], slot: dict[str, object], timeout: int
) -> dict[str, str]:
    """Check a finished download with the library scanner.

    Raises RuntimeError if the WebDAV server refuses, because every other
    release would fail the same way.
    """
    storage = str(slot.get("storage") or "")
    path = storage_to_webdav_path(storage)
    answer = {"verdict": "unknown", "reason": "", "movie_path": path, "video_path": ""}
    if not storage.strip("/"):
        # Without a folder, the search would cover every movie.
        return {**answer, "reason": "completed_without_storage"}
    base_url = nzbdav_url(env)
    auth = basic_auth(env["WEBDAV_USERNAME"], env["WEBDAV_PASSWORD"])
    try:
        propfind(base_url, auth, path, depth="0")
    except RuntimeError as exc:
        if getattr(exc.__cause__, "code", None) != 404:
            raise
        return {**answer, "reason": "webdav_folder_not_found"}
    return scan_movie(
        base_url, auth, {"movie_path": path}, timeout=timeout, max_dirs=60
    )


def hydra_url(env: dict[str, str]) -> str:
    return env["HYDRA_URL"].rstrip("/")


def nzbdav_url(env: dict[str, str]) -> str:
    return env["NZBDAV_URL"].rstrip("/")


def check_response(response: httpx.Response, what: str) -> None:
    """raise_for_status() without the URL in the message: it carries the API key."""
    if not response.is_success:
        raise RuntimeError(f"{what} failed: HTTP {response.status_code}")


def parse_hydra_results(response: httpx.Response):
    """Return the feed of a search. Hydra reports its own errors with HTTP 200."""
    check_response(response, "Hydra search")
    root = defused_fromstring(response.content)
    if root.tag == "error":
        raise RuntimeError(
            f"Hydra search failed: error {root.get('code')}: {root.get('description')}"
        )
    return root


def find_candidates(
    client: httpx.Client,
    env: dict[str, str],
    title: str,
    kinds: set[str],
    slots: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Return the movie's releases of these kinds.

    Those in NZBDav's `slots` come first, so that none is fetched needlessly,
    then Blu-ray folders, then the best. Hydra can leave out a release that it
    listed on an earlier run, so the slots are searched too.

    Raises AmbiguousTitle if the title fits several movies.
    """
    releases = hydra_releases(client, env, title)
    for slot in slots:
        names = slot_names(slot)
        if names and not releases.keys() & set(names):
            # The longest name is the one with the password.
            releases[max(names, key=len)] = ("", 0)
    releases = {
        name: found for name, found in releases.items() if same_movie(title, name)
    }
    check_one_movie(title, releases)
    candidates: list[dict[str, object]] = [
        {
            "title": name,
            "link": link,
            "score": candidate_score(title, name),
            "size": size,
            "kind": release_kind(name),
        }
        for name, (link, size) in releases.items()
        if release_kind(name) in kinds
    ]
    return sorted(
        candidates,
        key=lambda c: (
            find_slot(slots, str(c["title"])) is not None,
            c["kind"] == "bdmv",
            c["score"],
            c["size"],
        ),
        reverse=True,
    )


def hydra_releases(
    client: httpx.Client, env: dict[str, str], title: str
) -> dict[str, tuple[str, int]]:
    """Return the link and size of each release that Hydra finds."""
    releases: dict[str, tuple[str, int]] = {}
    for query in hydra_queries(title):
        response = client.get(
            f"{hydra_url(env)}/api",
            params={
                "apikey": env["HYDRA_API_KEY"],
                "t": "search",
                "q": query,
                "o": "xml",
                "cat": "2000",
                "limit": "500",
            },
        )
        for item in parse_hydra_results(response).findall(".//item"):
            name = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if name and link:
                releases.setdefault(name, (link, newznab_size(item)))
    return releases


def nzbdav_api(
    client: httpx.Client, env: dict[str, str], mode: str
) -> list[dict[str, object]]:
    """Return the slots of NZBDav's queue or history."""
    response = client.get(
        f"{nzbdav_url(env)}/api",
        params={"mode": mode, "output": "json", "apikey": env["WEBDAV_API_KEY"]},
    )
    check_response(response, f"NZBDav {mode}")
    data = response.json()
    # An error, such as a wrong key, must not look like an empty list.
    if mode not in data:
        raise RuntimeError(f"NZBDav {mode} failed: {data.get('error')}")
    return data[mode].get("slots", [])


def nzbdav_slots(client: httpx.Client, env: dict[str, str]):
    return nzbdav_api(client, env, "queue"), nzbdav_api(client, env, "history")


def submit_candidate(
    client: httpx.Client, env: dict[str, str], candidate: dict[str, object]
) -> str:
    """Send a release to NZBDav. Returns the reason if that failed, or ""."""
    title = str(candidate["title"])
    try:
        nzb = get_with_backoff(client, str(candidate["link"]), timeout=180)
    except httpx.RequestError as exc:
        print("nzb_download_failed", title, type(exc).__name__, flush=True)
        return "nzb_download_failed"
    if not nzb.is_success:
        # The indexer's answer about this release, passed on by Hydra.
        print("nzb_download_failed", title, f"HTTP {nzb.status_code}", flush=True)
        return "nzb_download_failed"
    response = client.post(
        f"{nzbdav_url(env)}/api",
        params={
            "mode": "addfile",
            "nzbname": title,
            "output": "json",
            "apikey": env["WEBDAV_API_KEY"],
        },
        files={"nzbfile": (f"{title}.nzb", nzb.content, "application/x-nzb")},
        timeout=240,
    )
    try:
        data = response.json()
    except ValueError:
        check_response(response, "NZBDav submission")
        raise RuntimeError("NZBDav submission failed: malformed answer") from None
    accepted = data.get("status") is True
    print(
        "submitted" if accepted else "rejected",
        title,
        str(data.get("error") or "")[:160],
        flush=True,
    )
    return "" if accepted else "nzbdav_rejected_submission"


def get_with_backoff(
    client: httpx.Client, url: str, *, timeout: float, attempts: int = 6
) -> httpx.Response:
    for attempt in range(1, attempts + 1):
        response = client.get(url, timeout=timeout)
        if response.status_code != 429 or attempt == attempts:
            break
        try:
            seconds = max(0.0, float(response.headers.get("retry-after", "")))
        except ValueError:
            seconds = 30 * attempt
        if seconds > MAX_RETRY_AFTER:
            break
        print("hydra_429_backoff", attempt, f"{seconds:.0f}s", flush=True)
        time.sleep(seconds)
    return response


def wait_for_candidate(
    client: httpx.Client,
    env: dict[str, str],
    title: str,
    poll_interval: float,
    wait_timeout: float,
) -> dict[str, object] | None:
    deadline = time.time() + wait_timeout
    while time.time() < deadline:
        queue, history = nzbdav_slots(client, env)
        queued = find_slot(queue, title)
        if queued is None:
            finished = find_slot(history, title)
            if finished is not None:
                return finished
        else:
            print(
                f"waiting: {title}: {queued.get('status')} {queued.get('percentage')}%",
                flush=True,
            )
        time.sleep(poll_interval)
    return None


def is_finished(slot: dict[str, object]) -> bool:
    return str(slot.get("status", "")).lower() in {"completed", "failed"}


def has_failed(slot: dict[str, object]) -> bool:
    return str(slot.get("status", "")).lower() == "failed"


def find_slot(slots: list[dict[str, object]], title: str):
    return next((slot for slot in slots if title in slot_names(slot)), None)


def slot_names(slot: dict[str, object]) -> list[str]:
    """Return the names of a download. NZBDav cuts a password from the first ones."""
    names = (slot.get(key) for key in ("name", "filename", "nzb_name"))
    return [str(name).removesuffix(".nzb") for name in names if name]


def load_env(path: Path) -> dict[str, str]:
    # Start from the process environment (covers CI/container deployments
    # that export credentials directly with no .env file), then let an
    # existing dotenv file override.
    values: dict[str, str] = dict(os.environ)
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def load_results(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["csv_title"]: row for row in csv.DictReader(handle)}


def write_results(path: Path, results: dict[str, dict[str, str]]) -> None:
    fields = [
        "row_index",
        "csv_title",
        "status",
        "verdict",
        "reason",
        "candidate",
        "attempted",
        "webdav_path",
        "m2ts_path",
        "tries",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in sorted(
            results.values(), key=lambda item: int(item.get("row_index") or 0)
        ):
            writer.writerow({field: row.get(field, "") for field in fields})


def base_result(row_index: int, title: str, **kwargs: str) -> dict[str, str]:
    result = {
        "row_index": str(row_index),
        "csv_title": title,
        "status": "",
        "verdict": "",
        "reason": "",
        "candidate": "",
        "attempted": "",
        "webdav_path": "",
        "m2ts_path": "",
    }
    result.update(kwargs)
    return result


def release_title(value: str) -> str:
    """Drop what hdencode.org adds to a title: a "[BD]" tag and the size."""
    value = value.replace("[BD]", "")
    return re.sub(r"\s+[–-]\s+[\d.,]+\s*[KMGT]i?B\s*$", "", value).strip()


def hydra_queries(title: str) -> list[str]:
    """Return the searches for a title: as given, and as release names spell it."""
    title_words, year = title_and_year(title)
    return list(dict.fromkeys([title, " ".join([*title_words, year]).strip()]))


def candidate_score(csv_title: str, candidate: str) -> int:
    csv_word_set = set(words(csv_title))
    candidate_word_set = set(words(candidate))
    score = len(csv_word_set & candidate_word_set)
    if "repack" in csv_word_set and "repack" in candidate_word_set:
        score += 5
    if candidate.lower() == csv_title.lower():
        score += 20
    return score


def newznab_size(item: ElementTree.Element) -> int:
    for attr in item.findall("{http://www.newznab.com/DTD/2010/feeds/attributes/}attr"):
        if attr.attrib.get("name") == "size":
            try:
                return int(attr.attrib.get("value") or 0)
            except ValueError:
                return 0
    return 0


def storage_to_webdav_path(storage: str) -> str:
    """Turn the folder NZBDav reports, under any mount point, into its WebDAV path."""
    path = "/" + storage.strip("/")
    for folder in ("/completed-symlinks/", "/content/"):
        if folder in path:
            return "/content/" + path.split(folder, 1)[1]
    return path


if __name__ == "__main__":
    raise SystemExit(main())
