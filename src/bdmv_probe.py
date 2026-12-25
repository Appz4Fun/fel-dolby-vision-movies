"""Classify ffprobe's description of a release."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

VERDICT_FEL = "fel"
VERDICT_NOT_FEL = "not_fel"
VERDICT_UNKNOWN = "unknown"
REASON_NO_MAIN_FEATURE = "main_feature_unknown"
# ffprobe sees an enhancement layer but rarely names its type. The RPU does.
REASONS_TO_READ_RPU = {
    "profile_7_el_type_unknown",
    "bdmv_dual_hevc_2160p_base_1080p_el",
}


@dataclass(frozen=True)
class ProbeClassification:
    verdict: str
    reason: str
    summary: str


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
