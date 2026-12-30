from contextlib import nullcontext
from io import BytesIO
import json
from types import SimpleNamespace

import httpx
from PIL import Image
import pytest

from credits import Sources
import retail_refresh as retail

URL = "https://www.blu-ray.com/movies/Example-4K-Blu-ray/123/"
COVER = f"{retail.IMAGE}123_back.jpg?t=1"
PAGE = f"""
<meta property="og:url" content="{URL}">
<section><div><h1>Example 4K Blu-ray</h1></div>
<img src="https://images.static-bluray.com/flags/JP.png">
<meta itemprop="mpn" content="AB-12"></section>
<span class="subheadingtitle">SteelBook</span>
<a title="Release Date January 1, 2025">Jan 1, 2025</a>
<img src="{COVER}"><a href="{COVER}"></a>
<img src="{retail.IMAGE}124_back.jpg"><img src="https://other.example/123_back.jpg">
"""
ROW = dict(
    movie_title="Example",
    tmdb_id=1,
    release_date="2024",
    bluray_release_date="2025-01-01",
    bluray_url=URL,
    fel_evidence=dict(evidence_type="disc", quote="Verified FEL"),
)


@pytest.fixture
def sources(tmp_path, monkeypatch):
    (tmp_path / "products.json").write_text("{}")
    (tmp_path / "sets.json").write_text("{}")
    with Sources(tmp_path / "cache") as result:
        monkeypatch.setattr(result, "public_html", lambda url: PAGE)
        monkeypatch.setattr(result.limiter, "wait", lambda url: None)
        yield result


def test_exact_product_and_market():
    data = retail.listing(URL, PAGE)
    assert data["images"] == [COVER]
    assert data["product"] == dict(
        url=URL,
        market="JP",
        title="Example 4K Blu-ray",
        listing_date="2025-01-01",
        edition="SteelBook",
        identifiers={"catalog_number": "AB-12"},
    )
    for invalid in (
        "",
        PAGE.replace(URL, URL + "2"),
        PAGE.replace("4K Blu-ray", "Blu-ray"),
        PAGE.replace("JP.png", "x.png"),
    ):
        assert retail.listing(URL, invalid) is None


def client(body):
    return httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200, content=body, headers={"content-type": "image/jpeg"}
            )
        )
    )


@pytest.mark.parametrize(
    ("codes", "kind"),
    [
        (["4901234567894", "invalid"], "jan"),
        (["043396651623", "0043396651623"], "upc"),
        (["043396651623", "3701432074412"], None),
    ],
)
def test_collect_and_cache_only_new_approved_listings(
    tmp_path, sources, monkeypatch, codes, kind
):
    jpeg = BytesIO()
    Image.new("RGB", (32, 32)).save(jpeg, format="JPEG")
    monkeypatch.setattr(
        retail.zxingcpp,
        "read_barcodes",
        lambda im: (
            [
                SimpleNamespace(text=s, format=retail.zxingcpp.BarcodeFormat.EAN13)
                for s in codes
            ]
            + [SimpleNamespace(text="123456789012", format="QR")]
        ),
    )
    products = tmp_path / "products.json"
    with client(jpeg.getvalue()) as http:
        retail.refresh([], [ROW, ROW], tmp_path, sources, http)
    with Image.open(tmp_path / "covers/123_back.webp") as image:
        assert image.format == "WEBP" and not image.getexif()
    result = products.read_text()
    item = json.loads(result)["123"]
    ids = item["identifiers"]
    if kind:
        assert ids[kind] == ids["gtin"] == codes[0]
        assert item["barcode_evidence"] == "back_cover"
    else:
        assert item["barcode_status"] == "unresolved" and "gtin" not in ids
    monkeypatch.setattr(
        sources, "public_html", lambda url: pytest.fail("unexpected fetch")
    )
    retail.refresh([], [ROW], tmp_path, sources, None)
    products.write_text("{}")
    retail.refresh([], [ROW], tmp_path, sources, None)
    assert products.read_text() == result


def test_skip_unreviewed_and_unavailable(tmp_path, sources, monkeypatch):
    old = dict(ROW, tmdb_id=2)
    hybrid = dict(ROW, fel_evidence=dict(evidence_type="disc", quote="hybrid"))
    retail.refresh(
        [old],
        [
            old,
            hybrid,
            dict(ROW, bluray_url=""),
            dict(ROW, bluray_release_date="2025-01-02"),
        ],
        tmp_path,
        sources,
        None,
    )
    assert not (tmp_path / "covers").exists()

    def missing(url):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(sources, "public_html", missing)
    retail.refresh(
        [], [dict(ROW, bluray_url=URL.replace("123", "124"))], tmp_path, sources, None
    )
    assert (tmp_path / "products.json").read_text() == "{}"


def test_ignore_other_products_and_unreadable_images(tmp_path, sources, monkeypatch):
    listing = {"images": ["https://other.example/123_back.jpg", COVER]}
    with client(b"bad") as http:
        assert not retail._images(sources, http, listing, "123", tmp_path)
    assert not (tmp_path / "123_back.webp").exists()
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(302))
    ) as http:
        assert retail._cover(http, COVER) is None
    with client(b"image") as http:
        monkeypatch.setattr(
            Image,
            "open",
            lambda *a, **kw: nullcontext(SimpleNamespace(width=5001, height=5000)),
        )
        assert retail._cover(http, COVER) is None
        monkeypatch.setattr(retail, "MAX_BYTES", 4)
        assert retail._cover(http, COVER) is None


def test_refresh_before_review_and_deploy_only_after_merge():
    from pathlib import Path

    workflow = Path(".github/workflows/pages.yml").read_text()
    assert (
        workflow.index("python -m metadata_recovery")
        < workflow.index("python -m retail_refresh")
        < workflow.index("git add data/retail/products.json data/retail/covers")
        < workflow.index("git commit")
    )
    deploy = Path(".github/workflows/deploy-pages.yml").read_text()
    assert "FEL_CLOUDFLARE" in deploy and "retail_refresh" not in deploy
