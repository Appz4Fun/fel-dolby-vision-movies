from __future__ import annotations

from html import escape
import json
import re
from pathlib import Path
import shutil
from urllib.parse import urlencode

from models import UNKNOWN, FelRelease
from ratings import eligible, read_cache, scores
from retail import build_retail


RELEASE_GROUP_KEYS = frozenset({"group", "release_group", "release group"})


def build_dashboard(
    releases: list[FelRelease],
    output_dir: Path | str = "dist",
    poster_src: Path | str = "data/posters",
    ratings_path: Path | str = "data/ratings.json",
) -> None:
    dist = Path(output_dir)
    dist.mkdir(parents=True, exist_ok=True)
    sorted_releases = sorted(releases, key=_sort_key)
    _write_movie_lists(sorted_releases, dist)
    cache = read_cache(Path(ratings_path))
    payload = json.dumps(
        [_to_public_dict(release, cache) for release in sorted_releases],
        indent=2,
        ensure_ascii=False,
    )
    cards = "\n".join(
        _render_card(release, index) for index, release in enumerate(sorted_releases)
    )

    (dist / "releases.json").write_text(payload + "\n", encoding="utf-8")
    (dist / "index.html").write_text(
        _render_html(cards, payload, len(sorted_releases), build_retail(dist)),
        encoding="utf-8",
    )

    poster_source = Path(poster_src)
    if poster_source.is_dir():
        shutil.copytree(poster_source, dist / "posters", dirs_exist_ok=True)


def _write_movie_lists(releases: list[FelRelease], dist: Path) -> None:
    """Preserve the first (newest) occurrence. Only export validated identifiers."""
    movies = [r for r in releases if r.media_type == "movie" and r.fel_confirmed]
    imdb = dict.fromkeys(r.imdb_id for r in movies if eligible(r))
    tmdb = dict.fromkeys(
        int(r.tmdb_id) for r in movies if re.fullmatch(r"[1-9][0-9]*", str(r.tmdb_id))
    )
    (dist / "imdb.txt").write_text(
        "".join(f"{key}\n" for key in imdb), encoding="utf-8"
    )
    (dist / "letterboxd.csv").write_text(
        "tmdbID\n" + "".join(f"{key}\n" for key in tmdb), encoding="utf-8"
    )
    items = [{"media_type": "movie", "media_id": key} for key in tmdb]
    (dist / "tmdb.json").write_text(
        json.dumps({"items": items}) + "\n", encoding="utf-8"
    )


def _sort_key(release: FelRelease) -> tuple[int, str]:
    if release.release_date == UNKNOWN:
        return (1, "")
    return (0, _invert_date_text(release.release_date))


def _invert_date_text(value: str) -> str:
    return "".join(chr(255 - ord(character)) for character in value)


def _to_public_dict(release: FelRelease, cache: dict) -> dict[str, object]:
    data = release.to_dict()
    data["ratings"] = scores(release, cache)
    additional = data.get("additional_characteristics", {})
    if isinstance(additional, dict):
        data["additional_characteristics"] = {
            key: value
            for key, value in additional.items()
            if key.lower().replace("-", "_") not in RELEASE_GROUP_KEYS
        }
    return data


