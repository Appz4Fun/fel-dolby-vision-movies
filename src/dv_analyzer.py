"""Helpers for running DV-Analyzer containers and attaching sanitized evidence."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

# renovate: datasource=docker depName=xbmc4lyfe/dv-analyzer
DV_ANALYZER_IMAGE = "xbmc4lyfe/dv-analyzer:2026-12-31-nightly"

DEFAULT_EVIDENCE_DIR = Path(__file__).resolve().parents[1] / "data/evidence"

_FORBIDDEN_TEXT_RE = re.compile(
    r"(?:"
    r"/(?:mnt|Users|home|Volumes)/"
    r"|[A-Za-z]:\\(?:Users|Downloads|Media)\\"
    r"|\b(?:192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d+\.\d+\b"
    r"|\b[a-z0-9-]+\.(?:local|lan|internal|home\.arpa)\b"
    r")",
    re.IGNORECASE,
)

_TOOL_KEYS = (
    "bdinfo",
    "mediainfo",
    "mediainfolib",
    "zenlib",
    "ffmpeg",
    "ffprobe",
    "dovi_tool",
)


class SanitizationError(ValueError):
    """Raised when evidence output contains private host paths or hostnames."""


def validate_sanitized_bundle(value: Any, *, field_path: str = "bundle") -> None:
    """Reject private paths, LAN hostnames, or local mount details recursively."""
    if isinstance(value, str):
        match = _FORBIDDEN_TEXT_RE.search(value)
        if match:
            raise SanitizationError(
                f"Unsanitized host reference {match.group(0)!r} in {field_path}"
            )
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            validate_sanitized_bundle(item, field_path=f"{field_path}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            validate_sanitized_bundle(item, field_path=f"{field_path}.{key}")


def build_docker_command(
    media_path: Path | str,
    output_dir: Path | str,
    *,
    image: str = DV_ANALYZER_IMAGE,
    sanitize_name: str | None = None,
    verify_residuals: bool = False,
    playlist: str | None = None,
    temp_dir: Path | str | None = None,
    probe_mb: int = 0,
    skip_dovi: bool = False,
    image_digest: str | None = None,
) -> list[str]:
    """Build the multi-arch docker run command for analyzing an MKV, BDMV, or ISO."""
    source = Path(media_path).resolve()
    out = Path(output_dir).resolve()
    resolved_temp = Path(temp_dir).resolve() if temp_dir is not None else None
    if source.is_dir():
        host_mount = source
        container_target = "/data"
    else:
        host_mount = source.parent
        container_target = f"/data/{source.name}"

    cmd = [
        "docker",
        "run",
        "--rm",
        "-v",
        f"{host_mount}:/data:ro",
        "-v",
        f"{out}:/out",
    ]
    if resolved_temp is not None:
        cmd.extend(["-v", f"{resolved_temp}:/worktmp"])

    cmd.extend(
        [
            image,
            "analyze",
            container_target,
            "--output-dir",
            "/out",
            "--sanitize-name",
            sanitize_name or source.name,
        ]
    )
    if temp_dir is not None:
        cmd.extend(["--temp-dir", "/worktmp"])
    if verify_residuals:
        cmd.append("--verify-residuals")
    if playlist:
        cmd.extend(["--playlist", playlist])
    if probe_mb > 0:
        cmd.extend(["--probe-mb", str(probe_mb)])
    if skip_dovi:
        cmd.append("--skip-dovi")
    if image_digest:
        cmd.extend(["--image-digest", image_digest])
    return cmd


def _normalize_tools_metadata(raw_tools: dict[str, Any]) -> dict[str, dict[str, str]]:
    normalized: dict[str, dict[str, str]] = {}
    for key in _TOOL_KEYS:
        meta = raw_tools.get(key)
        if not isinstance(meta, dict):
            continue
        repo = str(meta.get("repo") or "").strip()
        repo = re.sub(r"^https?://github\.com/", "", repo, flags=re.IGNORECASE).strip(
            "/"
        )
        normalized[key] = {
            "version": str(meta.get("version") or "").strip(),
            "repo": repo,
            "branch": str(meta.get("branch") or "").strip(),
            "commit": str(meta.get("commit") or "").strip(),
        }
    return normalized


def _normalize_tool_output(
    entry: dict[str, Any] | None, *, fallback_note: str
) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return {"available": False, "raw": "", "note": fallback_note}
    raw = str(entry.get("raw") or "").strip()
    rc_val = entry.get("returncode")
    returncode = (0 if raw else 1) if rc_val is None else int(rc_val)
    out: dict[str, Any] = {
        "available": returncode == 0 and bool(raw),
        "raw": raw,
    }
    if not out["available"]:
        out["note"] = str(
            entry.get("stderr") or entry.get("note") or fallback_note
        ).strip()
    if isinstance(entry.get("summary"), dict):
        out["summary"] = entry["summary"]
    return out


def normalize_analyzer_bundle(
    bundle: dict[str, Any],
    *,
    identity: str = "",
    bluray_url: str = "",
    season_key: str = "",
    note: str = "",
) -> dict[str, Any]:
    """Validate and condense raw DV-Analyzer output for site & catalog storage."""
    validate_sanitized_bundle(bundle)
    provenance = bundle.get("provenance") or {}
    input_kind = str(bundle.get("input_kind") or "unknown")

    bdinfo_fallback = (
        f"BDInfo applies to Blu-ray Disc (ISO/BDMV) structures; analyzed input is {input_kind}."
        if bundle.get("bdinfo") is None
        else "BDInfo output was not produced."
    )
    bdinfo = _normalize_tool_output(
        bundle.get("bdinfo"),
        fallback_note=bdinfo_fallback,
    )
    mediainfo = _normalize_tool_output(
        bundle.get("mediainfo"),
        fallback_note="MediaInfo output unavailable.",
    )
    ffprobe = _normalize_tool_output(
        bundle.get("ffprobe"),
        fallback_note="ffprobe output unavailable.",
    )

    normalized: dict[str, Any] = {
        "schema_version": 1,
        "identity": identity,
        "input_name": str(bundle.get("input_name") or ""),
        "input_kind": input_kind,
        "analyzed_at": str(bundle.get("analyzed_at") or ""),
        "provenance": {
            "image": str(provenance.get("image") or "xbmc4lyfe/dv-analyzer"),
            "image_tag": str(provenance.get("image_tag") or ""),
            "image_digest": str(provenance.get("image_digest") or ""),
            "built_at": str(provenance.get("built_at") or ""),
            "arch": str(provenance.get("arch") or ""),
            "tools": _normalize_tools_metadata(provenance.get("tools") or {}),
        },
        "bdinfo": bdinfo,
        "mediainfo": mediainfo,
        "ffprobe": ffprobe,
        "dovi_tool": bundle.get("dovi_tool"),
    }
    if bluray_url:
        normalized["bluray_url"] = bluray_url
    if season_key:
        normalized["season_key"] = season_key
    if note:
        normalized["note"] = note
    validate_sanitized_bundle(normalized)
    return normalized


def evidence_slug(identity: str) -> str:
    """Turn movie/75656 or tv/1399/season/8 into a safe filename stem."""
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", identity.strip().strip("/"))
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
    if not cleaned:
        raise ValueError("identity must contain alphanumeric characters")
    return cleaned


def save_evidence_bundle(
    identity: str,
    bundle: dict[str, Any],
    *,
    evidence_dir: Path = DEFAULT_EVIDENCE_DIR,
    bluray_url: str = "",
    season_key: str = "",
    note: str = "",
) -> Path:
    """Normalize, validate, and write a sanitized evidence JSON file."""
    record = normalize_analyzer_bundle(
        bundle,
        identity=identity,
        bluray_url=bluray_url,
        season_key=season_key,
        note=note,
    )
    evidence_dir.mkdir(parents=True, exist_ok=True)
    target = evidence_dir / f"{evidence_slug(identity)}.json"
    target.write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return target


def load_evidence_index(
    evidence_dir: Path = DEFAULT_EVIDENCE_DIR,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Load sanitized evidence JSON files indexed by bluray_url, season_key, and identity."""
    by_url: dict[str, dict[str, Any]] = {}
    by_season: dict[str, dict[str, Any]] = {}
    by_identity: dict[str, dict[str, Any]] = {}

    if not evidence_dir.is_dir():
        return {"by_url": by_url, "by_season": by_season, "by_identity": by_identity}

    for path in sorted(evidence_dir.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        validate_sanitized_bundle(record, field_path=path.name)
        url = str(record.get("bluray_url") or "").rstrip("/")
        season_key = str(record.get("season_key") or "")
        identity = str(record.get("identity") or "")
        if url:
            by_url[url] = record
        if season_key:
            by_season[season_key] = record
        if identity:
            by_identity[identity] = record

    return {"by_url": by_url, "by_season": by_season, "by_identity": by_identity}
