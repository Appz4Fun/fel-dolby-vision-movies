"""Prioritize independent disc reports for missing CoreElecOS leads."""

import json
import re
from pathlib import Path
from urllib.parse import quote_plus
import os
from credits import Sources
from bs4 import BeautifulSoup
import bdinfo
from fetcher import Fetcher
from merge import canonical_title_key
from reddit_review import compare


def lookup(client, title, year, audit=None):
    results = []
    for name in re.split(r"(?i)\s+aka\s+", title):
        results.append(search_one(client, name, year, audit))
    matches = list(dict.fromkeys(url for _, urls in results for url in urls))
    if matches:
        return "review", matches
    return next((status for status, _ in results if status != "no_disc"), "no_disc"), []


def search_one(client, title, year, audit):
    query = " ".join(re.findall(r"\w+", title))
    search = client.fetch(
        "https://hdencode.org/?s=" + quote_plus(f"{query} {year} UHD"),
        raise_on_error=False,
    )
    if search.error or not search.text.strip():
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
        if not report:
            reason = "incomplete or invalid main feature"
            for comment in BeautifulSoup(page.text, "html.parser").select(
                ".wc-comment-right[id]"
            ):
                if re.fullmatch(r"comment-\d+", comment["id"]) and re.search(
                    r"Playlist: *\d{5}\.MPLS", comment.get_text(), re.I
                ):
                    reason = "manual review: separate playlist in reader comment"
                    url += "#" + comment["id"]
                    break
        elif report.year != year or canonical_title_key(
            report.title
        ) != canonical_title_key(title):
            reason = "title/year mismatch"
        elif report.enhancement <= 2100 and not bdinfo.verified_fel(record, url):
            reason = "below FEL threshold"
        else:
            reason = "review"
            matches.append(url)
        if audit is not None:
            audit.append(
                dict(
                    url=url, reason=reason, kbps=report.enhancement if report else None
                )
            )
    return ("review", matches) if matches else (result, [])


def prioritize(candidates, catalog, output, priority, cache):
    rows = compare(candidates, catalog, catalog, output)
    queue = [
        r
        for r in rows
        if r["result"] == "needs_evidence" and canonical_title_key(r["title"])
    ]
    urls = []
    with (
        Fetcher(cache_dir=cache) as client,
        Sources(Path(os.getenv("FEL_DISC_CACHE") or cache)) as store,
    ):

        def run(title, year):
            audit = []
            status, reports = lookup(client, title, year, audit)
            return dict(
                lookup=status,
                reports=reports,
                checks=audit,
                complete="yes" if status == "review" else "",
            )

        for row in sorted(queue, key=lambda r: r["origin"] != "reply"):
            title, year = row["title"], row["year"]
            found = store.cached(
                ["hd-v1", title, year], lambda t=title, y=year: run(t, y), ["complete"]
            )
            row.update({k: found[k] for k in ("lookup", "reports", "checks")})
            urls.extend(row["reports"])
    Path(output).write_text(json.dumps(rows, indent=2))
    Path(priority).write_text(json.dumps(list(dict.fromkeys(urls))))
    print(
        f"CoreElecOS missing={len(queue)} searched={sum('lookup' in row for row in queue)} reports={len(urls)}"
    )
