#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote, unquote
from xml.etree import ElementTree

import httpx
from defusedxml.ElementTree import fromstring as defused_fromstring

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bdmv_probe import (  # noqa: E402
    REASON_PROBE_FAILED,
    REASON_PROBE_TIMEOUT,
    VERDICT_FEL,
    VERDICT_NOT_FEL,
    VERDICT_UNKNOWN,
    basic_auth_header,
    parse_propfind_files,
    probe_bdmv,
)


DEFAULT_ENV = REPO_ROOT / ".env"
# A row whose probe ended like this is tried again on the next run.
RETRY_REASONS = {REASON_PROBE_FAILED, REASON_PROBE_TIMEOUT}
SKIP_WORDS = {"repack"}
BAD_BDMV_WORDS = {"remux", "web", "webdl", "webrip", "hdrip", "hdtv"}
ENCODE_ONLY_WORDS = {"x264", "x265"}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    env = load_env(args.env)
    rows = load_rows(args.input)
    results = load_results(args.output)
    auth = basic_auth_header(env["WEBDAV_USERNAME"], env["WEBDAV_PASSWORD"])

    processed = 0
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        for row_index, row in enumerate(rows, start=1):
            if args.limit is not None and processed >= args.limit:
                break
            title = release_title(row["title"])
            existing = results.get(title)
            if existing and existing.get("status") in {"fel", "no_fel", "exhausted"}:
                continue

            outcome = process_row(row_index, title, env, auth, client, args)
            results[title] = outcome
            write_results(args.output, results)
            processed += 1
            print(
                f"row {row_index}: {title}: {outcome['status']} {outcome.get('verdict', '')}",
                flush=True,
            )

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--wait-timeout", type=float, default=1800)
    parser.add_argument("--poll-interval", type=float, default=20)
    parser.add_argument("--probe-timeout", type=float, default=75)
    return parser


