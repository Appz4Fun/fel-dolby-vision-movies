#!/usr/bin/env python3
"""Check one release folder on NZBDav's WebDAV server."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from mass_scan_nzbdav import (  # noqa: E402
    DEFAULT_ENV,
    require_tools,
    scan_movie,
    webdav_login,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "path", help="The folder, such as /completed-symlinks/movies/NAME"
    )
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--base-url", help="Default: WEBDAV_URL or NZBDAV_URL")
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args(argv)
    base_url, auth_header = webdav_login(args)
    require_tools()

    result = scan_movie(
        base_url,
        auth_header,
        {"movie_path": args.path},
        timeout=args.timeout,
        max_dirs=120,
    )
    print(f"{result['verdict']}: {result['reason']}")
    for name, field in (("video", "video_path"), ("error", "error")):
        if result[field]:
            print(f"{name}: {result[field]}")
    return 1 if result["verdict"] == "unknown" else 0


if __name__ == "__main__":
    raise SystemExit(main())
