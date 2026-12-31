import json
from pathlib import Path

import pytest

from dv_analyzer import (
    DV_ANALYZER_IMAGE,
    SanitizationError,
    build_docker_command,
    evidence_slug,
    load_evidence_index,
    normalize_analyzer_bundle,
    save_evidence_bundle,
    validate_sanitized_bundle,
)


def _sample_bundle(*, include_bdinfo: bool = True) -> dict:
    return {
        "schema_version": 1,
        "input_name": "Example.2024.2160p.UHD.iso"
        if include_bdinfo
        else "Example.2024.2160p.REMUX.mkv",
        "input_kind": "iso" if include_bdinfo else "mkv",
        "analyzed_at": "2026-12-31T21:00:00Z",
        "provenance": {
            "image": "xbmc4lyfe/dv-analyzer",
            "image_tag": "2026-12-31-nightly",
            "image_digest": "sha256:" + "a" * 64,
            "built_at": "2026-12-31T20:54:43Z",
            "arch": "x86_64",
            "tools": {
                "bdinfo": {
                    "version": "0.8.0.1",
                    "repo": "UniqProject/BDInfo",
                    "branch": "dev",
                    "commit": "c27439014d11262c4202062954b3702666671f74",
                },
                "mediainfo": {
                    "version": "26.12",
                    "repo": "MediaArea/MediaInfo",
                    "branch": "master",
                    "commit": "e0ccfec27981e982d8e34313f087eaec71bf39e7",
                },
                "mediainfolib": {
                    "version": "26.12",
                    "repo": "MediaArea/MediaInfoLib",
                    "branch": "master",
                    "commit": "b97149963903940b737787000495c8b90828b647",
                },
                "zenlib": {
                    "version": "0.4.42",
                    "repo": "MediaArea/ZenLib",
                    "branch": "master",
                    "commit": "ee449fb1f906ff64304ad5ad7676dceb0a9c6862",
                },
                "ffmpeg": {
                    "version": "git-2026-12-31-76128e4",
                    "repo": "FFmpeg/FFmpeg",
                    "branch": "master",
                    "commit": "76128e4db3178ad74f1283062d0c6c6923a22fc",
                },
                "ffprobe": {
                    "version": "git-2026-12-31-76128e4",
                    "repo": "FFmpeg/FFmpeg",
                    "branch": "master",
                    "commit": "76128e4db3178ad74f1283062d0c6c6923a22fc",
                },
                "dovi_tool": {
                    "version": "dovi_tool 9752fa9",
                    "repo": "quietvoid/dovi_tool",
                    "branch": "main",
                    "commit": "9752fa9dc11c5536c24ae683f869c2e058a823d3",
                },
            },
        },
        "bdinfo": (
            {
                "returncode": 0,
                "raw": "PLAYLIST REPORT:\n00001.MPLS\n1080p / Dolby Vision",
                "summary": {"el_bitrate_kbps": 6120},
            }
            if include_bdinfo
            else None
        ),
        "mediainfo": {
            "returncode": 0,
            "raw": "General\nComplete name : Example.mkv",
        },
        "ffprobe": {
            "returncode": 0,
            "raw": "[STREAM]\ncodec_name=hevc\n[/STREAM]",
        },
        "dovi_tool": {
            "status": "ok",
            "total_rpus": 1000,
            "fel_frames": 1000,
            "mel_frames": 0,
            "residuals_enabled_frames": 1000,
            "rpu_summary_raw": "Summary:\n  Frames: 1000\n  Profile: 7 (FEL)",
            "residual_check": {
                "decoded_frames": 1000,
                "non_neutral_frames": 990,
                "neutral_frames": 10,
                "neutral_sample_value": 512,
            },
        },
    }


def test_pinned_image_matches_nightly_date_tag():
    assert DV_ANALYZER_IMAGE.startswith("xbmc4lyfe/dv-analyzer:")
    tag = DV_ANALYZER_IMAGE.split(":", 1)[1]
    assert tag.endswith("-nightly")


