from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from typing import Any, Callable, Sequence
from urllib.parse import quote, unquote, urlsplit
from xml.etree import ElementTree

import httpx

from bdmv_playlist import resolve_main_feature

VERDICT_FEL = "fel"
VERDICT_NOT_FEL = "not_fel"
VERDICT_UNKNOWN = "unknown"
REASON_PROBE_TIMEOUT = "ffprobe_timeout"
REASON_PROBE_FAILED = "ffprobe_failed"
REASON_NO_MAIN_FEATURE = "main_feature_unknown"


@dataclass(frozen=True)
class WebDavFile:
    path: str
    name: str
    size_bytes: int


@dataclass(frozen=True)
class ProbeClassification:
    verdict: str
    reason: str
    summary: str


@dataclass(frozen=True)
class BdmvProbeResult:
    verdict: str
    reason: str
    webdav_url: str
    m2ts_path: str
    m2ts_size_bytes: int
    stream_url: str
    summary: str


Runner = Callable[..., subprocess.CompletedProcess[str]]


def basic_auth_header(username: str, password: str) -> dict[str, str]:
    token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {token}"}


def join_webdav_url(webdav_url: str, href_or_path: str) -> str:
    base = webdav_url.rstrip("/")
    href = urlsplit(href_or_path)
    raw_path = href.path if href.scheme and href.netloc else href_or_path
    path = quote(raw_path.strip("/"), safe="/%")
    if not path:
        return f"{base}/"

    base_path = urlsplit(base).path.strip("/")
    if base_path and path == base_path:
        return f"{base}/"
    if base_path and path.startswith(f"{base_path}/"):
        origin = base[: -len(base_path)].rstrip("/")
        return f"{origin}/{path}"
    return f"{base}/{path}"


def parse_propfind_files(xml_text: str) -> list[WebDavFile]:
    lowered = xml_text.lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        raise ValueError(
            "WebDAV XML must not include document type or entity declarations"
        )

    root = ElementTree.fromstring(xml_text)
    files: list[WebDavFile] = []
    for response in _iter_local(root, "response"):
        href = _first_descendant_text(response, "href")
        if not href:
            continue
        size = _parse_int(_first_descendant_text(response, "getcontentlength"))
        files.append(
            WebDavFile(
                path=href,
                name=_file_name_from_href(href),
                size_bytes=size,
            )
        )
    return files


def select_largest_m2ts(files: Sequence[WebDavFile]) -> WebDavFile | None:
    m2ts_files = [
        file for file in files if unquote(file.path).lower().endswith(".m2ts")
    ]
    if not m2ts_files:
        return None
    return max(m2ts_files, key=lambda file: file.size_bytes)


