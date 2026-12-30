import json
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from dashboard import build_dashboard
import retail


def test_public_reference_on_dashboard(tmp_path):
    build_dashboard([], tmp_path)
    page = BeautifulSoup((tmp_path / "index.html").read_text(), "html.parser")
    data = json.loads(page.select_one("#retail-data").string)
    assert json.loads(page.select_one("#release-data").string) == []
    assert json.loads((tmp_path / "releases.json").read_text()) == []
    downloads = {a["href"] for a in page.select("#retail a[download]")}
    assert downloads == {
        "data/retail/products.json",
        "data/retail/sets.json",
        "docs/retail.md",
    }
    for name in downloads:
        published = tmp_path / name
        assert published.read_bytes() == (retail.ROOT / name).read_bytes()
        if name.endswith(".json"):
            assert data[Path(name).stem] == json.loads(published.read_text())
    urls = {v["url"] for k in ("products", "sets") for v in data[k].values()}
    assert data["notes"].keys() <= urls
    for product in [*data["products"].values(), *data["sets"].values()]:
        if "barcode_status" in product or "components" in product:
            assert data["notes"][product["url"]]
    notes = data["notes"][data["products"]["359557"]["url"]]
    assert notes[0][0] == "Criterion UHD and Blu-ray combo."
    assert notes[1][1].startswith("https://baystvideo.com/")
    assert len(data["notes"][data["sets"]["231565"]["url"]]) == 2


def test_only_reviewed_files_and_script_safe_json(tmp_path, monkeypatch):
    monkeypatch.setattr(retail, "ROOT", tmp_path)
    path = tmp_path / "data/retail"
    path.mkdir(parents=True)
    (path / "products.json").write_text(
        '{"1":{"title":"</script>","url":"https://example.org/new","barcode_status":"unresolved"}}'
    )
    (path / "sets.json").write_text("{}")
    (path / "private.html").write_text("private")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/retail.md").write_text("| [Title](https://example.org) | <b> |")
    dist = tmp_path / "site"
    payload = retail.build_retail(dist)
    assert "<" not in payload
    assert json.loads(payload)["products"]["1"]["title"] == "</script>"
    assert json.loads(payload)["notes"]["https://example.org/new"]
    assert not (dist / "data/retail/private.html").exists()


def test_reject_malformed_guide():
    with pytest.raises(ValueError, match="Unexpected retail"):
        retail._notes("| [Broken](not-a-listing) | Note |")
