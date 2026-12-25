#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import csv
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import time
from pathlib import Path
import re
import shutil
import struct
from xml.etree import ElementTree

from defusedxml.ElementTree import fromstring as defused_fromstring

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bdmv_playlist import resolve_main_feature  # noqa: E402
from bdmv_probe import (  # noqa: E402
    REASON_NO_MAIN_FEATURE,
    REASONS_TO_READ_RPU,
    classify_ffprobe_output,
)
from sparse_udf import (  # noqa: E402
    HttpRangeReader,
    RangeResponse,
    SparseRangeError,
    SparseUdfParseError,
    SparseUdfUnavailable,
    probe_udf_bdmv,
)


DEFAULT_ENV = REPO_ROOT / ".env"
VIDEO_EXTS = (".m2ts", ".mkv", ".mp4", ".ts", ".iso")
LOCAL_COMPLETED_ROOTS = tuple(
    Path(path)
    for path in os.environ.get("NZBDAV_LOCAL_COMPLETED_ROOTS", "").split(":")
    if path
) or (Path("/tmp/nzbdav/completed"),)
CSV_FIELDS = [
    "index",
    "title",
    "verdict",
    "reason",
    "movie_path",
    "video_path",
    "video_size_bytes",
    "stream_url",
    "summary",
    "error",
]
DEFAULT_RETRY_TIMEOUTS = [30, 60, 120, 240]
TIMEOUT_LIKE_REASONS = {"TimeoutExpired", "rpu_extract_timeout"}
ISO_SAMPLE_BYTES = (
    1 * 1024 * 1024,
    4 * 1024 * 1024,
    16 * 1024 * 1024,
    64 * 1024 * 1024,
    256 * 1024 * 1024,
)
BDMV_SAMPLE_BYTES = 8 * 1024 * 1024


def main() -> int:
    args = parse_args()
    base_url, auth_header = webdav_login(args)

    if args.enumerate:
        movies = enumerate_movies(base_url, auth_header, args.root)
        with args.enumerate.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["index", "title", "movie_path"])
            writer.writeheader()
            for index, path in enumerate(movies, start=1):
                writer.writerow(
                    {
                        "index": index,
                        "title": path.rstrip("/").rsplit("/", 1)[-1],
                        "movie_path": path,
                    }
                )
        return 0

    require_tools()
    if args.retry_timeouts is not None:
        return retry_timeouts(args)

    if not args.input or not args.output:
        raise SystemExit("--input and --output are required unless --enumerate is used")

    with args.input.open(newline="") as handle:
        rows = list(csv.DictReader(handle))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in rows:
            result = scan_movie(
                base_url,
                auth_header,
                row,
                timeout=args.timeout,
                max_dirs=args.max_dirs,
                reuse_video_path=args.reuse_video_path,
            )
            writer.writerow(result)
            handle.flush()
            print(
                f"{row.get('index')}: {row.get('title')}: {result['verdict']} {result['reason']}",
                flush=True,
            )
    return 0


def webdav_login(args: argparse.Namespace) -> tuple[str, str]:
    """Return the server's URL and the Authorization header for it."""
    env = load_env(args.env)
    base_url = args.base_url or env.get("WEBDAV_URL") or env.get("NZBDAV_URL")
    if not base_url:
        raise SystemExit(
            "--base-url or WEBDAV_URL/NZBDAV_URL (env or --env file) is required"
        )
    return base_url.rstrip("/"), basic_auth(
        env["WEBDAV_USERNAME"], env["WEBDAV_PASSWORD"]
    )


def require_tools() -> None:
    """Stop before a missing program turns every movie into an unknown."""
    missing = [
        tool for tool in ("ffprobe", "ffmpeg", "dovi_tool") if not shutil.which(tool)
    ]
    if missing:
        raise SystemExit(f"Install these programs first: {', '.join(missing)}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--base-url")
    parser.add_argument(
        "--root",
        default="/completed-symlinks/movies/",
        help="Folder whose subfolders --enumerate lists. Default: %(default)s",
    )
    parser.add_argument("--enumerate", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--timeout", type=int, default=15)
    parser.add_argument("--max-dirs", type=int, default=120)
    parser.add_argument("--reuse-video-path", action="store_true")
    parser.add_argument("--retry-timeouts", nargs="*", type=int, metavar="SECONDS")
    parser.add_argument("--workers", type=int, default=20)
    parser.add_argument("--work-dir", type=Path, default=Path(".mass_scan_retry"))
    return parser.parse_args()


def load_env(path: Path) -> dict[str, str]:
    # Start from the process environment (covers CI/container deployments
    # that export credentials directly with no .env file), then let an
    # existing dotenv file override.
    env: dict[str, str] = dict(os.environ)
    if path.exists():
        for line in path.read_text().splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            env[key] = value.strip().strip('"').strip("'")
    return env


def retry_timeouts(args: argparse.Namespace) -> int:
    timeouts = args.retry_timeouts or DEFAULT_RETRY_TIMEOUTS
    input_path = args.input or Path("mass_scan_results.csv")
    output_path = args.output or input_path
    args.work_dir.mkdir(parents=True, exist_ok=True)

    rows = read_csv(input_path)
    for round_index, timeout in enumerate(timeouts, start=1):
        timeout_rows = [row for row in rows if is_timeout_like(row)]
        print(
            f"round {round_index}: timeout={timeout}s timeout_rows={len(timeout_rows)}",
            flush=True,
        )
        if not timeout_rows:
            write_csv(output_path, rows)
            return 0

        shard_paths = write_retry_shards(
            timeout_rows, args.workers, args.work_dir, round_index
        )
        result_paths = [
            args.work_dir / f"round_{round_index:02d}_result_{i:02d}.csv"
            for i in range(1, len(shard_paths) + 1)
        ]
        run_retry_shards(
            shard_paths,
            result_paths,
            timeout,
            args.work_dir,
            round_index,
            env_path=args.env,
            base_url=args.base_url,
        )

        replacements: dict[str, dict[str, str]] = {}
        for result_path in result_paths:
            for result in read_csv(result_path):
                replacements[result["index"]] = result
        rows = [replacements.get(row["index"], row) for row in rows]
        rows.sort(key=lambda row: int(row["index"]))
        backup = output_path.with_suffix(
            output_path.suffix + f".before-timeout-retry-{round_index:02d}"
        )
        if output_path.exists():
            backup.write_bytes(output_path.read_bytes())
        write_csv(output_path, rows)
        remaining = sum(1 for row in rows if is_timeout_like(row))
        print(f"round {round_index}: remaining_timeout_rows={remaining}", flush=True)

    remaining = sum(1 for row in rows if is_timeout_like(row))
    return 0 if remaining == 0 else 2


def is_timeout_like(row: dict[str, str]) -> bool:
    return row.get("verdict") == "unknown" and row.get("reason") in TIMEOUT_LIKE_REASONS


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in CSV_FIELDS})