def probe_bdmv(
    webdav_url: str,
    path: str = "/content/",
    *,
    api_key: str | None = None,
    username: str | None = None,
    password: str | None = None,
    client: httpx.Client | None = None,
    runner: Runner = subprocess.run,
    timeout: float = 30.0,
) -> BdmvProbeResult:
    headers = _auth_headers(api_key=api_key, username=username, password=password)
    close_client = client is None
    http = client or httpx.Client(timeout=httpx.Timeout(timeout), follow_redirects=True)
    try:
        response = http.request(
            "PROPFIND",
            join_webdav_url(webdav_url, path),
            headers={"Depth": "infinity", **headers},
        )
        response.raise_for_status()
        m2ts = select_largest_m2ts(parse_propfind_files(response.text))
        if m2ts is None:
            raise RuntimeError(f"No .m2ts files found under {path}")

        def list_files(directory: str) -> list[tuple[str, int]]:
            listing = http.request(
                "PROPFIND",
                join_webdav_url(webdav_url, directory),
                headers={"Depth": "1", **headers},
            )
            if listing.status_code == 404:
                return []
            listing.raise_for_status()
            return [
                (file.path, file.size_bytes)
                for file in parse_propfind_files(listing.text)
            ]

        def read_file(file_path: str) -> bytes:
            content = http.request(
                "GET", join_webdav_url(webdav_url, file_path), headers=headers
            )
            content.raise_for_status()
            return content.content

        feature = resolve_main_feature(
            m2ts.path, m2ts.size_bytes, list_files=list_files, read_file=read_file
        )
        if feature is None:
            return BdmvProbeResult(
                verdict=VERDICT_UNKNOWN,
                reason=REASON_NO_MAIN_FEATURE,
                webdav_url=webdav_url,
                m2ts_path="",
                m2ts_size_bytes=0,
                stream_url="",
                summary="No playlist identifies the main feature",
            )
        m2ts = WebDavFile(feature[0], _file_name_from_href(feature[0]), feature[1])

        stream_url = join_webdav_url(webdav_url, m2ts.path)
        try:
            ffprobe = runner(
                build_ffprobe_command(stream_url, headers),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return BdmvProbeResult(
                verdict=VERDICT_UNKNOWN,
                reason=REASON_PROBE_TIMEOUT,
                webdav_url=webdav_url,
                m2ts_path=m2ts.path,
                m2ts_size_bytes=m2ts.size_bytes,
                stream_url=stream_url,
                summary=f"ffprobe took longer than {timeout:g} seconds",
            )
        summary = (ffprobe.stdout or ffprobe.stderr or "").strip()
        if ffprobe.returncode != 0:
            return BdmvProbeResult(
                verdict=VERDICT_UNKNOWN,
                reason=REASON_PROBE_FAILED,
                webdav_url=webdav_url,
                m2ts_path=m2ts.path,
                m2ts_size_bytes=m2ts.size_bytes,
                stream_url=stream_url,
                summary=summary or f"ffprobe exited {ffprobe.returncode}",
            )

        classification = classify_ffprobe_output(summary)
        return BdmvProbeResult(
            verdict=classification.verdict,
            reason=classification.reason,
            webdav_url=webdav_url,
            m2ts_path=m2ts.path,
            m2ts_size_bytes=m2ts.size_bytes,
            stream_url=stream_url,
            summary=classification.summary,
        )
    finally:
        if close_client:
            http.close()


def build_ffprobe_command(stream_url: str, headers: dict[str, str]) -> list[str]:
    command = [
        "ffprobe",
        "-hide_banner",
        "-show_format",
        "-show_streams",
        "-print_format",
        "json",
    ]
    if headers:
        command.extend(["-headers", _format_ffmpeg_headers(headers)])
    command.append(stream_url)
    return command


def classify_ffprobe_output(text: str) -> ProbeClassification:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = None
    if not isinstance(payload, dict):
        return ProbeClassification(
            VERDICT_UNKNOWN, "ffprobe_output_unreadable", text.strip()
        )

    streams = [
        stream for stream in payload.get("streams", []) if isinstance(stream, dict)
    ]

    other_profile = False
    for stream in streams:
        for side_data in stream.get("side_data_list", []):
            if not isinstance(side_data, dict):
                continue
            profile = _first_present_int(side_data, "dv_profile", "profile")
            if profile != 7:
                other_profile = other_profile or profile in {5, 8}
                continue
            el_type = str(
                side_data.get("el_type") or side_data.get("dv_el_type") or ""
            ).lower()
            if el_type == "fel":
                return ProbeClassification(
                    VERDICT_FEL, "profile_7_fel", _summarize_json(payload)
                )
            if el_type == "mel":
                return ProbeClassification(
                    VERDICT_NOT_FEL, "profile_7_mel", _summarize_json(payload)
                )
            el_present = _first_present_int(
                side_data, "dv_el_present_flag", "el_present_flag"
            )
            if el_present == 0:
                # No enhancement layer at all, such as a single-layer
                # conversion. That says nothing about the disc's own layer.
                return ProbeClassification(
                    VERDICT_UNKNOWN,
                    "profile_7_without_el",
                    _summarize_json(payload),
                )
            if el_present == 1:
                return ProbeClassification(
                    VERDICT_UNKNOWN,
                    "profile_7_el_type_unknown",
                    _summarize_json(payload),
                )
            return ProbeClassification(
                VERDICT_UNKNOWN, "profile_7_el_type_unknown", _summarize_json(payload)
            )

    if _has_bdmv_dual_hevc_streams(streams):
        # A base 2160p + ~1080p HEVC stream pair matches both FEL and MEL
        # Profile 7 BDMV topology -- MEL still carries a (near-empty) EL
        # stream. Without explicit el_type/dv_el_present_flag side data
        # (checked above) this topology alone cannot distinguish them, so
        # stay unknown rather than assuming FEL.
        return ProbeClassification(
            VERDICT_UNKNOWN,
            "bdmv_dual_hevc_2160p_base_1080p_el",
            _summarize_json(payload),
        )

    # Only the side data counts. A track title can say anything, such as "FEL".
    if other_profile:
        return ProbeClassification(
            VERDICT_NOT_FEL, "not_profile_7", _summarize_json(payload)
        )
    return ProbeClassification(
        VERDICT_UNKNOWN, "dolby_vision_profile_unknown", _summarize_json(payload)
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Probe the main feature of a BDMV exposed over NZBDav/WebDAV with ffprobe."
    )
    parser.add_argument(
        "--webdav-url",
        required=True,
        help="Base WebDAV URL, usually http://host:3000/content",
    )
    parser.add_argument(
        "--path",
        default="/content/",
        help="WebDAV path or href to scan. Default: /content/",
    )
    parser.add_argument("--api-key", help="Optional NZBDav API key sent as X-API-Key")
    parser.add_argument("--username", help="Optional WebDAV basic-auth username")
    parser.add_argument("--password", help="Optional WebDAV basic-auth password")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--json", action="store_true", help="Print full result as JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = probe_bdmv(
        args.webdav_url,
        args.path,
        api_key=args.api_key,
        username=args.username,
        password=args.password,
        timeout=args.timeout,
    )
    if args.json:
        print(json.dumps(asdict(result), indent=2, sort_keys=True))
    else:
        print(f"{result.verdict}: {result.reason}")
        print(f"m2ts: {result.m2ts_path} ({result.m2ts_size_bytes} bytes)")
        print(f"stream: {result.stream_url}")
    return 0 if result.verdict != VERDICT_UNKNOWN else 1


def _format_ffmpeg_headers(headers: dict[str, str]) -> str:
    return "".join(f"{name}: {value}\r\n" for name, value in headers.items())


def _auth_headers(
    *,
    api_key: str | None,
    username: str | None,
    password: str | None,
) -> dict[str, str]:
    if api_key:
        return {"X-API-Key": api_key}
    if username and password:
        return basic_auth_header(username, password)
    return {}


def _summarize_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, sort_keys=True)


