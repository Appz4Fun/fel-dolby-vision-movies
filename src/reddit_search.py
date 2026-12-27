"""Prioritize independent disc reports for missing CoreElecOS leads."""

import json
import re
from pathlib import Path
from urllib.parse import quote_plus
from datetime import date
from bs4 import BeautifulSoup
import bdinfo
from fetcher import Fetcher
from merge import canonical_title_key
from reddit_review import compare


def lookup(client, title, year):
    search = client.fetch(
        "https://hdencode.org/?s=" + quote_plus(f"{title} {year} UHD"),
        raise_on_error=False,
    )
    if search.error:
        return "search_failed", []
    urls = dict.fromkeys(
        a["href"]
        for a in BeautifulSoup(search.text, "html.parser").select("a[href]")
        if re.fullmatch(r"https://hdencode\.org/bd[a-zA-Z0-9%-]+/", a["href"])
        and year in a["href"]
        and re.search("uhd|2160", a["href"], re.I)
    )
    result = "no_disc" if not urls else "unverified"
    matches = []
    for url in list(urls)[:3]:
        page = client.fetch(url, raise_on_error=False)
        if page.error:
            result = "fetch_failed"
            continue
        record = bdinfo.source_record(page.text)
        report = bdinfo.parse(record) if record else None
        if (
            report
            and report.year == year
            and canonical_title_key(report.title) == canonical_title_key(title)
            and report.enhancement > 2100
        ):
            matches.append(url)
    return ("review", matches) if matches else (result, [])


def prioritize(candidates, catalog, output, priority, cache):
    rows = compare(candidates, catalog, catalog, output)
    queue = [
        r
        for r in rows
        if r["result"] == "needs_evidence" and canonical_title_key(r["title"])
    ]
    urls = []
    with Fetcher(cache_dir=cache) as client:
        for origin in ("reply", "post"):
            group = [r for r in queue if r["origin"] == origin]
            start = date.today().toordinal() * 10 % max(1, len(group))
            for row in (group[start:] + group[:start])[:10]:
                row["lookup"], row["reports"] = lookup(
                    client, row["title"], row["year"]
                )
                urls.extend(row["reports"])
    Path(output).write_text(json.dumps(rows, indent=2))
    Path(priority).write_text(json.dumps(list(dict.fromkeys(urls))))
    print(
        f"CoreElecOS missing={len(queue)} searched={sum('lookup' in row for row in queue)} reports={len(urls)}"
    )