def write_retry_shards(
    rows: list[dict[str, str]], workers: int, work_dir: Path, round_index: int
) -> list[Path]:
    shard_count = min(max(1, workers), len(rows))
    paths: list[Path] = []
    for shard_index in range(shard_count):
        shard_rows = rows[shard_index::shard_count]
        path = work_dir / f"round_{round_index:02d}_shard_{shard_index + 1:02d}.csv"
        write_csv(path, shard_rows)
        paths.append(path)
    return paths


def run_retry_shards(
    shard_paths: list[Path],
    result_paths: list[Path],
    timeout: int,
    work_dir: Path,
    round_index: int,
    *,
    env_path: Path,
    base_url: str | None,
) -> None:
    processes = []
    for worker_index, (shard_path, result_path) in enumerate(
        zip(shard_paths, result_paths, strict=True), start=1
    ):
        log = (
            work_dir / f"round_{round_index:02d}_worker_{worker_index:02d}.log"
        ).open("w")
        command = [
            sys.executable,
            str(Path(__file__)),
            "--input",
            str(shard_path),
            "--output",
            str(result_path),
            "--timeout",
            str(timeout),
            "--reuse-video-path",
            "--env",
            str(env_path),
        ]
        if base_url:
            command.extend(["--base-url", base_url])
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        processes.append((worker_index, process, log))
        print(
            f"round {round_index}: started worker {worker_index:02d} pid {process.pid}",
            flush=True,
        )

    failures: list[tuple[int, int]] = []
    while processes:
        still_running = []
        for worker_index, process, log in processes:
            returncode = process.poll()
            if returncode is None:
                still_running.append((worker_index, process, log))
                continue
            log.close()
            print(
                f"round {round_index}: finished worker {worker_index:02d} rc {returncode}",
                flush=True,
            )
            if returncode != 0:
                failures.append((worker_index, returncode))
        processes = still_running
        if processes:
            print(f"round {round_index}: running {len(processes)} workers", flush=True)
            time.sleep(30)
    if failures:
        raise RuntimeError(f"retry worker failures: {failures}")


