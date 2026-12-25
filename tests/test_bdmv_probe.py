import json

import pytest

import bdmv_playlist
import bdmv_probe


def test_classify_ffprobe_json_fel_from_explicit_el_type():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "side_data_list": [
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": 7,
                            "el_type": "FEL",
                        }
                    ],
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "fel"
    assert result.reason == "profile_7_fel"


def test_classify_ffprobe_json_mel_from_zero_el_flag():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "side_data_list": [
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": 7,
                            "dv_el_present_flag": 0,
                        }
                    ],
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    # A stripped layer says nothing about which kind the disc had.
    assert result.verdict == "unknown"
    assert result.reason == "profile_7_without_el"


def test_classify_ffprobe_json_handles_unknown_profile_7_side_data():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "side_data_list": [
                        "not-a-dict",
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": "7",
                            "dv_el_present_flag": 1,
                        },
                    ],
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "unknown"
    assert result.reason == "profile_7_el_type_unknown"


def test_classify_ffprobe_json_handles_profile_7_without_el_flag():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "side_data_list": [
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": 7,
                        }
                    ],
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "unknown"
    assert result.reason == "profile_7_el_type_unknown"


def test_classify_ffprobe_json_handles_non_profile_7_and_bad_profile_values():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "side_data_list": [
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": "bad",
                        },
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": 8,
                        },
                    ],
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "not_fel"
    assert result.reason == "not_profile_7"


def test_classify_ffprobe_json_handles_side_data_without_profile_keys():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "side_data_list": [
                        {"side_data_type": "DOVI configuration record"},
                    ],
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "unknown"
    assert result.reason == "dolby_vision_profile_unknown"


@pytest.mark.parametrize("text", ["Profile 7 FEL", '{"streams": [', "[]"])
def test_classify_ffprobe_output_that_is_not_json_is_unknown(text):
    result = bdmv_probe.classify_ffprobe_output(text)

    assert (result.verdict, result.reason) == ("unknown", "ffprobe_output_unreadable")


def test_a_track_title_never_decides():
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "tags": {"title": 'Dolby Vision Profile 7 FEL, "profile": 8'},
                }
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert (result.verdict, result.reason) == (
        "unknown",
        "dolby_vision_profile_unknown",
    )


def test_classify_ffprobe_json_unknown_from_bdmv_dual_hevc_topology_alone():
    # A base 2160p + ~1080p HEVC stream pair is the Profile 7 BDMV shape for
    # BOTH FEL and MEL discs (MEL still carries a near-empty EL stream), so
    # without explicit el_type/el_present side data this must stay unknown
    # rather than assume FEL.
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "width": 3840,
                    "height": 2160,
                    "codec_tag_string": "HDMV",
                },
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "width": 1920,
                    "height": 1080,
                    "codec_tag_string": "HDMV",
                },
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "unknown"
    assert result.reason == "bdmv_dual_hevc_2160p_base_1080p_el"


def test_classify_ffprobe_json_explicit_mel_side_data_beats_dual_stream_topology():
    # Regression test: a disc with the dual-HEVC BDMV topology AND explicit
    # side data saying MEL must return MEL, not FEL. Previously the topology
    # check ran first and short-circuited to FEL before side data was ever
    # inspected.
    output = json.dumps(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "height": 2160,
                    "codec_tag_string": "HDMV",
                },
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "height": 1080,
                    "codec_tag_string": "HDMV",
                    "side_data_list": [
                        {
                            "side_data_type": "DOVI configuration record",
                            "dv_profile": 7,
                            "el_type": "MEL",
                        }
                    ],
                },
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "not_fel"
    assert result.reason == "profile_7_mel"


def test_bdmv_dual_stream_rule_ignores_invalid_height_and_missing_el():
    output = json.dumps(
        {
            "streams": [
                {"codec_type": "video", "codec_name": "hevc", "height": "bad"},
                {"codec_type": "video", "codec_name": "h264", "height": 1080},
                {"codec_type": "video", "codec_name": "hevc", "height": 2160},
            ]
        }
    )

    result = bdmv_probe.classify_ffprobe_output(output)

    assert result.verdict == "unknown"
    assert result.reason == "dolby_vision_profile_unknown"


def test_a_video_outside_a_disc_is_its_own_main_feature():
    feature = bdmv_playlist.resolve_main_feature(
        "/content/Movie/movie.m2ts", 5, list_files=list, read_file=bytes
    )

    assert feature == ("/content/Movie/movie.m2ts", 5)
