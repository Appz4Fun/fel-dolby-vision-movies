"""Integrity checks for the public package reference, separate from FEL evidence."""

import json
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RETAIL = ROOT / "data" / "retail"
DISC_URL = re.compile(r"https://www\.blu-ray\.com/movies/[A-Za-z0-9:.-]+/([0-9]+)/")
PUBLISHER = "SQEX-20087-8"
BASE = {"title", "market", "url", "listing_date", "identifiers"}


def unique_keys(items):
    obj = dict(items)
    assert len(obj) == len(items)
    return obj


def load(name):
    return json.loads(
        (RETAIL / name).read_text(encoding="utf-8"), object_pairs_hook=unique_keys
    )


PRODUCTS = load("products.json")
SETS = load("sets.json")


def check_product(key, product):
    if key == PUBLISHER:
        assert (
            product["url"]
            == f"https://www.jp.square-enix.com/music/lineup/item/{PUBLISHER}.html"
        )
    else:
        assert DISC_URL.fullmatch(product["url"])[1] == key
    assert re.fullmatch("[A-Z]{2}", product["market"])
    assert product["title"].strip()
    for field in ("title", "edition", "set_title"):
        if field in product:
            assert re.fullmatch(
                r"""[\w !"#&'()*+,\-./:;?|\[\]·–’△、『』・：？]{1,190}""",
                product[field],
            )
            assert "//" not in product[field]
    for field, value in product.items():
        if field.endswith("_date"):
            assert date.fromisoformat(value).isoformat() == value


def check_codes(codes):
    allowed = {
        "gtin",
        "upc",
        "ean",
        "jan",
        "catalog_number",
        "distributor_catalog_number",
        "distributor_sku",
        "article_number",
    }
    assert codes and codes.keys() <= allowed
    for value in codes.values():
        assert re.fullmatch("[A-Za-z0-9][A-Za-z0-9/-]{0,14}", value)
    gtin = codes.get("gtin")
    if gtin is None:
        assert not codes.keys() & {"upc", "ean", "jan"}
        return
    assert re.fullmatch("[0-9]{12,13}", gtin)
    assert (
        sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(reversed(gtin)))
        % 10
        == 0
    )
    if len(gtin) == 12:
        assert codes["upc"] == gtin and "ean" not in codes and "jan" not in codes
    else:
        assert codes["ean"] == gtin and "upc" not in codes
        if "jan" in codes:
            assert codes["jan"] == gtin and gtin.startswith(("45", "49"))


def test_public_product_fields_and_code_scope():
    extra = {
        "edition",
        "initial_date",
        "general_retail_date",
        "reviewed_date",
        "barcode_evidence",
        "barcode_status",
        "check_packaging",
        "set_identifiers",
        "set_url",
        "set_title",
        "package_ids",
        "variants",
        "bundle_contents",
    }
    for key, p in PRODUCTS.items():
        assert p.keys() <= BASE | extra
        check_product(key, p)
        assert p.get("check_packaging", True) is True
        # Retail, shared, variant and unresolved codes are mutually exclusive.
        direct = "gtin" in p.get("identifiers", {})
        scopes = {
            "set_identifiers",
            "variants",
            "barcode_status",
            "package_ids",
            "bundle_contents",
        }
        assert int(direct) + len(p.keys() & scopes) == 1
        if "identifiers" in p:
            check_codes(p["identifiers"])
            assert direct or p["barcode_status"] == "unresolved"
        if direct:
            assert p["barcode_evidence"] in {
                "back_cover",
                "retailer_match",
                "retailer_link",
                "publisher",
                "edition_review",
            }
        elif "set_identifiers" in p:
            assert p["barcode_evidence"] == "box_set"
            assert "gtin" in p["set_identifiers"]
            check_codes(p["set_identifiers"])
        else:
            assert "barcode_evidence" not in p
        if "set_url" in p or "set_title" in p:
            assert "set_identifiers" in p
        if "set_url" in p:
            assert DISC_URL.fullmatch(p["set_url"])
        if "barcode_status" in p:
            assert p["barcode_status"] == "unresolved"
        if "variants" in p:
            variants = p["variants"]
            assert set(variants) in (
                {"first_printing", "second_printing"},
                {"ntsc_vhs_bundle", "pal_vhs_bundle"},
            )
            assert len({v["gtin"] for v in variants.values()}) == len(variants)
            for variant in variants.values():
                check_codes(variant)
        if "bundle_contents" in p:
            urls = p["bundle_contents"]
            assert len(set(urls)) == len(urls) >= 2
            assert all(DISC_URL.fullmatch(u) and u != p["url"] for u in urls)


def test_sets_and_components_agree_in_both_directions():
    links = set()
    for key, p in PRODUCTS.items():
        if "package_ids" in p:
            boxes = p["package_ids"]
            assert boxes and boxes == sorted(set(boxes))
            assert "identifiers" not in p
            links.update((box, key) for box in boxes)
    reverse = set()
    for box, b in SETS.items():
        assert b.keys() <= BASE | {"components", "evidence"}
        check_product(box, b)
        assert b["components"] and b["components"] == sorted(set(b["components"]))
        assert box not in b["components"]
        reverse.update((box, key) for key in b["components"])
        if b["evidence"] == "contents_only":
            assert "identifiers" not in b
        else:
            assert b["evidence"] in {"artwork", "product_page", "retailer_or_label"}
            check_codes(b["identifiers"])
            assert "gtin" in b["identifiers"]
        if box in PRODUCTS:
            assert b["url"] == PRODUCTS[box]["url"]
            assert b.get("identifiers", {}).get("gtin") == PRODUCTS[box].get(
                "identifiers", {}
            ).get("gtin")
    assert links == reverse
    assert ("389267", "389268") in links
    assert ("231565", "231560") in links


def test_edition_specific_codes_and_significant_zeroes():
    assert PRODUCTS["422837"]["identifiers"]["upc"] == "043396651623"
    assert PRODUCTS["373996"]["identifiers"]["upc"] == "767685170342"
    assert PRODUCTS["373997"]["identifiers"]["upc"] == "767685170311"
    assert PRODUCTS["380061"]["barcode_status"] == "unresolved"
    assert PRODUCTS["331119"]["set_identifiers"]["upc"] == "191329242780"
    assert PRODUCTS["301615"]["barcode_status"] == "unresolved"
    assert "distributor_sku" in PRODUCTS["301615"]["identifiers"]