def _render_card(release: FelRelease, index: int) -> str:
    audio_formats = release.audio_formats or [UNKNOWN]
    audio_badges = "".join(
        f'<span class="badge">{escape(audio)}</span>' for audio in audio_formats
    )
    search_text = " ".join(
        [
            release.movie_title,
            release.release_date,
            release.film_studio,
            release.studio,
            release.production_company,
            release.bluray_release_date,
            release.english_audio,
            " ".join(audio_formats),
            " ".join(release.audio_languages),
            " ".join(release.hdr_formats),
        ]
    ).lower()
    if release.poster_path:
        poster_file = Path(release.poster_path).name
        poster = (
            f'<img class="poster" src="posters/{escape(poster_file, quote=True)}" '
            f'alt="{escape(release.movie_title, quote=True)}" loading="lazy">'
        )
    else:
        poster = f'<div class="poster-placeholder">{escape(release.movie_title)}</div>'
    tmdb_link = ""
    if release.release_url:
        tmdb_link = (
            f'<a href="{escape(release.release_url, quote=True)}" '
            f'rel="noreferrer">TMDB</a>'
        )
    bluray_link = ""
    if release.bluray_url:
        bluray_link = (
            f'<a href="{escape(release.bluray_url, quote=True)}" '
            f'rel="noreferrer">BR</a>'
        )
    src_control = '<span class="signals"></span>'
    return f"""<article data-card data-idx="{index}" \
data-search="{escape(search_text, quote=True)}">
  {poster}
  <div class="body">
    <h2>{escape(release.movie_title)}</h2>
    <div class="meta">{escape(release.release_date)} · UHD {escape(release.bluray_release_date or UNKNOWN)}</div>
    <div class="credit"><span>Studio</span>{escape(release.film_studio)}</div>
    <div class="credit"><span>Disc distributor</span>{escape(release.studio)}</div>
    <div class="credit"><span>Production company</span>{escape(release.production_company)}</div>
    <div class="badges">
      {audio_badges}
      <span class="badge">English: {escape(release.english_audio)}</span>
    </div>
    <div class="links">
      {src_control}
      {tmdb_link}
      {bluray_link}
    </div>
  </div>
</article>"""


def _render_disc_leads(policy: dict) -> str:
    """Only publish explicitly selected leads, outside the confirmed dataset."""
    rows = []
    for entry in sorted(
        policy["quarantined"].values(), key=lambda x: x["release"]["movie_title"]
    ):
        if "disc_lead" not in entry:
            continue
        disc = entry["disc_lead"]
        film = entry["release"]
        title = f"{film['movie_title']} ({film['release_date'][:4]})"
        if disc.get("cut"):
            title += f" · {disc['cut']}"
        pressing = f"{disc['country']} · {disc['label']}"
        edition = f"{pressing} · {disc['date']}"
        details = film.get("additional_characteristics", {})
        # A verified remux has no retail playlist or barcode of its own.
        if film["fel_evidence"]["evidence_type"] == "remux-bitstream":
            proof = details["remux_verification"]
            identifier = disc["catalog_number"]
            report_url = film["source_url"]
            report_label = "Full remux analysis"
            report = (
                f"{proof['fel_rpus']:,} of {proof['frames']:,} RPUs are Profile 7 FEL"
                f" · 1080p DV layer at {proof['el_kbps']:,} kbps"
            )
        else:
            identifier = f"EAN {disc['ean']}"
            report_url = disc["report_url"]
            report_label = "Reported playlist"
            report = (
                f"{disc['playlist']} · {disc['runtime']}"
                f" · 1080p DV layer at {disc['el_kbps']:,} kbps"
            )
        query = urlencode(
            {
                "title": f"UHD evidence for {title} · {disc['country']}",
                "body": f"""Possible pressing (unverified) — {edition}
Candidate {identifier} · {disc["url"]}
[{report_label}]({report_url}) · {report}

{disc["note"]}

### My retail UHD
- Country, label and barcode or catalog number:
- Cut, disc label and disc size:
- Main playlist and runtime:
- 2160p base layer and 1080p Dolby Vision layer bitrates:
- Audio tracks:
- Result (FEL, MEL, no DV or uncertain):

Please attach the full BDInfo text from the untouched main feature. Remove private paths and personal details. Please do not upload movie files.""",
            }
        )
        original = details.get("tmdb_original_title", "")
        search = escape(f"{title} {edition} {identifier} {original}".lower())
        rows.append(f"""<div class="disc-lead" data-search="{search}">
          <strong class="dv-chip dv-unknown">Unverified</strong>
          <h2>{escape(title)}</h2>
          <div>{escape(pressing)} · <time>{escape(disc["date"])}</time></div>
          <div><a href="{escape(disc["url"])}" rel="noreferrer">Blu-ray.com</a> · {escape(identifier)}</div>
          <div class="lead-report"><a href="{escape(report_url)}" rel="noreferrer">{report_label}</a><br>
            {escape(report)}</div>
          <p>{escape(disc["note"])}</p>
          <a class="submit-disc" href="https://github.com/Appz4Fun/fel-dolby-vision-movies/issues/new?{escape(query)}"
            aria-label="Submit evidence on GitHub for {escape(title)}" rel="noreferrer">Submit evidence on GitHub</a>
        </div>""")
    if not rows:
        return ""
    return f"""<details id="unverified">
        <summary>Unverified UHD discs (<span>{len(rows)}</span>) · Help verify a pressing</summary>
        <p>These leads are excluded from the confirmed FEL list. The reports may describe different discs.
        If you own one, share its barcode and full BDInfo from the original UHD in a GitHub issue.
        MEL and HDR10-only results help too.</p>
        <div class="disc-grid">{"".join(rows)}</div>
      </details>"""