@pytest.mark.parametrize(
    "bad_value",
    [
        {"path": "/mnt/storage/movie.mkv"},
        {"nested": ["/Users/alice/Downloads/film.iso"]},
        "\\192.168.1.50\\media",
        "192.168.10.22",
        "http://nas.local/share",
    ],
)
def test_validate_sanitized_bundle_rejects_private_refs(bad_value):
    validate_sanitized_bundle({"tags": ["clean-tag", 42], "note": "safe"})
    with pytest.raises(SanitizationError):
        validate_sanitized_bundle(bad_value)


def test_build_docker_command_for_file_and_bdmv_dir(tmp_path: Path):
    media_file = tmp_path / "movie.mkv"
    media_file.write_bytes(b"0")
    out_dir = tmp_path / "out"
    temp_dir = tmp_path / "tmp"

    file_cmd = build_docker_command(
        media_file,
        out_dir,
        sanitize_name="Public.Movie.mkv",
        verify_residuals=True,
        playlist="00002.MPLS",
        temp_dir=temp_dir,
        probe_mb=64,
        skip_dovi=True,
        image_digest="sha256:" + "b" * 64,
    )
    assert f"{tmp_path}:/data:ro" in file_cmd
    assert "/data/movie.mkv" in file_cmd
    assert "--verify-residuals" in file_cmd
    assert "--playlist" in file_cmd and "00002.MPLS" in file_cmd
    assert "--temp-dir" in file_cmd and "/worktmp" in file_cmd
    assert "--probe-mb" in file_cmd and "64" in file_cmd
    assert "--skip-dovi" in file_cmd
    assert "--image-digest" in file_cmd

    bdmv_dir = tmp_path / "DISC_ROOT"
    bdmv_dir.mkdir()
    dir_cmd = build_docker_command(bdmv_dir, out_dir)
    assert f"{bdmv_dir}:/data:ro" in dir_cmd
    assert "/data" in dir_cmd


def test_normalize_analyzer_bundle_iso_and_mkv_variants():
    iso_bundle = _sample_bundle(include_bdinfo=True)
    iso_bundle["provenance"]["tools"]["bdinfo"]["repo"] = (
        "https://github.com/UniqProject/BDInfo/"
    )
    iso_record = normalize_analyzer_bundle(
        iso_bundle,
        identity="movie/1",
        bluray_url="https://www.blu-ray.com/movies/Example/1/",
    )
    assert iso_record["provenance"]["tools"]["bdinfo"]["repo"] == "UniqProject/BDInfo"
    assert iso_record["bdinfo"]["available"] is True
    assert iso_record["bdinfo"]["summary"]["el_bitrate_kbps"] == 6120
    assert iso_record["ffprobe"]["available"] is True
    assert iso_record["mediainfo"]["available"] is True
    assert (
        iso_record["provenance"]["tools"]["ffmpeg"]["commit"]
        == "76128e4db3178ad74f1283062d0c6c6923a22fc"
    )

    mkv_bundle = _sample_bundle(include_bdinfo=False)
    mkv_bundle["provenance"]["tools"] = {
        "ffprobe": mkv_bundle["provenance"]["tools"]["ffprobe"]
    }
    mkv_bundle["provenance"]["tools"]["extra_ignored"] = {"version": "x"}
    mkv_bundle["ffprobe"] = {"returncode": 1, "raw": "", "stderr": "probe failed"}
    mkv_record = normalize_analyzer_bundle(
        mkv_bundle,
        identity="tv/1399/season/8",
        season_key="tv/1399/season/8",
        note="Remux verified.",
    )
    assert mkv_record["bdinfo"]["available"] is False
    assert "input is mkv" in mkv_record["bdinfo"]["note"]
    assert mkv_record["ffprobe"]["available"] is False
    assert mkv_record["ffprobe"]["note"] == "probe failed"
    assert mkv_record["season_key"] == "tv/1399/season/8"
    assert mkv_record["note"] == "Remux verified."
    assert "extra_ignored" not in mkv_record["provenance"]["tools"]


