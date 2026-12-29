"""Identity-bound release credits. Cache only successful public metadata."""

import hashlib
import json
import os
import re
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import unquote

from bs4 import BeautifulSoup
from crw import CrwClient

from fetcher import DomainRateLimiter, USER_AGENT

TTL = 7 * 86400


def known(value):
    return isinstance(value, str) and value.strip().casefold() not in {
        "",
        "unknown",
        "n/a",
        "none",
        "—",
        "-",
    }


def distributor(html, url):
    soup = BeautifulSoup(html, "html.parser")
    canonical = soup.select_one('link[rel="canonical"][href]')
    if not canonical or unquote(canonical["href"]) != unquote(url):
        return ""
    cells = [
        label.find_next_sibling("td")
        for label in soup.select("table.infobox th")
        if label.get_text(" ", strip=True) == "Distributed by"
    ]
    if len(cells) != 1 or not cells[0]:
        return ""
    cell = cells[0]
    for ref in cell.select("sup, style"):
        ref.decompose()
    # A line break often separates territory-specific distributors.
    if len(cell.select("li")) > 1:
        return ""
    for br in cell.select("br"):
        br.replace_with(" | ")
    name = " ".join(cell.get_text(" ", strip=True).split())
    name = name.replace("Studios | Motion Pictures", "Studios Motion Pictures")
    if "|" in name or not known(name):
        return ""
    through = re.fullmatch(r".+?\(through ([^)]+)\)", name)
    return through[1].strip() if through else name


class Sources(ExitStack):
    """Share one local CRW session per run, opened only on film cache misses."""

    def __init__(self, root: Path):
        super().__init__()
        self.root = root
        self.limiter = DomainRateLimiter()
        self.crw = None

    def cached(self, key, load, required):
        digest = hashlib.sha256(json.dumps(key).encode()).hexdigest()
        path = self.root / f"{digest}.json"

        def complete(record):
            return isinstance(record, dict) and all(
                known(record.get(k)) for k in required
            )

        try:
            if time.time() - path.stat().st_mtime < TTL:
                saved = json.loads(path.read_text())
                if complete(saved):
                    return saved
        except (FileNotFoundError, ValueError):
            pass
        record = load()
        if complete(record):
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(record))
            temporary.replace(path)
        return record

    def movie_studio(self, client, row):
        imdb = row.get("imdb_id") or ""
        mid = str(row.get("tmdb_id") or "")
        if re.fullmatch("tt[0-9]{7,10}", imdb):
            prop, identifier = "P345", imdb
        elif re.fullmatch("[1-9][0-9]*", mid):
            prop, identifier = "P4947", mid
        else:
            return ""
        return self.cached(
            ("film", prop, identifier),
            lambda: {"film_studio": self._lookup(client, prop, identifier)},
            ["film_studio"],
        )["film_studio"]

    def _lookup(self, client, prop, identifier):
        query = f"""SELECT DISTINCT ?item ?article WHERE {{
          ?item wdt:{prop} "{identifier}" .
          ?article schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> .
        }}"""
        data = (
            client.get(
                "https://query.wikidata.org/sparql",
                params={"format": "json", "query": query},
                headers={"User-Agent": USER_AGENT},
                timeout=30,
            )
            .raise_for_status()
            .json()
        )
        matches = data["results"]["bindings"]
        if len(matches) != 1:
            return ""
        url = matches[0]["article"]["value"]
        if not re.fullmatch(r"https://en\.wikipedia\.org/wiki/[^?#\s]+", url):
            return ""
        return distributor(self.public_html(url), url)

    def public_html(self, url):
        return self.public_page(url)[1]

    def public_page(self, url, redirect=None):
        if os.getenv("CRW_LOCAL") != "1":
            raise ValueError("Local CRW required")
        if self.crw is None:
            self.crw = self.enter_context(CrwClient())
        self.limiter.wait(url)
        page = self.crw.scrape(
            url,
            formats=["rawHtml"],
            only_main_content=False,
            render_js=False,
            maxAge=TTL * 1000,
            maxLength=0,
        )
        meta = page["metadata"]
        if meta["statusCode"] != 200:
            return url, ""
        final = meta["sourceURL"]
        if unquote(final) == unquote(url):
            return url, page["rawHtml"]
        if redirect and redirect.fullmatch(final):
            return final, page["rawHtml"]
        return url, ""
