import base64
import importlib
import json
from pathlib import Path

import pytest


@pytest.fixture
def api(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("archive_movie_evidence")


def test_exact_key(api):
    name = "Disclosure.Day.2026.2160p.USA.UHD.Blu-ray.DV.HDR.HEVC.TrueHD.7.1.Atmos-TMT"
    assert (
        api.destination("1275779", name).name
        == "IRUXGY3MN5ZXK4TFFZCGC6JOGIYDENROGIYTMMDQFZKVGQJOKVEEILSCNR2S24TBPEXEIVROJBCFELSIIVLEGLSUOJ2WKSCEFY3S4MJOIF2G233TFVKE2VA"
    )
    for bad in ["../x", "x" * 160, "test.nzb"]:
        with pytest.raises(ValueError):
            api.destination("1", bad)


def test_archive(api, tmp_path):
    name = "Movie.2026.PROPER"
    p = tmp_path / name / "Evidence"
    p.mkdir(parents=True)
    (tmp_path / "releases.json").write_text(
        json.dumps([{"tmdb_id": "1", "movie_title": "Movie"}])
    )
    files = {k: b"{}" for k in api.REPORTS}
    files["evidence.json"] = json.dumps({"input_name": name}).encode()
    files["dovi_tool.json"] = b'{"rpu_summary_raw":"Summary"}'
    files["unpack.log"] = b"/Users/private"

    def save():
        for k, v in files.items():
            (p / k).write_bytes(v)
        (p / "SHA256SUMS").write_bytes(api.checksums(files))

    save()
    path = api.archive("1", p, tmp_path)
    assert (path / "dovi_tool.txt").read_bytes() == b"Summary"
    assert not (path / "unpack.log").exists()
    assert api.archive("1", p, tmp_path) == path
    assert api.archived("1", name, tmp_path)
    assert not api.archived("1", name.lower(), tmp_path)
    (p / "bdinfo.txt").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Check failed"):
        api.archive("1", p, tmp_path)
    for value in (b"changed", b"/Users/private", b"https://example.com"):
        files["bdinfo.txt"] = value
        save()
        with pytest.raises(ValueError):
            api.archive("1", p, tmp_path)
    (path / "README.md").write_text("modified")
    with pytest.raises(ValueError):
        api.archived("1", name, tmp_path)
    (p.parent / "campaign.json").write_text('{"tmdb":"2"}')
    with pytest.raises(ValueError, match="Campaign"):
        api.archive("1", p, tmp_path)


def test_published_packets(api):
    for folder in (api.DATA / "evidence/movies").glob("*/*"):
        name = base64.b32decode(folder.name + "=" * (-len(folder.name) % 8)).decode()
        assert api.archived(folder.parent.name, name)
        for file in folder.iterdir():
            if file.name != "README.md":
                assert f"]({file.name})" in (folder / "README.md").read_text()
