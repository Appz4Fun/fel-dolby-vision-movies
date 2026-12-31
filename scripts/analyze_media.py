#!/usr/bin/env python3
"""Run DV-Analyzer against a local MKV/BDMV/ISO or attach an existing evidence.json."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from dv_analyzer import (
    DEFAULT_EVIDENCE_DIR,
    DV_ANALYZER_IMAGE,
    build_docker_command,
    save_evidence_bundle,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Analyze media with xbmc4lyfe/dv-analyzer and attach sanitized evidence."
    )
    parser.add_argument(
        "--identity",
        required=True,
        help="Catalog identity (e.g. movie/75656 or tv/1399/season/8).",
    )
    parser.add_argument(
        "--media",
        help="Path to MKV, M2TS, BDMV folder, or Blu-ray ISO to analyze via Docker.",
    )
    parser.add_argument(
        "--from-json",
        help="Existing DV-Analyzer evidence.json file to validate and attach without re-running Docker.",
    )
    parser.add_argument(
        "--image",
        default=DV_ANALYZER_IMAGE,
        help="DV-Analyzer Docker image reference.",
    )
    parser.add_argument(
        "--image-digest",
        default="",
        help="Optional sha256:... image manifest digest.",
    )
    parser.add_argument("--sanitize-name", help="Public filename label.")
    parser.add_argument("--bluray-url", default="", help="Matching Blu-ray.com URL.")
    parser.add_argument("--season-key", default="", help="Matching TV season key.")
    parser.add_argument("--note", default="", help="Optional contextual note.")
    parser.add_argument(
        "--playlist", help="Specific BDInfo playlist (e.g. 00002.MPLS)."
    )
    parser.add_argument(
        "--temp-dir", help="Host scratch directory mounted at /worktmp."
    )
    parser.add_argument(
        "--verify-residuals",
        action="store_true",
        help="Decode full 10-bit enhancement layer to count non-neutral frames.",
    )
    parser.add_argument(
        "--probe-mb",
        type=int,
        default=0,
        help="Cap ISO stream dump size in MiB for ffprobe/mediainfo.",
    )
    parser.add_argument(
        "--skip-dovi",
        action="store_true",
        help="Skip HEVC extraction and dovi_tool analysis.",
    )
    parser.add_argument(
        "--evidence-dir",
        default=str(DEFAULT_EVIDENCE_DIR),
        help="Target evidence directory (default: data/evidence).",
    )
    return parser.parse_args(argv)


def _rebrand_input_name(value: object, old_name: str, new_name: str) -> object:
    if isinstance(value, str):
        return value.replace(old_name, new_name)
    if isinstance(value, list):
        return [_rebrand_input_name(item, old_name, new_name) for item in value]
    if isinstance(value, dict):
        return {
            key: _rebrand_input_name(val, old_name, new_name)
            for key, val in value.items()
        }
    return value


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if bool(args.media) == bool(args.from_json):
        raise SystemExit("Pass exactly one of --media or --from-json.")

    if args.from_json:
        bundle = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        old_name = str(bundle.get("input_name") or "").strip()
        if args.sanitize_name and old_name and old_name != args.sanitize_name:
            bundle = _rebrand_input_name(bundle, old_name, args.sanitize_name)
    else:
        with tempfile.TemporaryDirectory() as out_tmp:
            cmd = build_docker_command(
                args.media,
                out_tmp,
                image=args.image,
                sanitize_name=args.sanitize_name,
                verify_residuals=args.verify_residuals,
                playlist=args.playlist,
                temp_dir=args.temp_dir,
                probe_mb=args.probe_mb,
                skip_dovi=args.skip_dovi,
                image_digest=args.image_digest or None,
            )
            subprocess.run(cmd, check=True)
            bundle = json.loads(
                (Path(out_tmp) / "evidence.json").read_text(encoding="utf-8")
            )

    written = save_evidence_bundle(
        args.identity,
        bundle,
        evidence_dir=Path(args.evidence_dir),
        bluray_url=args.bluray_url,
        season_key=args.season_key,
        note=args.note,
    )
    print(f"Wrote sanitized evidence to {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