def _first_present_int(mapping: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        if key in mapping:
            try:
                return int(mapping[key])
            except (TypeError, ValueError):
                return None
    return None


def _has_bdmv_dual_hevc_streams(streams: Sequence[dict[str, Any]]) -> bool:
    video_streams = [
        stream
        for stream in streams
        if stream.get("codec_type") == "video"
        and str(stream.get("codec_name", "")).lower() == "hevc"
    ]
    has_base = any(_stream_height(stream) >= 2000 for stream in video_streams)
    has_el = any(1000 <= _stream_height(stream) <= 1200 for stream in video_streams)
    return has_base and has_el


def _stream_height(stream: dict[str, Any]) -> int:
    try:
        return int(stream.get("height") or 0)
    except (TypeError, ValueError):
        return 0


def _file_name_from_href(href: str) -> str:
    parsed = urlsplit(href)
    path = parsed.path or href
    return unquote(path.rstrip("/").rsplit("/", 1)[-1])


def _first_descendant_text(element: ElementTree.Element, local_name: str) -> str:
    for descendant in element.iter():
        if _local_name(descendant.tag).lower() == local_name.lower():
            return (descendant.text or "").strip()
    return ""


def _iter_local(root: ElementTree.Element, local_name: str):
    for element in root.iter():
        if _local_name(element.tag).lower() == local_name.lower():
            yield element


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse_int(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