def _render_html(cards: str, payload: str, total: int, retail: str) -> str:
    script_payload = payload.replace("<", "\\u003c")
    root = Path(__file__).resolve().parent
    records = (
        (root.parent / "data/disc_evidence.json").read_text().replace("<", "\\u003c")
    )
    leads = _render_disc_leads(
        json.loads((root.parent / "data/withheld.json").read_text(encoding="utf-8"))
    )
    signals = (root / "signals.js").read_text()
    return f"""<!doctype html>
<html lang="en" data-product="fel-dv">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>FEL Dolby Vision Movies</title>
  <link rel="icon" href="https://appz4fun.xbmc4lyfe.com/assets/glyphs/fel-dv.svg">
  <link rel="stylesheet" href="https://appz4fun.xbmc4lyfe.com/oxide/oxide.css">
  <style>{(root / "dashboard.css").read_text()}</style>
  <style>{(root / "av.css").read_text()}</style>
  <style>{(root / "retail.css").read_text()}</style>
</head>
<body>
  <header class="mast">
    <a class="brand" href="./"><img src="https://appz4fun.xbmc4lyfe.com/assets/glyphs/fel-dv.svg" width="34" height="34" alt="">
      <span>FEL<span> Catalog</span></span></a>
    <span class="product">Dolby Vision</span>
    <label class="search">
      <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg>
      <input id="filter" type="search" aria-label="Filter releases" placeholder="Search titles, barcodes, catalog numbers, studios…"><kbd>/</kbd>
    </label>
    <a class="source" href="https://github.com/Appz4Fun/fel-dolby-vision-movies">Source ↗</a>
    <button type="button" class="icon-button" id="theme" aria-label="Toggle color theme">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path class="moon" d="M21 13A9 9 0 1 1 11 3a8 8 0 0 0 10 10Z"/>
      <g class="sun"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/></g></svg>
    </button>
  </header>
  <div class="layout">
  <aside>
    <nav aria-label="Browse releases">
      <h2>Browse</h2>
      <button data-kind="all" aria-pressed="true">All releases <span>{total}</span></button>
      <button data-kind="movie" aria-pressed="false">Movies <span></span></button>
      <button data-kind="tv" aria-pressed="false">TV <span></span></button>
    </nav>
    <div class="filters">
      <label for="distributor">Disc distributor</label>
      <select id="distributor" aria-label="Disc distributor"><option value="">All distributors</option></select>
      <label class="only"><input type="checkbox" id="with-report"> With BDInfo</label>
    </div>
    <div class="resources">
      <h2>Resources</h2>
      <a href="./#cinema">Cinema and all views</a>
      <a href="https://www.reddit.com/r/CoreElecOS/comments/1j3lgw2/list_of_dolby_vision_p7fel_films/">CoreElec list ↗</a>
      <a href="releases.json" download>Download JSON ↓</a>
    </div>
  </aside>
  <main>
    <div class="catalog-tools">
    <div class="headline">
      <div><h1>Releases</h1>
      <div class="count" aria-live="polite">{total} confirmed Profile 7 FEL releases</div></div>
      <div class="catalog-actions">
      <button id="retail-open" aria-haspopup="dialog">
        <svg viewBox="0 0 20 16" aria-hidden="true"><path d="M1 1v14M4 1v11M6 1v11M10 1v14M13 1v11M14 1v11M17 1v11M19 1v14"/></svg>
        Retail index<span id="retail-count"></span>
      </button>
      <div class="views">
        <button id="view-list" class="active" aria-pressed="true"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 3h12M2 8h12M2 13h12"/></svg>List</button>
        <button id="view-cards" aria-pressed="false"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 2h4v4H2zM10 2h4v4h-4zM2 10h4v4H2zM10 10h4v4h-4z"/></svg>Cards</button>
      </div>
      </div>
    </div>
    <div class="guide"><div id="guide"></div>
      <details><summary>How to read the catalog</summary>
        <p>Studio identifies the film’s original distributor or the show’s network or platform.
        Parentheses flag alternate markets, later distribution or a studio-only credit.
        Disc distributor identifies the UHD label. Production company is the first listed film or TV credit.
        Release Date refers to the film or show. Blu-ray Date refers to the linked pressing.</p>
        <p>Select a source icon for evidence or BDInfo for the highlighted layer. Reddit identifies films, not specific editions.
        The Score column measures FEL corroboration. A listing scores 1–3, a qualifying report 4–5, a matching disc 6,
        a disc with Reddit 9 and an additional independent source 10.</p>
        <p>Film and series ratings come from <a href="https://www.omdbapi.com/">OMDb</a>
        (<a href="https://creativecommons.org/licenses/by-nc/4.0/">CC BY-NC 4.0</a>).
        A dash means unavailable. Set a minimum to require a rating. Movie lists include
        all confirmed movies with matching IDs, regardless of filters.</p>
      </details>
    </div>
    <div class="ratings-bar">
      <fieldset class="minimums">
        <legend>Minimum ratings</legend>
        <label>IMDb <input data-rating="imdb" type="number" min="0" max="10" step="0.1" placeholder="Any"> / 10</label>
        <label>Rotten Tomatoes <input data-rating="tomatoes" type="number" min="0" max="100" placeholder="Any"> %</label>
        <label>Metacritic <input data-rating="metacritic" type="number" min="0" max="100" placeholder="Any"> / 100</label>
        <button id="clear-ratings" type="button" disabled>Clear ratings</button>
      </fieldset>
      <details class="downloads">
        <summary>Movie lists</summary>
        <div>
          <a href="https://www.themoviedb.org/list/8744334-dolby-vision-profile-7-fel-blu-rays"
             rel="noreferrer">TMDB list ↗</a>
          <a href="letterboxd.csv" download>Letterboxd CSV ↓</a>
          <a href="imdb.txt" download>IMDb IDs ↓</a>
          <a href="tmdb.json" download>TMDB API JSON ↓</a>
        </div>
      </details>
    </div>
    {leads}
    </div>
    {(root / "retail.html").read_text()}
    <dialog id="report" aria-labelledby="report-title">
      <form method="dialog"><button>Close</button></form>
      <h2 id="report-title"></h2><a rel="noreferrer" target="_blank">BDInfo source</a><pre tabindex="0"></pre>
    </dialog>
    <div id="compact-sort">
      <label for="order">Sort by</label>
      <select id="order"></select>
      <button type="button" id="direction"></button>
    </div>
    <div id="empty" hidden>No confirmed releases match these filters.</div>
    <div id="list" tabindex="0" role="region" aria-label="Releases"></div>
    <section id="cards">{cards}</section>
  </main>
  </div>
  <script type="application/json" id="retail-data">{retail}</script>
  <script type="application/json" id="release-data">{script_payload}</script>
  <script>
    const data = JSON.parse(document.getElementById("release-data").textContent);
    const filter = document.getElementById("filter");
    const cardsView = document.getElementById("cards");
    const listView = document.getElementById("list");
    const btnCards = document.getElementById("view-cards");
    const btnList = document.getElementById("view-list");

    function escapeHtml(value) {{
      return String(value == null ? "" : value)
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#39;");
    }}
    function link(url, label) {{
      return url
        ? `<a href="${{escapeHtml(url)}}" rel="noreferrer">${{label}}</a>`
        : "";
    }}
    function evidenceUrls(row) {{
      const out = [];
      const seen = new Set();
      const extra = (row.additional_characteristics
        && row.additional_characteristics.source_urls) || [];
      for (const url of [row.source_url, ...(Array.isArray(extra) ? extra : [])]) {{
        const isUrl = typeof url === "string"
          && (url.startsWith("http://") || url.startsWith("https://"));
        if (isUrl && !seen.has(url)) {{
          seen.add(url);
          out.push(url);
        }}
      }}
      const record = records[row.media_type+'/'+row.tmdb_id];
      if (record?.reddit && !out.some(url => url.includes('/comments/1j3lgw2/'))) out.push(redditPost);
      return out;
    }}
    function sourceLabel(url) {{
      try {{
        const u = new URL(url);
        const host = u.hostname.replace(/^www\\./, "");
        const t = u.searchParams.get("t");
        const p = u.searchParams.get("p");
        const page = u.searchParams.get("page");
        if (host.indexOf("blu-ray.com") !== -1 && (t || p)) {{
          let label = "blu-ray.com forum";
          if (t) label += " · thread " + t;
          if (page) label += " · p." + page;
          if (p && !t) label += " · post " + p;
          return label;
        }}
        if (host.indexOf("reddit.com") !== -1) {{
          const parts = u.pathname.split("/").filter(Boolean);
          return "reddit · " + parts.slice(0, 2).join("/");
        }}
        if (host.indexOf("web.archive.org") !== -1) return "web.archive.org snapshot";
        if (host.indexOf("docs.google.com") !== -1) return "Google Sheet";
        const seg = u.pathname.split("/").filter(Boolean).pop();
        return seg ? host + " · " + decodeURIComponent(seg) : host;
      }} catch (error) {{
        return url;
      }}
    }}
    function renderEvidenceBox(row) {{
      const urls = evidenceUrls(row);
      const quote = row.fel_evidence && row.fel_evidence.quote;
      const check = row.additional_characteristics?.bitstream_verification;
      const verification = check && check.disc === row.bluray_url
        ? `<p><strong>Bitstream verification</strong> ${{escapeHtml(check.summary)}}</p>` : "";
      let body;
      if (urls.length) {{
        const items = urls.map((url, index) =>
          `<li class="evidence-item">` +
          `<span class="evidence-tag"` +
          `${{index === 0 ? "" : ' style="visibility:hidden"'}}>primary</span>` +
          `<a href="${{escapeHtml(url)}}" target="_blank" rel="noreferrer">` +
          `${{escapeHtml(sourceLabel(url))}}</a>` +
          `</li>`).join("");
        body = `<ul class="evidence-list">${{items}}</ul>`;
      }} else {{
        const raw = row.source_url;
        const provenance = (typeof raw === "string" && !raw.startsWith("http"))
          ? raw
          : ((row.source_label && row.source_label !== "Unknown")
            ? row.source_label : "a curated list");
        body = `<div class="evidence-note">Listed in ` +
          `<strong>${{escapeHtml(provenance)}}</strong> — ` +
          `no direct source link.</div>`;
      }}
      return `<div class="evidence-box">` + AV.detail(catalogAV(row)) +
        `<h3>Source evidence${{urls.length ? " (" + urls.length + ")" : ""}}</h3>` +
        (quote ? `<div class="evidence-quote">${{escapeHtml(quote)}}</div>` : "") +
        verification + body +
        `</div>`;
    }}
    const records = {records};
    {(root / "av.js").read_text()}
    const avExtras = [/*AV_EXTRAS*/];
    data.forEach((row, i) => Object.assign(row, avExtras[i]));
    const catalogAV = row => ({{...row, evidence: row.media_type === "movie" ? records["movie/"+row.tmdb_id] : null}});
    document.querySelector(".catalog-tools").insertAdjacentHTML("afterbegin", AV.legend);
    cardsView.querySelectorAll("[data-card]").forEach(card => {{
      const row = catalogAV(data[Number(card.dataset.idx)]);
      card.querySelector("h2").insertAdjacentHTML("afterend", AV.video(row));
      card.querySelectorAll(".badges .badge").forEach((el,i) => {{
        if (row.audio_formats?.[i]) el.innerHTML = AV.audio({{audio_formats:[row.audio_formats[i]]}});
      }});
    }});
    {signals}
    function posterThumb(row) {{
      if (!row.poster_path) {{
        return `<div class="poster-thumb-placeholder">${{escapeHtml(row.movie_title || "No poster")}}</div>`;
      }}
      const posterFile = String(row.poster_path).split(/[\\\\/]/).pop();
      return `<img class="poster-thumb" src="posters/${{escapeHtml(posterFile)}}"
        alt="${{escapeHtml(row.movie_title || "")}}" loading="lazy">`;
    }}
    function dateSort(value) {{
      return value && value !== "Unknown" ? value : "";
    }}
    const ratingFields = [
      ["IMDb", "imdb", "/10"], ["Rotten Tomatoes", "tomatoes", "%"], ["Metacritic", "metacritic", "/100"]
    ];
    function formatRating(row, key, unit) {{
      const value = row.ratings[key];
      if (value == null) return '<span class="absent" aria-label="Unavailable">—</span>';
      return (key === "imdb" ? value.toFixed(1) : value) + '<span class="unit">' + unit + '</span>';
    }}
    const columns = [
      ["Poster", r => posterThumb(r), "priority-1", r => r.movie_title || ""],
      ["Movie", r => escapeHtml(r.movie_title || "") + retail.button(r), "priority-1", r => r.movie_title || ""],
      ["Release Date", r => escapeHtml(r.release_date || ""), "priority-1", r => dateSort(r.release_date)],
      ["Blu-ray Date", r => escapeHtml(r.bluray_release_date || ""), "priority-2", r => dateSort(r.bluray_release_date)],
      ...ratingFields.map(([label, key, unit]) => [
        label, row => formatRating(row, key, unit), "rating " + key, row => row.ratings[key]
      ]),
      ["Studio", r => escapeHtml(r.film_studio || ""), "priority-4"],
      ["Disc distributor", r => escapeHtml(r.studio || ""), "priority-4"],
      ["Production company", r => escapeHtml(r.production_company || ""), "priority-4"],
      ["Video", r => AV.video(catalogAV(r)), "priority-1", r => AV.status(r)],
      ["Audio", r => AV.audio(r), "priority-1"],
      ["Language", r => escapeHtml((r.audio_languages || []).join(", ")), "priority-5"],
      ["HDR", r => escapeHtml((r.hdr_formats || []).join(", ")), "priority-4"],
      ["BR Link", r => link(r.bluray_url, "BR"), "priority-1"],
      ["Validity of sources", r => srcControl(r), "priority-1", r => signals(r).kinds.size],
      ["Score", r => scoreControl(r), "priority-1", r => String(signals(r).score).padStart(2,"0")],
      ["TMDB", r => link(r.release_url, "TMDB"), "priority-2"],
    ];
    let sortCol = 2;
    let sortAsc = false;
    let currentRows = [];

    {(root / "ratings.js").read_text()}
    {(root / "retail.js").read_text()}
    {(root / "retail_ui.js").read_text()}
    {(root / "catalog.js").read_text()}

    function updateSortControls() {{
      order.value = String(sortCol);
      direction.textContent = sortAsc ? "↑ Asc" : "↓ Desc";
      direction.setAttribute("aria-label", sortAsc ? "Sort descending" : "Sort ascending");
    }}
    function renderTable() {{
      updateSortControls();
      const rows = filteredRows().sort(compareRows);
      const head = "<tr>" + columns.map((column, i) =>
        `<th class="${{column[2]}}" data-col="${{i}}" aria-sort="${{i !== sortCol ? "none" :
          sortAsc ? "ascending" : "descending"}}"><button type="button">${{column[0]}}${{i === sortCol
          ? (sortAsc ? " ▲" : " ▼") : ""}}</button></th>`).join("") + "</tr>";
      currentRows = rows;
      const body = rows.map((row, index) => `<tr data-idx="${{index}}">` +
        columns.map(column => `<td class="${{column[2]}}">${{column[1](row)}}</td>`)
          .join("") +
        "</tr>").join("");
      listView.innerHTML = `<table><thead>${{head}}</thead><tbody>${{body}}</tbody></table>`;
      listView.querySelectorAll("th").forEach(th => th.addEventListener("click", () => {{
        const col = Number(th.dataset.col);
        if (col === sortCol) {{
          sortAsc = !sortAsc;
        }} else {{
          sortCol = col;
          sortAsc = !columns[col][2].startsWith("rating ");
        }}
        renderTable();
        listView.querySelector('th[data-col="' + col + '"] button').focus({{preventScroll:true}});
      }}));
      listView.querySelectorAll(".src-toggle[data-evidence]").forEach(button =>
        button.addEventListener("click", () => {{
          const tr = button.closest("tr");
          const next = tr.nextElementSibling;
          if (next && next.classList.contains("evidence-row")) {{
            next.remove();
            button.classList.remove("open");
            return;
          }}
          const row = currentRows[Number(tr.dataset.idx)];
          tr.insertAdjacentHTML("afterend",
            `<tr class="evidence-row"><td class="evidence-cell" ` +
            `colspan="${{columns.length}}">` + renderEvidenceBox(row) + `</td></tr>`);
          button.classList.add("open");
        }}));
    }}

    function applyFilters() {{
      const query = filter.value.trim().toLowerCase();
      retail.update(query);
      const leads = document.getElementById("unverified");
      if (leads) {{
        let count = 0;
        leads.querySelectorAll(".disc-lead").forEach(lead => {{
          lead.hidden = !lead.dataset.search.includes(query);
          if (!lead.hidden) count++;
        }});
        leads.querySelector("summary span").textContent = count;
        leads.hidden = count === 0 || kind === "tv" || Boolean(distributor.value) || withReport.checked || hasMinimum();
        leads.open = Boolean(query && count);
      }}
      document.querySelectorAll("[data-card]").forEach(card => {{
        card.hidden = !matches(data[Number(card.dataset.idx)]);
      }});
      updateCount();
      if (listView.style.display !== "none") {{
        renderTable();
      }}
    }}
    btnCards.addEventListener("click", () => {{
      compactSort.classList.add("for-cards");
      sortCards();
      cardsView.style.display = "grid";
      listView.style.display = "none";
      btnCards.classList.add("active");
      btnCards.setAttribute("aria-pressed","true");
      btnList.classList.remove("active");
      btnList.setAttribute("aria-pressed","false");
    }});
    btnList.addEventListener("click", () => {{
      compactSort.classList.remove("for-cards");
      cardsView.style.display = "none";
      listView.style.display = "block";
      btnList.classList.add("active");
      btnList.setAttribute("aria-pressed","true");
      btnCards.classList.remove("active");
      btnCards.setAttribute("aria-pressed","false");
      renderTable();
    }});
    cardsView.addEventListener("click", event => {{
      const button = event.target.closest(".src-toggle[data-evidence]");
      if (!button) return;
      const article = button.closest("[data-card]");
      const existing = article.querySelector(".evidence-box");
      if (existing) {{
        existing.remove();
        button.classList.remove("open");
        return;
      }}
      const row = data[Number(article.dataset.idx)];
      article.querySelector(".body")
        .insertAdjacentHTML("beforeend", renderEvidenceBox(row));
      button.classList.add("open");
    }});
    applyFilters();
  </script>
</body>
</html>
"""
