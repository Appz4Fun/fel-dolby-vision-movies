"""Collect public retail metadata after FEL approval. Never infer FEL from packaging."""

from __future__ import annotations

from base64 import b64decode, b64encode
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sys

from bs4 import BeautifulSoup
from crw import CrwError
import httpx
from PIL import Image
import zxingcpp

from bluray import DISC, _disc_date
from credits import Sources
from metadata_recovery import identity

TEXT = re.compile(r"""[\w !"#&'()*+,\-./:;?|\[\]·–’△、『』・：？]{1,190}""")
IMAGE = "https://images.static-bluray.com/movies/covers/"
MAX_BYTES = 10_000_000


def _text(tag):
    value = " ".join(tag.stripped_strings) if tag else ""
    return value if TEXT.fullmatch(value) and "//" not in value else ""


def listing(url, html):
    """Accept the exact product only. Ignore recommendation images and retailer search links."""
    soup = BeautifulSoup(html, "html.parser")
    canonical = soup.select_one('meta[property="og:url"]')
    heading = soup.find("h1")
    title = _text(heading)
    if not canonical or canonical.get("content") != url or "4K Blu-ray" not in title:
        return None
    flags = {
        match[1]
        for tag in heading.parent.parent.select('img[src*="/flags/"]')
        if (match := re.search(r"/flags/([A-Z]{2})\.png$", tag["src"]))
    }
    if len(flags) != 1:
        return None
    pid = url.split("/")[-2]
    product = dict(url=url, title=title, market=flags.pop())
    if edition := _text(soup.select_one(".subheadingtitle")):
        product["edition"] = edition
    if date := _disc_date(soup):
        product["listing_date"] = date
    # Only an explicitly labelled product code on the main product is a catalog number.
    codes = {
        tag.get("content", "")
        for tag in heading.parent.parent.select('[itemprop="mpn"]')
    }
    if len(codes) == 1 and re.fullmatch(
        "[A-Za-z0-9][A-Za-z0-9/-]{0,14}", code := codes.pop()
    ):
        product["identifiers"] = {"catalog_number": code}
    images = re.findall(
        re.escape(IMAGE + pid) + r"_(?:slip)?back\.jpg(?:\?t=[0-9]+)?(?=[\"' )<])", html
    )
    return {"product": product, "images": list(dict.fromkeys(images)), "url": url}


def _valid(code):
    return (
        bool(re.fullmatch("[0-9]{12,13}", code))
        and len(set(code)) >= 3
        and sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(code[::-1])) % 10
        == 0
    )


def _cover(client, url):
    with client.stream("GET", url) as response:
        if (
            response.status_code != 200
            or response.headers.get("content-type", "").split(";")[0] != "image/jpeg"
        ):
            return None
        data = BytesIO()
        for chunk in response.iter_bytes(65536):
            data.write(chunk)
            if data.tell() > MAX_BYTES:
                return None
    with Image.open(data, formats=["JPEG"]) as picture:
        if picture.width * picture.height > 24_000_000:
            return None
        rgb = picture.convert("RGB")
        # Readers can return UPC-A as EAN-13 padded with one extra zero.
        # Keep all significant leading zeroes and ignore unrelated QR payloads.
        codes = sorted(
            {
                b.text[1:] if len(b.text) == 13 and b.text.startswith("0") else b.text
                for b in zxingcpp.read_barcodes(rgb)
                if b.format
                in (zxingcpp.BarcodeFormat.EAN13, zxingcpp.BarcodeFormat.UPCA)
                and _valid(b.text)
            }
        )
        rgb.thumbnail((1280, 1600))
        # Re-encode pixels only. No source file, EXIF, cookies or raw HTML is published.
        rgb.info.clear()
        result = BytesIO()
        rgb.save(result, format="WEBP", quality=82)
        return {"image": b64encode(result.getvalue()).decode("ascii"), "codes": codes}


def _images(sources, client, record, pid, covers):
    codes = set()
    for url in record["images"]:
        if not re.fullmatch(
            re.escape(IMAGE + pid) + r"_(?:slip)?back\.jpg(?:\?t=[0-9]+)?", url
        ):
            continue
        path = covers / (url.split("?")[0].rsplit("/", 1)[1][:-4] + ".webp")
        try:

            def load():
                sources.limiter.wait(url)
                return _cover(client, url)

            scan = sources.cached(["cover-v1", url], load, ("image",))
            if scan:
                covers.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b64decode(scan["image"], validate=True))
                codes.update(scan["codes"])
        except (httpx.HTTPError, OSError, ValueError, Image.DecompressionBombError):
            print(f"Cover unavailable for listing {pid}")
    return codes


def refresh(base, releases, root, sources, client):
    existing = {identity(r) for r in base}
    path = root / "products.json"
    products = json.loads(path.read_text())
    known = set(products) | set(json.loads((root / "sets.json").read_text()))
    seen = set()
    added = gaps = 0
    for row in releases:
        url = row.get("bluray_url") or ""
        evidence = row["fel_evidence"]
        if (
            identity(row) in existing
            or not DISC.fullmatch(url)
            or "%" in url
            or evidence["evidence_type"] == "maintainer-attestation"
            or "hybrid" in evidence["quote"].lower()
        ):
            continue
        pid = url.split("/")[-2]
        if pid in seen or pid in known:
            continue
        seen.add(pid)
        try:
            record = sources.cached(
                ["retail-v1", url],
                lambda: listing(url, sources.public_html(url)),
                ("url",),
            )
        except (CrwError, ValueError, KeyError, TypeError, httpx.HTTPError):
            record = None
        date = row.get("bluray_release_date")
        if (
            not record
            or record["product"]["url"] != url
            or (date and record["product"].get("listing_date", date) != date)
        ):
            gaps += 1
            print(f"Retail listing {pid} needs review")
            continue
        product = record["product"]
        codes = _images(sources, client, record, pid, root / "covers")
        if len(codes) == 1:
            code = codes.pop()
            ids = product.setdefault("identifiers", {})
            ids["gtin"] = code
            ids["upc" if len(code) == 12 else "ean"] = code
            if len(code) == 13 and code.startswith(("45", "49")):
                ids["jan"] = code
            product["barcode_evidence"] = "back_cover"
        else:
            product["barcode_status"] = "unresolved"
            print(f"Listing {pid} needs barcode review")
        products[pid] = product
        added += 1
    if added:
        path.write_text(
            json.dumps(dict(sorted(products.items())), ensure_ascii=False, indent=2)
            + "\n"
        )
    print(f"New retail listings: {added}, skipped for manual review: {gaps}")


if __name__ == "__main__":
    cache = Path(os.environ["FEL_CREDIT_CACHE"])
    with (
        Sources(cache) as sources,
        httpx.Client(timeout=15, follow_redirects=False) as client,
    ):
        refresh(
            json.loads(Path(sys.argv[1]).read_text()),
            json.loads(Path("data/releases.json").read_text()),
            Path("data/retail"),
            sources,
            client,
        )
