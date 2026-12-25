#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import hashlib
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
SCRIPT_DIR = REPO_ROOT / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from bdmv_playlist import resolve_main_feature  # noqa: E402
from bdmv_probe import (  # noqa: E402
    REASON_PROBE_TIMEOUT,
    VERDICT_FEL,
    VERDICT_NOT_FEL,
    WebDavFile,
    basic_auth_header,
    classify_ffprobe_output,
)
from mass_scan_nzbdav import classify_rpu, rpu_video_ordinal  # noqa: E402
from scan_hdencode2_bdmv_ffprobe import (  # noqa: E402
    ENCODE_ONLY_WORDS,
    base_result,
    candidate_score,
    check_response,
    find_slot,
    hydra_queries,
    hydra_url,
    is_ambiguous,
    load_env,
    load_results,
    load_rows,
    newznab_size,
    nzbdav_slots,
    nzbdav_url,
    parse_hydra_results,
    probe_storage,
    propfind,
    release_title,
    same_movie,
    slot_name,
    storage_to_webdav_path,
    title_and_year,
    words,
    write_results,
)

DEFAULT_ENV = REPO_ROOT / ".env"
VIDEO_EXTS = (".mkv", ".m2ts", ".ts", ".mp4")
RETRY_REASONS = {REASON_PROBE_TIMEOUT, "rpu_extract_timeout", "rpu_extract_failed"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candidate-output", type=Path, required=True)
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--start-after", type=int, default=0)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--poll-interval", type=float, default=30)
    parser.add_argument("--wait-timeout", type=float, default=7200)
    parser.add_argument(
        "--discover-only",
        action="store_true",
        help="Query Hydra and write candidate rows without NZBDav submission/probing.",
    )
    args = parser.parse_args()

    env = load_env(args.env)
    rows = load_rows(args.input)
    results = load_results(args.output)
    candidate_results = load_candidate_results(args.candidate_output)
    auth = basic_auth_header(env["WEBDAV_USERNAME"], env["WEBDAV_PASSWORD"])
    nzbdav = nzbdav_url(env)

    processed = 0
    with httpx.Client(timeout=180, follow_redirects=True) as client:
        for row_index, row in enumerate(rows, start=1):
            if processed >= args.limit:
                break
            if row_index <= args.start_after:
                continue
            title = release_title(row["title"])
            if (results.get(title) or {}).get("verdict") in {"fel", "mel"}:
                continue

            print(f"row {row_index} {title}", flush=True)
            candidates = hydra_candidates(client, env, title, "bdmv")
            candidates.extend(hydra_candidates(client, env, title, "remux"))
            for candidate in candidates:
                key = candidate_key(row_index, candidate["title"])
                candidate_results.setdefault(
                    key,
                    candidate_result(
                        row_index=row_index,
                        csv_title=title,
                        candidate=candidate,
                        candidate_status="discovered",
                    ),
                )
            write_candidate_results(args.candidate_output, candidate_results)
            print(
                "candidate_count",
                len(candidates),
                " | ".join(f"{c['kind']}:{c['title']}" for c in candidates[:8]),
                flush=True,
            )

            attempted: list[str] = []
            final: dict[str, str] | None = None
            if args.discover_only:
                final = base_result(
                    row_index,
                    title,
                    status="pending" if candidates else "exhausted",
                    reason="discovered_candidates_only"
                    if candidates
                    else "all_2160p_bdmv_remux_candidates_failed_or_unprobeable",
                    attempted=" | ".join(str(c["title"]) for c in candidates),
                )
                results[title] = final
                write_results(args.output, results)
                print("row_discovered", row_index, title, len(candidates), flush=True)
                processed += 1
                continue

            for candidate in candidates:
                attempted.append(candidate["title"])
                key = candidate_key(row_index, candidate["title"])
                existing_candidate = candidate_results.get(key, {})
                if existing_candidate.get("candidate_status") in {
                    "probed_fel",
                    "probed_mel",
                    "failed",
                    "unprobeable",
                }:
                    if existing_candidate.get("verdict") in {"fel", "mel"}:
                        verdict = existing_candidate["verdict"]
                        final = base_result(
                            row_index,
                            title,
                            status="fel" if verdict == "fel" else "no_fel",
                            verdict=verdict,
                            reason=existing_candidate.get("reason", ""),
                            candidate=str(candidate["title"]),
                            attempted=" | ".join(attempted),
                            webdav_path=existing_candidate.get("webdav_path", ""),
                            m2ts_path=existing_candidate.get("probe_path", ""),
                        )
                        break
                    continue
                wait_queue_empty(client, env, args.poll_interval, args.wait_timeout)
                queue, history = nzbdav_slots(client, env)
                slot = find_slot(queue + history, candidate["title"])
                if slot is None:
                    accepted = submit_candidate(client, env, nzbdav, candidate)
                    if not accepted:
                        candidate_results[key] = {
                            **candidate_results[key],
                            "candidate_status": "failed",
                            "nzbdav_status": "rejected",
                            "reason": "nzbdav_rejected_submission",
                        }
                        write_candidate_results(args.candidate_output, candidate_results)
                        print("rejected", candidate["title"], flush=True)
                        continue
                    candidate_results[key] = {
                        **candidate_results[key],
                        "candidate_status": "submitted",
                    }
                    write_candidate_results(args.candidate_output, candidate_results)
                    slot = wait_candidate_done(
                        client, env, candidate["title"], args.poll_interval, args.wait_timeout
                    )
                elif str(slot.get("status", "")).lower() not in {"completed", "failed"}:
                    slot = wait_candidate_done(
                        client, env, candidate["title"], args.poll_interval, args.wait_timeout
                    )

                if not slot:
                    print("timeout", candidate["title"], flush=True)
                    candidate_results[key] = {
                        **candidate_results[key],
                        "candidate_status": "timeout",
                        "reason": "wait_candidate_done_timeout",
                    }
                    write_candidate_results(args.candidate_output, candidate_results)
                    continue
                if str(slot.get("status", "")).lower() == "failed":
                    candidate_results[key] = {
                        **candidate_results[key],
                        "candidate_status": "failed",
                        "nzbdav_status": "failed",
                        "reason": (slot.get("fail_message") or "")[:300],
                    }
                    write_candidate_results(args.candidate_output, candidate_results)
                    print(
                        "failed",
                        candidate["title"],
                        (slot.get("fail_message") or "")[:120],
                        flush=True,
                    )
                    continue

                storage = str(slot.get("storage") or "")
                if not storage.strip("/"):
                    # Without a folder, the search would cover every movie.
                    candidate_results[key] = {
                        **candidate_results[key],
                        "candidate_status": "no_storage",
                        "nzbdav_status": "completed",
                        "reason": "completed_without_storage",
                    }
                    write_candidate_results(args.candidate_output, candidate_results)
                    print("no_storage", candidate["title"], flush=True)
                    continue

                try:
                    probe_result, used_path = probe_storage(env, auth, storage, 90)
                except Exception as exc:  # noqa: BLE001 - live WebDAV failures should fall back.
                    probe_result, used_path = None, storage_to_webdav_path(storage)
                    print(
                        "bdmv_probe_error",
                        candidate["title"],
                        type(exc).__name__,
                        str(exc)[:160],
                        flush=True,
                    )
                confirmed_mel = (
                    probe_result is not None
                    and probe_result.verdict == VERDICT_NOT_FEL
                    and probe_result.reason == "profile_7_mel"
                )
                if probe_result is not None and (
                    probe_result.verdict == VERDICT_FEL or confirmed_mel
                ):
                    # Anything else (VERDICT_UNKNOWN, or VERDICT_NOT_FEL for a
                    # reason other than confirmed Profile 7 MEL, e.g.
                    # "not_profile_7") is inconclusive for this candidate --
                    # fall through to the ffprobe_path probe below instead of
                    # reporting a false MEL.
                    verdict = "fel" if probe_result.verdict == VERDICT_FEL else "mel"
                    candidate_results[key] = {
                        **candidate_results[key],
                        "candidate_status": f"probed_{verdict}",
                        "nzbdav_status": "completed",
                        "verdict": verdict,
                        "reason": probe_result.reason,
                        "webdav_path": used_path,
                        "probe_path": probe_result.m2ts_path,
                    }
                    write_candidate_results(args.candidate_output, candidate_results)
                    final = base_result(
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
                    print("bdmv_probe", verdict, candidate["title"], probe_result.reason, flush=True)
                    break
                if probe_result is not None:
                    print(
                        "bdmv_probe_unknown",
                        candidate["title"],
                        probe_result.reason,
                        flush=True,
                    )

                video = largest_video(storage_to_webdav_path(storage), auth, env=env)
                if video:
                    verdict, reason = ffprobe_path(video.path, env)
                    if verdict in {"fel", "mel"}:
                        candidate_results[key] = {
                            **candidate_results[key],
                            "candidate_status": f"probed_{verdict}",
                            "nzbdav_status": "completed",
                            "verdict": verdict,
                            "reason": reason,
                            "webdav_path": storage_to_webdav_path(storage),
                            "probe_path": clean_path(video.path),
                        }
                        write_candidate_results(args.candidate_output, candidate_results)
                        final = base_result(
                            row_index,
                            title,
                            status="fel" if verdict == "fel" else "no_fel",
                            verdict=verdict,
                            reason=reason,
                            candidate=candidate["title"],
                            attempted=" | ".join(attempted),
                            webdav_path=storage_to_webdav_path(storage),
                            m2ts_path=clean_path(video.path),
                        )
                        print("video_probe", verdict, candidate["title"], reason, flush=True)
                        break
                    print("video_unknown", candidate["title"], reason, flush=True)
                    candidate_results[key] = {
                        **candidate_results[key],
                        # These are tried again on the next run.
                        "candidate_status": "timeout"
                        if reason in RETRY_REASONS
                        else "unprobeable",
                        "nzbdav_status": "completed",
                        "reason": reason,
                        "webdav_path": storage_to_webdav_path(storage),
                        "probe_path": clean_path(video.path),
                    }
                else:
                    print(
                        "not_exposed",
                        candidate["title"],
                        storage_to_webdav_path(storage),
                        flush=True,
                    )
                    candidate_results[key] = {
                        **candidate_results[key],
                        "candidate_status": "unprobeable",
                        "nzbdav_status": "completed",
                        "reason": "completed_not_exposed_bdmv_or_video",
                        "webdav_path": storage_to_webdav_path(storage),
                    }
                write_candidate_results(args.candidate_output, candidate_results)

            if final is None:
                final = base_result(
                    row_index,
                    title,
                    status="exhausted",
                    reason="all_2160p_bdmv_remux_candidates_failed_or_unprobeable",
                    attempted=" | ".join(attempted),
                )

            results[title] = final
            write_results(args.output, results)
            print(
                "row_done",
                row_index,
                title,
                final.get("status"),
                final.get("verdict"),
                final.get("reason"),
                flush=True,
            )
            processed += 1

    print("processed", processed, flush=True)
    return 0


def candidate_fields() -> list[str]:
    return [
        "candidate_key",
        "row_index",
        "csv_title",
        "candidate_title",
        "kind",
        "score",
        "size",
        "candidate_status",
        "nzbdav_status",
        "verdict",
        "reason",
        "webdav_path",
        "probe_path",
    ]


def candidate_key(row_index: int, candidate_title: object) -> str:
    digest = hashlib.sha1(str(candidate_title).encode("utf-8")).hexdigest()[:16]
    return f"{row_index}:{digest}"


def candidate_result(
    *,
    row_index: int,
    csv_title: str,
    candidate: dict[str, object],
    candidate_status: str,
) -> dict[str, str]:
    return {
        "candidate_key": candidate_key(row_index, candidate["title"]),
        "row_index": str(row_index),
        "csv_title": csv_title,
        "candidate_title": str(candidate["title"]),
        "kind": str(candidate["kind"]),
        "score": str(candidate.get("score", "")),
        "size": str(candidate.get("size", "")),
        "candidate_status": candidate_status,
        "nzbdav_status": "",
        "verdict": "",
        "reason": "",
        "webdav_path": "",
        "probe_path": "",
    }


def load_candidate_results(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["candidate_key"]: row for row in csv.DictReader(handle)}


def write_candidate_results(path: Path, rows: dict[str, dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=candidate_fields())
        writer.writeheader()
        for row in sorted(
            rows.values(),
            key=lambda item: (
                int(item.get("row_index") or 0),
                item.get("kind", ""),
                item.get("candidate_title", ""),
            ),
        ):
            writer.writerow({field: row.get(field, "") for field in candidate_fields()})


def hydra_candidates(
    client: httpx.Client, env: dict[str, str], title: str, kind: str
) -> list[dict[str, object]]:
    hydra = hydra_url(env)
    seen: set[str] = set()
    candidates: list[dict[str, object]] = []
    years: set[str] = set()
    for query in hydra_queries(title):
        response = client.get(
            f"{hydra}/api",
            params={"apikey": env["HYDRA_API_KEY"], "t": "search", "q": query, "o": "xml"},
            timeout=90,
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
            if not candidate_matches(item_title, kind):
                continue
            seen.add(item_title)
            candidates.append(
                {
                    "title": item_title,
                    "link": link,
                    "score": candidate_score(title, item_title),
                    "size": newznab_size(item),
                    "kind": kind,
                }
            )
    if is_ambiguous(title, years):
        return []
    return sorted(candidates, key=lambda c: (int(c["score"]), int(c["size"])), reverse=True)


def candidate_matches(title: str, kind: str) -> bool:
    word_set = set(words(title))
    text = " ".join(words(title))
    if {"web", "webdl", "webrip", "hdrip", "hdtv"} & word_set:
        return False
    if ENCODE_ONLY_WORDS & word_set:
        return False
    if "2160p" not in word_set and "uhd" not in word_set:
        return False
    is_bluray = "bluray" in word_set or "blu ray" in text
    if kind == "bdmv":
        return is_bluray and "remux" not in word_set
    return "remux" in word_set or (is_bluray and "complete" not in word_set)


def wait_queue_empty(
    client: httpx.Client, env: dict[str, str], poll_interval: float, wait_timeout: float
) -> None:
    deadline = time.time() + wait_timeout
    while time.time() < deadline:
        queue, _ = nzbdav_slots(client, env)
        if not queue:
            return
        print(
            "waiting_queue",
            len(queue),
            "; ".join(
                f"{slot.get('status')} {slot.get('percentage')}% {slot_name(slot)}"
                for slot in queue[:5]
            ),
            flush=True,
        )
        time.sleep(poll_interval)
    print("waiting_queue_timeout", flush=True)


def wait_candidate_done(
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
        if queued is not None:
            print("waiting_ours", title, queued.get("status"), queued.get("percentage"), flush=True)
            time.sleep(poll_interval)
            continue
        historical = find_slot(history, title)
        if historical is not None:
            return historical
        time.sleep(poll_interval)
    return None


def submit_candidate(
    client: httpx.Client, env: dict[str, str], nzbdav: str, candidate: dict[str, object]
) -> bool:
    title = str(candidate["title"])
    nzb = get_with_backoff(client, str(candidate["link"]), timeout=180)
    check_response(nzb, "NZB download")
    data = client.post(
        f"{nzbdav}/api",
        params={
            "mode": "addfile",
            "nzbname": title,
            "output": "json",
            "apikey": env["WEBDAV_API_KEY"],
        },
        files={"nzbfile": (f"{title}.nzb", nzb.content, "application/x-nzb")},
        timeout=240,
    ).json()
    print(
        "submitted",
        candidate["kind"],
        title,
        data.get("status"),
        str(data.get("error"))[:80],
        flush=True,
    )
    return data.get("status") is True


def get_with_backoff(
    client: httpx.Client, url: str, *, timeout: float, attempts: int = 6
) -> httpx.Response:
    last_response: httpx.Response | None = None
    for attempt in range(1, attempts + 1):
        response = client.get(url, timeout=timeout)
        if response.status_code != 429:
            return response
        last_response = response
        retry_after = response.headers.get("retry-after")
        try:
            requested_sleep = float(retry_after) if retry_after else 30 * attempt
        except ValueError:
            requested_sleep = 30 * attempt
        sleep_seconds = min(300, requested_sleep)
        print("hydra_429_backoff", attempt, f"{sleep_seconds:.0f}s", flush=True)
        time.sleep(sleep_seconds)
    assert last_response is not None
    return last_response


def clean_path(path: str) -> str:
    path = unquote(path or "")
    if path.startswith(("http://", "https://")):
        path = urlparse(path).path
    return "/" + path.lstrip("/")


def largest_video(root: str, auth: dict[str, str], *, env: dict[str, str]):
    base_url = nzbdav_url(env)
    stack = [root]
    seen: set[str] = set()
    best = None
    while stack and len(seen) < 60:
        path = stack.pop(0)
        if path in seen:
            continue
        seen.add(path)
        for file in propfind(path, auth, base_url=base_url):
            file_path = clean_path(file.path)
            lowered = file_path.lower().rstrip("/")
            if any(lowered.endswith(ext) for ext in VIDEO_EXTS):
                if best is None or file.size_bytes > best.size_bytes:
                    best = file
            elif file_path.endswith("/") and len(stack) < 60:
                stack.append(file_path)
    if best is None:
        return None

    def list_files(directory: str) -> list[tuple[str, int]]:
        return [
            (clean_path(file.path), file.size_bytes)
            for file in propfind(directory, auth, base_url=base_url)
        ]

    def read_file(path: str) -> bytes:
        response = httpx.get(f"{base_url}{quote(path)}", headers=auth, timeout=45)
        check_response(response, "Playlist download")
        return response.content

    feature = resolve_main_feature(
        clean_path(best.path), best.size_bytes, list_files=list_files, read_file=read_file
    )
    if feature is None:
        return None
    path, size = feature
    return WebDavFile(quote(path), path.rsplit("/", 1)[-1], size)


_CREDENTIAL_URL_RE = re.compile(r"://[^/\s@]+:[^/\s@]+@")


def sanitize_ffprobe_error(text: str) -> str:
    return _CREDENTIAL_URL_RE.sub("://[redacted]@", text)


def ffprobe_path(path: str, env: dict[str, str]) -> tuple[str | None, str]:
    path = clean_path(path)
    parsed = urlparse(nzbdav_url(env))
    url = f"{parsed.scheme}://{parsed.netloc}{quote(path, safe='/:')}"
    headers = basic_auth_header(env["WEBDAV_USERNAME"], env["WEBDAV_PASSWORD"])
    header_lines = "".join(f"{name}: {value}\r\n" for name, value in headers.items())
    command = [
        "ffprobe",
        "-v",
        "error",
        "-headers",
        header_lines,
        "-read_intervals",
        "%+#1800",
        "-show_streams",
        "-print_format",
        "json",
        url,
    ]
    try:
        process = subprocess.run(command, capture_output=True, text=True, timeout=160)
    except subprocess.TimeoutExpired:
        return None, REASON_PROBE_TIMEOUT
    if process.returncode:
        return None, sanitize_ffprobe_error(process.stderr[-400:])
    classification = classify_ffprobe_output(process.stdout or "{}")
    if classification.verdict == VERDICT_FEL:
        return "fel", classification.reason
    if classification.verdict == VERDICT_NOT_FEL and classification.reason == "profile_7_mel":
        return "mel", classification.reason
    if classification.reason in {
        "profile_7_el_type_unknown",
        "bdmv_dual_hevc_2160p_base_1080p_el",
    } and shutil.which("dovi_tool"):
        # ffprobe rarely names the layer type, so read it from the RPU.
        rpu = classify_rpu(
            url,
            headers["Authorization"],
            timeout=160,
            video_ordinal=rpu_video_ordinal(process.stdout),
        )
        if rpu:
            verdict = rpu["verdict"] if rpu["verdict"] in {"fel", "mel"} else None
            return verdict, rpu["reason"]
    # Anything else -- VERDICT_UNKNOWN, or VERDICT_NOT_FEL for a reason other
    # than confirmed Profile 7 MEL (e.g. "not_profile_7") -- is inconclusive,
    # not evidence this candidate is MEL.
    return None, classification.reason


if __name__ == "__main__":
    raise SystemExit(main())