def process_row(
    row_index: int,
    title: str,
    env: dict[str, str],
    auth: dict[str, str],
    client: httpx.Client,
    args: argparse.Namespace,
) -> dict[str, str]:
    candidates = hydra_bdmv_candidates(client, env, title)
    if not candidates:
        return base_result(row_index, title, status="exhausted", reason="no_hydra_bdmv_candidates")

    attempted: list[str] = []
    retry_reason = ""
    for candidate in candidates:
        attempted.append(candidate["title"])
        slot = ensure_candidate_in_nzbdav(client, env, candidate["title"], candidate["link"])
        if slot is None:
            return base_result(
                row_index,
                title,
                status="pending",
                reason="submitted_or_waiting",
                candidate=candidate["title"],
                attempted=" | ".join(attempted),
            )

        status = str(slot.get("status", "")).lower()
        if status == "failed":
            continue
        if status != "completed":
            slot = wait_for_candidate(client, env, candidate["title"], args)
            if slot is None:
                return base_result(
                    row_index,
                    title,
                    status="pending",
                    reason="waiting_for_nzbdav",
                    candidate=candidate["title"],
                    attempted=" | ".join(attempted),
                )
            if str(slot.get("status", "")).lower() == "failed":
                continue

        storage = slot.get("storage") or ""
        probe_result, used_path = probe_storage(env, auth, storage, args.probe_timeout)
        if probe_result is None or probe_result.verdict == VERDICT_UNKNOWN:
            if probe_result is not None and probe_result.reason in RETRY_REASONS:
                retry_reason = probe_result.reason
            continue
        if probe_result.verdict == VERDICT_NOT_FEL and probe_result.reason != "profile_7_mel":
            # Not confirmed MEL -- e.g. not even a Profile 7 disc (reason
            # "not_profile_7"). That's inconclusive for this movie, not
            # evidence it isn't FEL, so keep trying other candidates instead
            # of reporting a false MEL.
            continue
        verdict = "fel" if probe_result.verdict == VERDICT_FEL else "mel"
        return base_result(
            row_index,
            title,
            status="fel" if verdict == "fel" else "no_fel",
            verdict=verdict,
            reason=probe_result.reason,
            candidate=candidate["title"],
            attempted=" | ".join(attempted),
            webdav_path=used_path,
            m2ts_path=probe_result.m2ts_path,
        )

    return base_result(
        row_index,
        title,
        # "pending" rows are tried again on the next run.
        status="pending" if retry_reason else "exhausted",
        reason=retry_reason or "all_candidates_failed_or_not_exposed_bdmv",
        attempted=" | ".join(attempted),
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


def hydra_bdmv_candidates(
    client: httpx.Client, env: dict[str, str], title: str
) -> list[dict[str, str]]:
    hydra = hydra_url(env)
    queries = hydra_queries(title)
    seen: set[str] = set()
    candidates: list[dict[str, str]] = []
    years: set[str] = set()
    for query in queries:
        response = client.get(
            f"{hydra}/api",
            params={"apikey": env["HYDRA_API_KEY"], "t": "search", "q": query, "o": "xml"},
        )
        root = parse_hydra_results(response)
        for item in root.findall(".//item"):
            item_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if not item_title or not link or item_title in seen:
                continue
            if not same_movie(title, item_title):
                continue
            years.add(title_and_year(item_title)[1])
            if not is_bdmv_candidate(item_title):
                continue
            seen.add(item_title)
            candidates.append(
                {
                    "title": item_title,
                    "link": link,
                    "score": str(candidate_score(title, item_title)),
                    "size": str(newznab_size(item)),
                }
            )
    if is_ambiguous(title, years):
        return []
    return sorted(
        candidates,
        key=lambda item: (int(item["score"]), int(item["size"])),
        reverse=True,
    )


def ensure_candidate_in_nzbdav(
    client: httpx.Client, env: dict[str, str], title: str, link: str
) -> dict[str, object] | None:
    queue, history = nzbdav_slots(client, env)
    existing = find_slot(queue + history, title)
    if existing is not None:
        return existing

    nzbdav = nzbdav_url(env)
    nzb = client.get(link)
    check_response(nzb, "NZB download")
    response = client.post(
        f"{nzbdav}/api",
        params={
            "mode": "addfile",
            "nzbname": title,
            "output": "json",
            "apikey": env["WEBDAV_API_KEY"],
        },
        files={"nzbfile": (f"{title}.nzb", nzb.content, "application/x-nzb")},
        timeout=120,
    )
    data = response.json()
    if data.get("status") is not True:
        return {"status": "Failed", "name": title, "fail_message": data.get("error", "submit failed")}
    return None


def wait_for_candidate(
    client: httpx.Client, env: dict[str, str], title: str, args: argparse.Namespace
) -> dict[str, object] | None:
    deadline = time.time() + args.wait_timeout
    while time.time() < deadline:
        queue, history = nzbdav_slots(client, env)
        queued = find_slot(queue, title)
        if queued is not None:
            print(
                f"waiting: {title}: {queued.get('status')} {queued.get('percentage')}%",
                flush=True,
            )
            time.sleep(args.poll_interval)
            continue
        historical = find_slot(history, title)
        if historical is not None:
            return historical
        time.sleep(args.poll_interval)
    return None


def probe_storage(
    env: dict[str, str], auth: dict[str, str], storage: str, timeout: float
):
    if not storage.strip("/"):
        return None, ""
    webdav_base = f"{nzbdav_url(env)}/content"
    root = storage_to_webdav_path(storage)
    stream = f"{root.rstrip('/')}/BDMV/STREAM"
    if has_m2ts(propfind(stream, auth, base_url=nzbdav_url(env))):
        return (
            probe_bdmv(
                webdav_base,
                quote(stream),
                username=env["WEBDAV_USERNAME"],
                password=env["WEBDAV_PASSWORD"],
                timeout=timeout,
            ),
            stream,
        )
    root_files = propfind(root, auth, base_url=nzbdav_url(env))
    if has_m2ts(root_files) and has_bdmv_marker(root_files):
        return (
            probe_bdmv(
                webdav_base,
                quote(root),
                username=env["WEBDAV_USERNAME"],
                password=env["WEBDAV_PASSWORD"],
                timeout=timeout,
            ),
            root,
        )
    return None, root


def propfind(path: str, auth: dict[str, str], *, base_url: str):
    with httpx.Client(timeout=30) as client:
        response = client.request(
            "PROPFIND",
            f"{base_url}{quote(path.rstrip('/'))}/",
            headers={"Depth": "1", **auth},
        )
    if response.status_code != 207:
        return []
    return parse_propfind_files(response.text)


def nzbdav_slots(client: httpx.Client, env: dict[str, str]):
    nzbdav = nzbdav_url(env)
    queue = client.get(
        f"{nzbdav}/api",
        params={"mode": "queue", "output": "json", "apikey": env["WEBDAV_API_KEY"]},
    ).json()
    history = client.get(
        f"{nzbdav}/api",
        params={"mode": "history", "output": "json", "apikey": env["WEBDAV_API_KEY"]},
    ).json()
    return queue.get("queue", {}).get("slots", []), history.get("history", {}).get("slots", [])


def find_slot(slots: list[dict[str, object]], title: str):
    for slot in slots:
        if slot_name(slot) == title:
            return slot
    return None


def slot_name(slot: dict[str, object]) -> str:
    return str(slot.get("name") or slot.get("filename") or slot.get("nzb_name") or "").removesuffix(
        ".nzb"
    )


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
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in sorted(results.values(), key=lambda item: int(item.get("row_index") or 0)):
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
    return value.replace("[BD]", "").split(" – ")[0].strip()


def hydra_queries(title: str) -> list[str]:
    no_dots = " ".join(title.replace(".", " ").split())
    base = re.sub(r"-[^-]+$", "", title)
    no_group = " ".join(base.replace(".", " ").split())
    without_skip = " ".join(word for word in no_group.split() if word.lower() not in SKIP_WORDS)
    return list(dict.fromkeys([title, no_dots, no_group, without_skip]))


def words(value: str) -> list[str]:
    return re.sub(r"[^a-z0-9]+", " ", unquote(value).lower()).split()


def is_bdmv_candidate(title: str) -> bool:
    word_set = set(words(title))
    text = " ".join(words(title))
    if BAD_BDMV_WORDS & word_set:
        return False
    if ENCODE_ONLY_WORDS & word_set:
        return False
    return (
        ("bluray" in word_set or "blu ray" in text)
        and ("2160p" in word_set or "uhd" in word_set)
    )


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


def same_movie(csv_title: str, candidate: str) -> bool:
    """Whether a release is of the movie: the whole title must match, not some words of it.

    Otherwise "Home 2015" would match "Daddys.Home.2015" and "It" would match
    "It.Follows.2014", and one movie would get another one's verdict.
    """
    candidate_title, candidate_year = title_and_year(candidate)
    if not candidate_year:
        return False
    # The CSV title may have no year, or end in a number that looks like one.
    return title_and_year(csv_title) == (candidate_title, candidate_year) or (
        words(csv_title) == candidate_title
    )


def is_ambiguous(csv_title: str, years: set[str]) -> bool:
    """Whether a title matched releases of several years, which can be remakes."""
    if len(years) < 2:
        return False
    print("ambiguous_title", csv_title, " ".join(sorted(years)), flush=True)
    return True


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
    normalized = "/" + storage.strip("/")
    for prefix in ("/mnt/nzbdav/completed-symlinks/", "/mnt/data/completed-symlinks/"):
        if normalized.startswith(prefix):
            return "/content/" + normalized.removeprefix(prefix).strip("/")
    return normalized


def has_m2ts(files) -> bool:
    return any(unquote(file.path).lower().endswith(".m2ts") for file in files)


def has_bdmv_marker(files) -> bool:
    names = {unquote(file.name).lower() for file in files}
    paths = {unquote(file.path).lower().rstrip("/") for file in files}
    return bool({"index.bdmv", "movieobject.bdmv"} & names) or any(
        path.endswith("/bdmv") for path in paths
    )


if __name__ == "__main__":
    raise SystemExit(main())