def basic_auth(username: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode(
        "ascii"
    )


def enumerate_movies(base_url: str, auth_header: str, root: str) -> list[str]:
    entries = propfind(base_url, auth_header, root, depth="1")
    movies = []
    root_clean = clean_path(root).rstrip("/")
    for entry in entries:
        path = clean_path(entry["path"])
        if path.rstrip("/") == root_clean:
            continue
        if entry["is_dir"] and not path.rstrip("/").rsplit("/", 1)[-1].startswith("."):
            movies.append(path if path.endswith("/") else f"{path}/")
    return sorted(dict.fromkeys(movies))


def scan_movie(
    base_url: str,
    auth_header: str,
    row: dict[str, str],
    *,
    timeout: int,
    max_dirs: int,
    reuse_video_path: bool = False,
) -> dict[str, str]:
    movie_path = row["movie_path"]
    scan_path = movie_path.replace("/completed-symlinks/", "/content/", 1)
    output = {field: "" for field in CSV_FIELDS}
    output.update(
        {
            "index": row.get("index", ""),
            "title": row.get("title", ""),
            "movie_path": movie_path,
        }
    )
    try:
        local_video = find_local_media(scan_path)
        if local_video is not None:
            local_video = local_main_feature(local_video)
            if local_video is None:
                output.update({"verdict": "unknown", "reason": REASON_NO_MAIN_FEATURE})
                return output
            output.update(
                {
                    "video_path": str(local_video["path"]),
                    "video_size_bytes": str(local_video["size"]),
                    "stream_url": str(local_video["path"]),
                }
            )
            result = probe_local_media(local_video["path"], timeout=timeout)
            if result:
                output.update(result)
                return output
        video = None
        if reuse_video_path and row.get("video_path") and row.get("video_size_bytes"):
            video = {"path": row["video_path"], "size": int(row["video_size_bytes"])}
        if video is None:
            video = find_largest_video(
                base_url, auth_header, scan_path, max_dirs=max_dirs
            )
        if not video:
            output.update({"verdict": "unknown", "reason": "no_video_file_found"})
            return output
        video = remote_main_feature(base_url, auth_header, video)
        if video is None:
            output.update({"verdict": "unknown", "reason": REASON_NO_MAIN_FEATURE})
            return output
        stream_url = join_url(base_url, video["path"])
        if str(video["path"]).lower().endswith(".iso"):
            iso_result = probe_iso_video(
                stream_url,
                auth_header,
                image_size=int(video["size"]),
                timeout=timeout,
            )
            output.update(
                {
                    "video_path": str(video["path"]),
                    "video_size_bytes": str(video["size"]),
                    "stream_url": stream_url,
                }
            )
            if iso_result:
                output.update(iso_result)
                return output
            output.update(
                {"verdict": "unknown", "reason": "remote_iso_direct_probe_unsupported"}
            )
            return output
        if str(video["path"]).lower().endswith(".m2ts"):
            bdmv_result = probe_remote_bdmv_stream(
                stream_url,
                auth_header,
                stream_size=int(video["size"]),
                timeout=timeout,
            )
            output.update(
                {
                    "video_path": video["path"],
                    "video_size_bytes": str(video["size"]),
                    "stream_url": stream_url,
                }
            )
            output.update(bdmv_result)
            return output
        command = [
            "ffprobe",
            "-hide_banner",
            "-read_intervals",
            "%+#1800",
            "-show_streams",
            "-print_format",
            "json",
            "-headers",
            f"Authorization: {auth_header}\r\n",
            stream_url,
        ]
        proc = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
        output.update(
            {
                "video_path": video["path"],
                "video_size_bytes": str(video["size"]),
                "stream_url": stream_url,
            }
        )
        if proc.returncode != 0:
            output.update(
                {
                    "verdict": "unknown",
                    "reason": "ffprobe_failed",
                    "error": sanitize_error((proc.stderr or "")[-500:]),
                }
            )
            return output
        classification = classify_ffprobe_output(proc.stdout)
        if classification.reason in REASONS_TO_READ_RPU:
            rpu = classify_rpu(
                stream_url,
                auth_header,
                timeout=timeout,
                video_ordinal=rpu_video_ordinal(proc.stdout),
            )
            if rpu:
                output.update(
                    {
                        "verdict": rpu["verdict"],
                        "reason": rpu["reason"],
                        "summary": rpu["summary"],
                        "error": rpu.get("error", ""),
                    }
                )
                return output
        output.update(
            {
                "verdict": "mel"
                if classification.reason == "profile_7_mel"
                else classification.verdict,
                "reason": classification.reason,
                "summary": compact_summary(classification.summary),
            }
        )
        if output["verdict"] == "not_fel" and classification.reason in {
            "profile_7_mel",
            "not_profile_7",
        }:
            output["verdict"] = (
                "mel" if classification.reason == "profile_7_mel" else "not_fel"
            )
        return output
    except Exception as exc:
        output.update(
            {
                "verdict": "unknown",
                "reason": type(exc).__name__,
                "error": sanitize_error(str(exc)),
            }
        )
        return output


def find_largest_video(
    base_url: str, auth_header: str, root: str, *, max_dirs: int
) -> dict[str, object] | None:
    queue = [root]
    seen: set[str] = set()
    best: dict[str, object] | None = None
    while queue and len(seen) < max_dirs:
        path = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        for entry in propfind(base_url, auth_header, path, depth="1"):
            entry_path = clean_path(entry["path"])
            if entry_path.rstrip("/") == path.rstrip("/"):
                continue
            lowered = entry_path.lower().rstrip("/")
            if entry["is_dir"]:
                queue.append(
                    entry_path if entry_path.endswith("/") else f"{entry_path}/"
                )
            elif lowered.endswith(VIDEO_EXTS):
                if best is None or int(entry["size"]) > int(best["size"]):
                    best = {"path": entry_path, "size": int(entry["size"])}
    return best


def remote_main_feature(
    base_url: str, auth_header: str, video: dict[str, object]
) -> dict[str, object] | None:
    def list_files(directory: str) -> list[tuple[str, int]]:
        return [
            (entry["path"], int(entry["size"]))
            for entry in propfind(base_url, auth_header, directory, depth="1")
        ]

    def read_file(path: str) -> bytes:
        request = urllib.request.Request(
            join_url(base_url, path), headers={"Authorization": auth_header}
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()

    feature = resolve_main_feature(
        str(video["path"]),
        int(video["size"]),
        list_files=list_files,
        read_file=read_file,
    )
    return {"path": feature[0], "size": feature[1]} if feature else None


def local_main_feature(video: dict[str, object]) -> dict[str, object] | None:
    def list_files(directory: str) -> list[tuple[str, int]]:
        path = Path(directory)
        if not path.is_dir():
            return []
        return [
            (str(entry), entry.stat().st_size)
            for entry in path.iterdir()
            if entry.is_file()
        ]

    feature = resolve_main_feature(
        str(video["path"]),
        int(video["size"]),
        list_files=list_files,
        read_file=lambda path: Path(path).read_bytes(),
    )
    return {"path": Path(feature[0]), "size": feature[1]} if feature else None


def find_local_media(scan_path: str) -> dict[str, object] | None:
    relative = scan_path.replace("/content/", "", 1).strip("/")
    for root in LOCAL_COMPLETED_ROOTS:
        candidate = root / relative
        if candidate.is_file() and candidate.suffix.lower() in VIDEO_EXTS:
            return {"path": candidate, "size": candidate.stat().st_size}
        if candidate.is_dir():
            best = find_largest_local_video(candidate)
            if best is not None:
                return best
    return None


def find_largest_local_video(root: Path) -> dict[str, object] | None:
    best: dict[str, object] | None = None
    for candidate in root.rglob("*"):
        if not candidate.is_file():
            continue
        if candidate.suffix.lower() not in VIDEO_EXTS:
            continue
        size = candidate.stat().st_size
        if best is None or size > int(best["size"]):
            best = {"path": candidate, "size": size}
    return best


def rpu_video_ordinal(ffprobe_output: str) -> int:
    """Return which video stream carries the RPU: the enhancement layer if separate."""
    return next(iter(enhancement_video_ordinals(json.loads(ffprobe_output))), 0)


def classify_rpu(
    stream_url: str, auth_header: str, *, timeout: int, video_ordinal: int = 0
) -> dict[str, str] | None:
    with tempfile.TemporaryDirectory() as temp_dir:
        rpu_path = Path(temp_dir) / "rpu.bin"
        ffmpeg = subprocess.Popen(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-headers",
                f"Authorization: {auth_header}\r\n",
                "-i",
                stream_url,
                "-map",
                f"0:v:{video_ordinal}",
                "-c",
                "copy",
                "-frames:v",
                "3",
                "-f",
                "hevc",
                "-",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            extract = subprocess.run(
                [
                    "dovi_tool",
                    "extract-rpu",
                    "-",
                    "--rpu-out",
                    str(rpu_path),
                    "--limit",
                    "3",
                ],
                stdin=ffmpeg.stdout,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=timeout,
                check=False,
            )
            if ffmpeg.stdout:
                ffmpeg.stdout.close()
            ffmpeg_stderr = (ffmpeg.stderr.read() if ffmpeg.stderr else b"").decode(
                "utf-8", "replace"
            )
            ffmpeg_return = ffmpeg.wait(timeout=10)
        except subprocess.TimeoutExpired:
            ffmpeg.kill()
            for pipe in (ffmpeg.stdout, ffmpeg.stderr):
                if pipe:
                    pipe.close()
            ffmpeg.wait(timeout=10)
            return {
                "verdict": "unknown",
                "reason": "rpu_extract_timeout",
                "summary": "",
                "error": "dovi_tool extract-rpu timed out",
            }

        if extract.returncode != 0 or ffmpeg_return != 0 or not rpu_path.exists():
            error = (extract.stderr or extract.stdout or ffmpeg_stderr or "")[-500:]
            return {
                "verdict": "unknown",
                "reason": "rpu_extract_failed",
                "summary": "",
                "error": sanitize_error(error),
            }

        info = subprocess.run(
            ["dovi_tool", "info", "-i", str(rpu_path), "-f", "0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
        if info.returncode != 0:
            return {
                "verdict": "unknown",
                "reason": "rpu_info_failed",
                "summary": "",
                "error": sanitize_error((info.stderr or info.stdout or "")[-500:]),
            }

        payload_text = info.stdout[info.stdout.find("{") :]
        try:
            payload = json.loads(payload_text)
        except json.JSONDecodeError:
            return {
                "verdict": "unknown",
                "reason": "rpu_info_parse_failed",
                "summary": info.stdout[-1000:],
                "error": sanitize_error(info.stderr[-500:]),
            }

        el_type = str(payload.get("el_type") or "").lower()
        if el_type == "fel":
            return {
                "verdict": "fel",
                "reason": "rpu_profile_7_fel",
                "summary": compact_rpu_summary(payload),
            }
        if el_type == "mel":
            return {
                "verdict": "mel",
                "reason": "rpu_profile_7_mel",
                "summary": compact_rpu_summary(payload),
            }
        return {
            "verdict": "unknown",
            "reason": "rpu_el_type_unknown",
            "summary": compact_rpu_summary(payload),
        }


def probe_iso_video(
    stream_url: str,
    auth_header: str,
    *,
    image_size: int,
    timeout: int,
) -> dict[str, str]:
    try:
        reader = HttpRangeReader.for_http(
            stream_url,
            image_size=image_size,
            auth_header=auth_header,
            timeout=min(max(timeout, 15), 30),
            attempts=4,
        )
        udf_result = probe_udf_bdmv(reader, sample_bytes=BDMV_SAMPLE_BYTES)
    except SparseUdfUnavailable as exc:
        return {
            "verdict": "unknown",
            "reason": "sparse_udf_unavailable",
            "summary": "",
            "error": sanitize_error(str(exc)),
        }
    except SparseRangeError as exc:
        return {
            "verdict": "unknown",
            "reason": "sparse_udf_range_failed",
            "summary": "",
            "error": sanitize_error(str(exc)),
        }
    except SparseUdfParseError as exc:
        return {
            "verdict": "unknown",
            "reason": "sparse_udf_parse_failed",
            "summary": "",
            "error": sanitize_error(str(exc)),
        }

    with tempfile.TemporaryDirectory() as temp_dir:
        sample_path = Path(temp_dir) / Path(udf_result.path).name
        sample_path.write_bytes(udf_result.sample)
        result = classify_bdmv_sample(sample_path, timeout=timeout)
    metrics = (
        f"sparse_udf path={udf_result.path} lba={udf_result.lba} "
        f"requests={udf_result.request_count} "
        f"fetched_bytes={udf_result.fetched_bytes}"
    )
    result["summary"] = " | ".join(
        value for value in (metrics, result.get("summary", "")) if value
    )
    return result


def local_range_fetcher(path: Path):
    def fetch(start: int, end: int) -> RangeResponse:
        length = end - start + 1
        with path.open("rb") as handle:
            handle.seek(start)
            body = handle.read(length)
        return RangeResponse(
            status=206,
            content_range=f"bytes {start}-{end}/{path.stat().st_size}",
            body=body,
        )

    return fetch


def probe_local_iso(path: Path, *, timeout: int) -> dict[str, str] | None:
    try:
        reader = HttpRangeReader(
            str(path),
            image_size=path.stat().st_size,
            fetch=local_range_fetcher(path),
        )
        udf_result = probe_udf_bdmv(reader, sample_bytes=BDMV_SAMPLE_BYTES)
    except SparseUdfUnavailable as exc:
        return {
            "verdict": "unknown",
            "reason": "sparse_udf_unavailable",
            "summary": "",
            "error": sanitize_error(str(exc)),
        }
    except SparseRangeError as exc:
        return {
            "verdict": "unknown",
            "reason": "sparse_udf_range_failed",
            "summary": "",
            "error": sanitize_error(str(exc)),
        }
    except SparseUdfParseError as exc:
        return {
            "verdict": "unknown",
            "reason": "sparse_udf_parse_failed",
            "summary": "",
            "error": sanitize_error(str(exc)),
        }

    with tempfile.TemporaryDirectory() as temp_dir:
        sample_path = Path(temp_dir) / Path(udf_result.path).name
        sample_path.write_bytes(udf_result.sample)
        result = classify_bdmv_sample(sample_path, timeout=timeout)
    metrics = (
        f"sparse_udf path={udf_result.path} lba={udf_result.lba} "
        f"requests={udf_result.request_count} "
        f"fetched_bytes={udf_result.fetched_bytes}"
    )
    result["summary"] = " | ".join(
        value for value in (metrics, result.get("summary", "")) if value
    )
    return result


def probe_remote_bdmv_stream(
    stream_url: str,
    auth_header: str,
    *,
    stream_size: int,
    timeout: int,
) -> dict[str, str]:
    try:
        reader = HttpRangeReader.for_http(
            stream_url,
            image_size=stream_size,
            auth_header=auth_header,
            timeout=min(max(timeout, 15), 30),
            attempts=4,
        )
        sample = reader.read(0, min(BDMV_SAMPLE_BYTES, stream_size))
    except SparseRangeError as exc:
        return {
            "verdict": "unknown",
            "reason": "sparse_bdmv_range_failed",
            "summary": "",
            "error": sanitize_error(str(exc)),
        }

    with tempfile.TemporaryDirectory() as temp_dir:
        sample_path = Path(temp_dir) / "sample.m2ts"
        sample_path.write_bytes(sample)
        result = classify_bdmv_sample(sample_path, timeout=timeout)
    metrics = (
        f"sparse_bdmv requests={reader.request_count} "
        f"fetched_bytes={reader.fetched_bytes}"
    )
    result["summary"] = " | ".join(
        value for value in (metrics, result.get("summary", "")) if value
    )
    return result


def probe_local_media(path: Path, *, timeout: int) -> dict[str, str] | None:
    if path.suffix.lower() == ".m2ts":
        return classify_bdmv_sample(path, timeout=timeout)
    if path.suffix.lower() == ".iso":
        return probe_local_iso(path, timeout=timeout)
    command = [
        "ffprobe",
        "-hide_banner",
        "-probesize",
        "1M",
        "-analyzeduration",
        "1M",
        "-read_intervals",
        "%+#1",
        "-show_streams",
        "-print_format",
        "json",
        str(path),
    ]
    proc = subprocess.run(
        command, capture_output=True, text=True, timeout=timeout, check=False
    )
    if proc.returncode != 0:
        return {
            "verdict": "unknown",
            "reason": "ffprobe_failed",
            "summary": "",
            "error": sanitize_error((proc.stderr or "")[-500:]),
        }
    classification = classify_ffprobe_output(proc.stdout)
    if classification.reason in REASONS_TO_READ_RPU:
        rpu = classify_rpu_local(path, timeout=timeout)
        if rpu:
            return rpu
    verdict = (
        "mel" if classification.reason == "profile_7_mel" else classification.verdict
    )
    if verdict == "not_fel" and classification.reason in {
        "profile_7_mel",
        "not_profile_7",
    }:
        verdict = "mel" if classification.reason == "profile_7_mel" else "not_fel"
    return {
        "verdict": verdict,
        "reason": classification.reason,
        "summary": compact_summary(classification.summary),
    }


def enhancement_video_ordinals(payload: dict[str, object]) -> list[int]:
    ordinals: list[int] = []
    video_ordinal = 0
    for stream in payload.get("streams", []):
        if not isinstance(stream, dict) or stream.get("codec_type") != "video":
            continue
        codec_name = str(stream.get("codec_name") or "").lower()
        height = parse_int(str(stream.get("height") or "0"))
        if codec_name == "hevc" and 1000 <= height <= 1200:
            ordinals.append(video_ordinal)
        video_ordinal += 1
    return ordinals


def classify_bdmv_sample(
    path: Path,
    *,
    timeout: int,
    runner=subprocess.run,
) -> dict[str, str]:
    probe = runner(
        [
            "ffprobe",
            "-hide_banner",
            "-probesize",
            "8M",
            "-analyzeduration",
            "8M",
            "-show_streams",
            "-print_format",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if probe.returncode != 0:
        return {
            "verdict": "unknown",
            "reason": "bdmv_ffprobe_failed",
            "summary": "",
            "error": sanitize_error((probe.stderr or probe.stdout or "")[-500:]),
        }
    try:
        payload = json.loads(probe.stdout)
    except json.JSONDecodeError:
        return {
            "verdict": "unknown",
            "reason": "bdmv_ffprobe_parse_failed",
            "summary": "",
            "error": sanitize_error((probe.stdout or "")[-500:]),
        }

    ordinals = enhancement_video_ordinals(payload)
    if not ordinals:
        return {
            "verdict": "unknown",
            "reason": "bdmv_enhancement_stream_not_found",
            "summary": compact_summary(probe.stdout),
            "error": "",
        }

    last_error = ""
    for ordinal in ordinals:
        with tempfile.TemporaryDirectory() as temp_dir:
            hevc_path = Path(temp_dir) / "enhancement.hevc"
            rpu_path = Path(temp_dir) / "rpu.bin"
            demux = runner(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(path),
                    "-map",
                    f"0:v:{ordinal}",
                    "-c",
                    "copy",
                    "-frames:v",
                    "12",
                    "-f",
                    "hevc",
                    str(hevc_path),
                ],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            if demux.returncode != 0:
                last_error = demux.stderr or demux.stdout or ""
                continue
            extract = runner(
                [
                    "dovi_tool",
                    "extract-rpu",
                    "-i",
                    str(hevc_path),
                    "--rpu-out",
                    str(rpu_path),
                    "--limit",
                    "12",
                ],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            if extract.returncode != 0 or not rpu_path.exists():
                last_error = extract.stderr or extract.stdout or ""
                continue
            info = runner(
                ["dovi_tool", "info", "-i", str(rpu_path), "-f", "0"],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            if info.returncode != 0:
                last_error = info.stderr or info.stdout or ""
                continue
            payload_text = info.stdout[info.stdout.find("{") :]
            try:
                rpu_payload = json.loads(payload_text)
            except json.JSONDecodeError:
                last_error = info.stdout
                continue
            el_type = str(rpu_payload.get("el_type") or "").lower()
            if el_type in {"fel", "mel"}:
                return {
                    "verdict": el_type,
                    "reason": f"rpu_profile_7_{el_type}",
                    "summary": compact_rpu_summary(rpu_payload),
                    "error": "",
                }

    return {
        "verdict": "unknown",
        "reason": "bdmv_rpu_not_found",
        "summary": compact_summary(probe.stdout),
        "error": sanitize_error(last_error[-500:]),
    }


def classify_rpu_local(path: Path, *, timeout: int) -> dict[str, str] | None:
    with tempfile.TemporaryDirectory() as temp_dir:
        rpu_path = Path(temp_dir) / "rpu.bin"
        extract = subprocess.run(
            [
                "dovi_tool",
                "extract-rpu",
                "-i",
                str(path),
                "--rpu-out",
                str(rpu_path),
                "--limit",
                "3",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
        if extract.returncode != 0 or not rpu_path.exists():
            return {
                "verdict": "unknown",
                "reason": "rpu_extract_failed",
                "summary": "",
                "error": sanitize_error(
                    (extract.stderr or extract.stdout or "")[-500:]
                ),
            }
        info = subprocess.run(
            ["dovi_tool", "info", "-i", str(rpu_path), "-f", "0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
        if info.returncode != 0:
            return {
                "verdict": "unknown",
                "reason": "rpu_info_failed",
                "summary": "",
                "error": sanitize_error((info.stderr or info.stdout or "")[-500:]),
            }
        payload_text = info.stdout[info.stdout.find("{") :]
        try:
            payload = json.loads(payload_text)
        except json.JSONDecodeError:
            return {
                "verdict": "unknown",
                "reason": "rpu_info_parse_failed",
                "summary": info.stdout[-1000:],
                "error": sanitize_error(info.stderr[-500:]),
            }
        el_type = str(payload.get("el_type") or "").lower()
        if el_type == "fel":
            return {
                "verdict": "fel",
                "reason": "rpu_profile_7_fel",
                "summary": compact_rpu_summary(payload),
            }
        if el_type == "mel":
            return {
                "verdict": "mel",
                "reason": "rpu_profile_7_mel",
                "summary": compact_rpu_summary(payload),
            }
        return {
            "verdict": "unknown",
            "reason": "rpu_el_type_unknown",
            "summary": compact_rpu_summary(payload),
        }


def download_remote_file(
    stream_url: str,
    auth_header: str,
    destination: Path,
    *,
    timeout: int,
    max_bytes: int | None = None,
) -> str:
    if shutil.which("curl"):
        command = [
            "curl",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--header",
            f"Authorization: {auth_header}",
            "--max-time",
            str(max(timeout, 60)),
        ]
        if max_bytes is not None:
            command.extend(["--range", f"0-{max_bytes - 1}"])
        command.extend(["--output", str(destination), stream_url])
        proc = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return sanitize_error((proc.stderr or proc.stdout or "")[-500:])
        return ""

    headers = {"Authorization": auth_header}
    if max_bytes is not None:
        headers["Range"] = f"bytes=0-{max_bytes - 1}"
    request = urllib.request.Request(stream_url, headers=headers)
    try:
        with (
            urllib.request.urlopen(request, timeout=max(timeout, 60)) as response,
            destination.open("wb") as handle,
        ):
            written = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                if max_bytes is not None and written + len(chunk) > max_bytes:
                    chunk = chunk[: max_bytes - written]
                handle.write(chunk)
                written += len(chunk)
                if max_bytes is not None and written >= max_bytes:
                    break
    except Exception as exc:
        return str(exc)
    return ""


def parse_blu_ray_iso9660_sample(data: bytes) -> list[dict[str, object]]:
    """Parse a Blu-ray ISO9660 bridge from a sampled image.

    This is intentionally conservative: it only returns paths proven from the
    primary volume descriptor and directory records present in the sample.
    """
    sector_size = 2048
    pvd_offset = 16 * sector_size
    if len(data) < pvd_offset + sector_size:
        return []
    pvd = data[pvd_offset : pvd_offset + sector_size]
    if pvd[:1] != b"\x01" or pvd[1:6] != b"CD001":
        return []

    root_record = pvd[156 : 156 + 34]
    root_extent = struct.unpack_from("<I", root_record, 2)[0]
    root_size = struct.unpack_from("<I", root_record, 10)[0]
    root_dir = read_iso9660_directory(data, root_extent, root_size)
    if not root_dir:
        return []

    entries: list[dict[str, object]] = []
    for name, extent, size, is_dir in root_dir:
        if not is_dir:
            continue
        if name.upper() != "BDMV":
            continue
        bdmv_dir = read_iso9660_directory(data, extent, size)
        for bname, bextent, bsize, bis_dir in bdmv_dir:
            if not bis_dir or bname.upper() != "STREAM":
                continue
            stream_dir = read_iso9660_directory(data, bextent, bsize)
            for stream_name, stream_extent, stream_size, stream_is_dir in stream_dir:
                if stream_is_dir:
                    continue
                if not stream_name.lower().endswith(".m2ts"):
                    continue
                entries.append(
                    {
                        "path": f"BDMV/STREAM/{stream_name}",
                        "size": stream_size,
                        "extent": stream_extent,
                    }
                )
    return entries


def read_iso9660_directory(
    data: bytes, extent_lba: int, size_bytes: int
) -> list[tuple[str, int, int, bool]]:
    sector_size = 2048
    offset = extent_lba * sector_size
    limit = min(len(data), offset + size_bytes)
    if offset >= len(data):
        return []
    entries: list[tuple[str, int, int, bool]] = []
    cursor = offset
    while cursor + 34 <= limit:
        length = data[cursor]
        if length == 0:
            cursor = ((cursor // sector_size) + 1) * sector_size
            continue
        if cursor + length > limit:
            break
        record = data[cursor : cursor + length]
        extent = struct.unpack_from("<I", record, 2)[0]
        size = struct.unpack_from("<I", record, 10)[0]
        flags = record[25]
        name_len = record[32]
        name_bytes = record[33 : 33 + name_len]
        name = decode_iso9660_name(name_bytes)
        if name not in {"\x00", "\x01"} and name not in {"", "."}:
            entries.append((name, extent, size, bool(flags & 0x02)))
        cursor += length
    return entries


def decode_iso9660_name(name_bytes: bytes) -> str:
    try:
        name = name_bytes.decode("ascii", "ignore")
    except Exception:
        return ""
    if ";" in name:
        name = name.split(";", 1)[0]
    return name.strip()


def extract_iso9660_path_bytes(data: bytes, path: str) -> bytes | None:
    sector_size = 2048
    pvd_offset = 16 * sector_size
    if len(data) < pvd_offset + sector_size:
        return None
    pvd = data[pvd_offset : pvd_offset + sector_size]
    if pvd[:1] != b"\x01" or pvd[1:6] != b"CD001":
        return None
    root_record = pvd[156 : 156 + 34]
    root_extent = struct.unpack_from("<I", root_record, 2)[0]
    root_size = struct.unpack_from("<I", root_record, 10)[0]
    parts = [part for part in path.strip("/").split("/") if part]
    return extract_iso9660_path_bytes_from_dir(data, root_extent, root_size, parts)


def extract_iso9660_path_bytes_from_dir(
    data: bytes,
    extent_lba: int,
    size_bytes: int,
    parts: list[str],
) -> bytes | None:
    if not parts:
        return None
    entries = read_iso9660_directory(data, extent_lba, size_bytes)
    target = parts[0].upper()
    for name, child_extent, child_size, is_dir in entries:
        if name.upper() != target:
            continue
        if len(parts) == 1:
            start = child_extent * 2048
            end = min(len(data), start + child_size)
            if start >= len(data):
                return None
            return data[start : min(end, start + child_size)]
        if not is_dir:
            return None
        return extract_iso9660_path_bytes_from_dir(
            data, child_extent, child_size, parts[1:]
        )
    return None


def parse_7z_listing(text: str) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    current: dict[str, object] = {}
    for line in text.splitlines():
        if not line.strip():
            if current:
                entries.append(current)
                current = {}
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        current[key] = value
    if current:
        entries.append(current)
    return entries


def select_iso_candidate(entries: list[dict[str, object]]) -> dict[str, str] | None:
    candidates = []
    for entry in entries:
        path = str(entry.get("Path") or entry.get("Path =") or entry.get("path") or "")
        size_value = str(entry.get("Size") or entry.get("size") or "0")
        try:
            size = int(size_value)
        except ValueError:
            size = 0
        if not path or path.endswith("/") or path.endswith("\\"):
            continue
        lowered = path.lower()
        if not lowered.endswith(
            (".m2ts", ".mkv", ".mp4", ".ts", ".m4v", ".mov", ".avi")
        ):
            continue
        candidates.append({"path": path, "size": size})
    if not candidates:
        return None
    return max(candidates, key=lambda item: item["size"])


def parse_iso_strings(*, sample_iso_path: Path) -> list[dict[str, object]]:
    if not shutil.which("strings"):
        return []
    proc = subprocess.run(
        ["strings", "-n", "4", str(sample_iso_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        return []

    entries: list[dict[str, object]] = []
    for line in proc.stdout.splitlines():
        candidate = line.strip()
        lowered = candidate.lower()
        if not lowered.endswith(
            (".m2ts", ".mkv", ".mp4", ".ts", ".m4v", ".mov", ".avi")
        ):
            continue
        entries.append({"path": candidate, "size": len(candidate)})
    return entries


def propfind(
    base_url: str, auth_header: str, path: str, *, depth: str
) -> list[dict[str, object]]:
    request = urllib.request.Request(
        join_url(base_url, path),
        method="PROPFIND",
        headers={"Depth": depth, "Authorization": auth_header},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            xml = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"PROPFIND {path} failed HTTP {exc.code}") from exc
    return parse_propfind(xml)


def parse_propfind(xml: str) -> list[dict[str, object]]:
    root = defused_fromstring(xml)
    entries = []
    for response in root.iter():
        if local_name(response.tag) != "response":
            continue
        href = first_descendant_text(response, "href")
        if not href:
            continue
        size = parse_int(first_descendant_text(response, "getcontentlength"))
        is_dir = any(local_name(child.tag) == "collection" for child in response.iter())
        entries.append({"path": clean_path(href), "size": size, "is_dir": is_dir})
    return entries


def clean_path(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    path = parsed.path if parsed.scheme else value
    return urllib.parse.unquote(path)


def join_url(base_url: str, path: str) -> str:
    # `path` is always an absolute server path -- either a caller-supplied
    # root (e.g. --root /completed-symlinks/, a sibling of base_url's own
    # /content path) or an href straight from a PROPFIND response (which
    # WebDAV servers always return absolute-from-root). Resolve it against
    # the server origin rather than appending it under base_url's own path,
    # so sibling paths aren't nested under a base path they don't share.
    parsed_base = urllib.parse.urlsplit(base_url)
    root = f"{parsed_base.scheme}://{parsed_base.netloc}"
    clean = urllib.parse.quote(clean_path(path).strip("/"), safe="/:")
    return f"{root}/{clean}"


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def first_descendant_text(element: ElementTree.Element, name: str) -> str:
    for child in element.iter():
        if local_name(child.tag) == name:
            return (child.text or "").strip()
    return ""


def parse_int(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        return 0


def compact_summary(summary: str) -> str:
    try:
        payload = json.loads(summary)
    except json.JSONDecodeError:
        return summary[:1000]
    streams = []
    for stream in payload.get("streams", []):
        if not isinstance(stream, dict) or stream.get("codec_type") != "video":
            continue
        streams.append(
            {
                "index": stream.get("index"),
                "codec_name": stream.get("codec_name"),
                "profile": stream.get("profile"),
                "width": stream.get("width"),
                "height": stream.get("height"),
                "side_data_list": stream.get("side_data_list", []),
            }
        )
    return json.dumps({"video_streams": streams}, sort_keys=True)


def compact_rpu_summary(payload: dict[str, object]) -> str:
    header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
    return json.dumps(
        {
            "dovi_profile": payload.get("dovi_profile"),
            "el_type": payload.get("el_type"),
            "disable_residual_flag": header.get("disable_residual_flag"),
            "el_spatial_resampling_filter_flag": header.get(
                "el_spatial_resampling_filter_flag"
            ),
        },
        sort_keys=True,
    )


def sanitize_error(value: str) -> str:
    cleaned = re.sub(
        r"Authorization:\s*Basic\s+[^\s'\",]+",
        "Authorization: Basic [redacted]",
        value,
    )
    cleaned = cleaned.replace("\r", "\\r").replace("\n", "\\n")
    return cleaned


if __name__ == "__main__":
    raise SystemExit(main())