def test_evidence_slug_and_save_and_load_index(tmp_path: Path):
    empty_idx = load_evidence_index(tmp_path / "missing")
    assert empty_idx == {"by_url": {}, "by_season": {}, "by_identity": {}}

    assert evidence_slug("tv/1399/season/8") == "tv-1399-season-8"
    with pytest.raises(ValueError):
        evidence_slug("///")

    evidence_dir = tmp_path / "evidence"
    target = save_evidence_bundle(
        "movie/75656",
        _sample_bundle(include_bdinfo=False),
        evidence_dir=evidence_dir,
        bluray_url="https://www.blu-ray.com/movies/Now-You-See-Me-4K-Blu-ray/318177/",
    )
    assert target.name == "movie-75656.json"
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert saved["identity"] == "movie/75656"

    save_evidence_bundle(
        "tv/1399/season/8",
        _sample_bundle(include_bdinfo=True),
        evidence_dir=evidence_dir,
        season_key="tv/1399/season/8",
    )

    loaded = load_evidence_index(evidence_dir)
    assert (
        "https://www.blu-ray.com/movies/Now-You-See-Me-4K-Blu-ray/318177"
        in loaded["by_url"]
    )
    assert "tv/1399/season/8" in loaded["by_season"]
    assert "movie/75656" in loaded["by_identity"]


def test_relative_paths_null_returncode_renormalization_and_cli(
    tmp_path: Path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "rel.mkv").write_bytes(b"0")
    (tmp_path / "bdmv_dir").mkdir()
    cmd_file = build_docker_command("rel.mkv", "out_dir", temp_dir="work_tmp")
    assert f"{tmp_path.resolve()}:/data:ro" in cmd_file
    assert f"{(tmp_path / 'out_dir').resolve()}:/out" in cmd_file
    assert f"{(tmp_path / 'work_tmp').resolve()}:/worktmp" in cmd_file
    cmd_dir = build_docker_command("bdmv_dir", "out_dir")
    assert f"{(tmp_path / 'bdmv_dir').resolve()}:/data:ro" in cmd_dir
    assert "--sanitize-name" in cmd_dir and "bdmv_dir" in cmd_dir

    # Preserve existing note & handle returncode=None on re-normalization.
    normalized = normalize_analyzer_bundle(_sample_bundle(include_bdinfo=False))
    normalized["ffprobe"]["returncode"] = None
    renormalized = normalize_analyzer_bundle(normalized, identity="movie/99")
    assert renormalized["bdinfo"]["available"] is False
    assert "input is mkv" in renormalized["bdinfo"]["note"]
    assert renormalized["ffprobe"]["available"] is True

    # Test scripts/analyze_media.py CLI wrapper with --from-json, --media, and error path.
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "analyze_media",
        Path(__file__).resolve().parents[1] / "scripts/analyze_media.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)

    src_json = tmp_path / "bundle.json"
    sample = _sample_bundle(include_bdinfo=False)
    sample["input_name"] = "Example.2024-GROUP.mkv"
    sample["ffprobe"]["raw"] = "filename=Example.2024-GROUP.mkv"
    src_json.write_text(json.dumps(sample))
    ev_dir = tmp_path / "ev"
    assert (
        mod.main(
            [
                "--identity",
                "movie/75656",
                "--from-json",
                str(src_json),
                "--sanitize-name",
                "Example.2024.mkv",
                "--evidence-dir",
                str(ev_dir),
            ]
        )
        == 0
    )
    written_bundle = json.loads((ev_dir / "movie-75656.json").read_text())
    assert written_bundle["input_name"] == "Example.2024.mkv"
    assert "-GROUP" not in written_bundle["ffprobe"]["raw"]

    def fake_run(cmd, check=False):
        out_idx = cmd.index("-o") if "-o" in cmd else cmd.index("--output-dir")
        _ = out_idx
        out_mount = [a for a in cmd if isinstance(a, str) and a.endswith(":/out")][0]
        host_out = Path(out_mount[:-5])
        (host_out / "evidence.json").write_text(
            json.dumps(_sample_bundle(include_bdinfo=True))
        )

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    assert (
        mod.main(
            [
                "--identity",
                "movie/411",
                "--media",
                str(tmp_path / "rel.mkv"),
                "--evidence-dir",
                str(ev_dir),
            ]
        )
        == 0
    )
    assert (ev_dir / "movie-411.json").is_file()

    with pytest.raises(SystemExit):
        mod.main(["--identity", "movie/1"])
