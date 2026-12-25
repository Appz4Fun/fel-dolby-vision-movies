#!/usr/bin/env python3
"""For each title in a CSV file, have NZBDav fetch Blu-ray folders and remuxes
until one of them shows whether the movie has FEL.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from scan_hdencode2_bdmv_ffprobe import (  # noqa: E402
    DEFAULT_ENV,
    FINAL_REASONS,
    AmbiguousTitle,
    base_result,
    find_candidates,
    find_slot,
    has_failed,
    is_finished,
    judge_download,
    load_env,
    load_results,
    load_rows,
    nzbdav_slots,
    require_tools,
    saved_outcome,
    slot_names,
    submit_candidate,
    titles_to_scan,
    wait_for_candidate,
)

# These releases can't say more on another run.
FINISHED_CANDIDATES = {"failed", "unprobeable"}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.discover_only:
        require_tools(iso_images=True)
    env = load_env(args.env)
    results = load_results(args.output)
    candidate_results = load_candidate_results(args.candidate_output)
    todo = [
        (row_index, title)
        for row_index, title in titles_to_scan(load_rows(args.input), results)
        if row_index > args.start_after
    ]

    with httpx.Client(timeout=180, follow_redirects=True) as client:
        for row_index, title in todo[: args.limit]:
            print(f"row {row_index}: {title}", flush=True)
            with saved_outcome(args.output, results, row_index, title) as final:
                final.update(
                    process_row(row_index, title, env, client, args, candidate_results)
                )
            print("row_done", row_index, title, final["status"], final["reason"])
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candidate-output", type=Path, required=True)
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--start-after", type=int, default=0)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--poll-interval", type=float, default=30)
    parser.add_argument("--wait-timeout", type=float, default=7200)
    parser.add_argument("--probe-timeout", type=int, default=160)
    parser.add_argument(
        "--discover-only",
        action="store_true",
        help="Only list the releases that Hydra finds",
    )
    return parser


def process_row(
    row_index: int,
    title: str,
    env: dict[str, str],
    client: httpx.Client,
    args: argparse.Namespace,
    candidate_results: dict[str, dict[str, str]],
) -> dict[str, str]:
    queue, history = ([], []) if args.discover_only else nzbdav_slots(client, env)
    try:
        candidates = find_candidates(
            client, env, title, {"bdmv", "remux"}, queue + history
        )
    except AmbiguousTitle as exc:
        return base_result(row_index, title, status="skipped", reason=str(exc))
    if not candidates and not args.discover_only:
        return base_result(
            row_index, title, status="exhausted", reason="no_hydra_candidates"
        )

    def record(candidate: dict[str, object], **fields: str) -> None:
        """Save what is known about a release, so a later run can go on from there."""
        key = candidate_key(row_index, candidate["title"])
        known = candidate_results.get(key) or candidate_result(
            row_index=row_index,
            csv_title=title,
            candidate=candidate,
            candidate_status="discovered",
        )
        candidate_results[key] = {**known, **fields}
        write_candidate_results(args.candidate_output, candidate_results)
        if fields:
            print(*fields.values(), candidate["title"], flush=True)

    for candidate in candidates:
        record(candidate)
    if args.discover_only:
        return base_result(
            row_index,
            title,
            status="pending",
            reason="discovered_candidates_only",
            attempted=" | ".join(str(c["title"]) for c in candidates),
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
        known = candidate_results[candidate_key(row_index, name)]
        if known["candidate_status"] in FINISHED_CANDIDATES:
            continue

        queue, history = nzbdav_slots(client, env)
        slot = find_slot(queue + history, name)
        if slot is None:
            if unreadable:
                # Another release would only be one more download to fail the same way.
                return unreadable
            wait_queue_empty(client, env, args.poll_interval, args.wait_timeout)
            refused = submit_candidate(client, env, candidate)
            if refused:
                retry_reason = refused
                record(candidate, candidate_status="rejected", reason=refused)
                continue
            record(candidate, candidate_status="submitted")
        if slot is None or not is_finished(slot):
            slot = wait_for_candidate(
                client, env, name, args.poll_interval, args.wait_timeout
            )
            if slot is None:
                reason = "waiting_for_nzbdav"
                record(candidate, candidate_status="waiting", reason=reason)
                return result("pending", reason, candidate=name)
        if has_failed(slot):
            record(
                candidate,
                candidate_status="failed",
                nzbdav_status="failed",
                reason=str(slot.get("fail_message") or "")[:300],
            )
            continue

        judged = judge_download(env, slot, args.probe_timeout)
        verdict = judged["verdict"] if judged["verdict"] in {"fel", "mel"} else ""
        # Any other answer, such as Profile 8, says nothing about the disc.
        if verdict:
            status = f"probed_{verdict}"
        elif judged["reason"] in FINAL_REASONS:
            status = "unprobeable"
        else:
            status = "retry"
        record(
            candidate,
            candidate_status=status,
            nzbdav_status="completed",
            verdict=verdict,
            reason=judged["reason"],
            webdav_path=judged["movie_path"],
            probe_path=judged["video_path"],
        )
        if verdict:
            return result(
                "fel" if verdict == "fel" else "no_fel",
                judged["reason"],
                verdict=verdict,
                candidate=name,
                webdav_path=judged["movie_path"],
                m2ts_path=judged["video_path"],
            )

        if status == "retry":
            unreadable = result("pending", judged["reason"], candidate=name)

    if unreadable:
        return unreadable
    if retry_reason:
        return result("pending", retry_reason)
    return result("exhausted", "all_2160p_bdmv_remux_candidates_failed_or_unprobeable")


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
                f"{slot.get('status')} {slot.get('percentage')}% {slot_names(slot)[:1]}"
                for slot in queue[:5]
            ),
            flush=True,
        )
        time.sleep(poll_interval)
    print("waiting_queue_timeout", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
