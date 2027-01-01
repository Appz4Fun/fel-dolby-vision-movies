"""Archive a checksummed DV-Analyzer packet without copying the download directory."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from dv_analyzer import validate_sanitized_bundle

DATA = Path(__file__).resolve().parents[1] / "data"
REPORTS = """bdinfo.txt mediainfo.txt ffprobe.txt dovi_tool.json evidence.json
ffprobe.json mediainfo.json versions.json manifest.json image.txt summary.md""".split()
OPTIONAL = ["analyzer.log", "pull.log", "dovi_tool.txt"]


def public(text):
    validate_sanitized_bundle(text)
    if re.search(
        r"(?i)https?://|\b10\.\d+\.\d+\.\d+\b|localhost|password|api[_-]?key|authorization|bearer |\.nzb\b|/private/|/tmp/|\btoken\b|[\w.-]+@[\w.-]+\.[a-z]{2,}\b",
        text,
    ):
        raise ValueError("Review private information before publishing")


def destination(tmdb, name, data=DATA):
    if not re.fullmatch(r"[1-9][0-9]*", tmdb) or not re.fullmatch(
        r"[\w][\w. +()@-]*", name
    ):
        raise ValueError("Invalid movie ID or release name")
    public(name)
    key = base64.b32encode(name.encode("utf-8")).decode("ascii").rstrip("=")
    if len(key) > 255:
        raise ValueError("Base32 folder exceeds filesystem limit")
    return data / "evidence" / "movies" / tmdb / key


def digest(content):
    return hashlib.sha256(content).hexdigest()


def checksums(files):
    return "".join(f"{digest(files[k])}  {k}\n" for k in sorted(files)).encode()


def reports(packet):
    sums = dict(
        line.split("  ", 1)[::-1]
        for line in (packet / "SHA256SUMS").read_text().splitlines()
    )
    files = {}
    for key in REPORTS + [k for k in OPTIONAL if (packet / k).exists()]:
        path = packet / key
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing or linked report {key}")
        content = path.read_bytes()
        if not content.strip() or digest(content) != sums.get(key):
            raise ValueError(f"Check failed for {key}")
        text = content.decode()
        public(text)
        if key.endswith(".json"):
            public(json.dumps(json.loads(text), ensure_ascii=False))
        files[key] = content
    if "dovi_tool.txt" not in files:
        raw = json.loads(files["dovi_tool.json"])["rpu_summary_raw"]
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("Missing dovi_tool summary")
        public(raw)
        files["dovi_tool.txt"] = raw.encode()
    return files


def archived(tmdb, name, data=DATA):
    """Only skip a download when its exact input and all public checksums match."""
    path = destination(tmdb, name, data)
    if not path.exists():
        return False
    files = reports(path)
    files["README.md"] = (path / "README.md").read_bytes()
    if (
        checksums(files) != (path / "SHA256SUMS").read_bytes()
        or json.loads(files["evidence.json"])["input_name"] != name
    ):
        raise ValueError("Invalid archived packet")
    return True


def archive(tmdb, packet, data=DATA):
    name = packet.parent.name
    target = destination(tmdb, name, data)
    campaign = packet.parent / "campaign.json"
    if campaign.exists() and str(json.loads(campaign.read_text())["tmdb"]) != tmdb:
        raise ValueError("Campaign movie mismatch")
    rows = json.loads((data / "releases.json").read_text())
    title = next(
        (
            r["movie_title"]
            for r in rows
            if r.get("media_type", "movie") == "movie" and str(r["tmdb_id"]) == tmdb
        ),
        None,
    )
    if not title:
        raise ValueError("Unknown TMDB movie")
    files = reports(packet)
    if json.loads(files["evidence.json"])["input_name"] != name:
        raise ValueError("Analyzer input mismatch")
    links = "".join(f"- [{k}]({k})\n" for k in sorted(files))
    files["README.md"] = (
        f"# {title}\n\n[TMDB movie {tmdb}](https://www.themoviedb.org/movie/{tmdb})\n\n"
        f"Analyzed release `{name}`\n\n"
        "These reports describe this input only. Retail packaging and catalog eligibility require separate verification. "
        "See [the scan summary](summary.md) for tool versions and [dovi_tool.json](dovi_tool.json) for the complete analyzer result.\n\n"
        f"## Files\n\n{links}- [SHA256SUMS](SHA256SUMS)\n"
    ).encode()
    files["SHA256SUMS"] = checksums(files)
    if target.exists():
        if {p.name: p.read_bytes() for p in target.iterdir()} != files:
            raise ValueError("Archive conflict. Review existing evidence")
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        for key, content in files.items():
            (Path(tmp) / key).write_bytes(content)
        Path(tmp).rename(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tmdb")
    parser.add_argument("packet", type=Path)
    args = parser.parse_args()
    print(archive(args.tmdb, args.packet.resolve()).relative_to(DATA.parent))
