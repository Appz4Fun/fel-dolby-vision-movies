# FEL Dolby Vision Movies

<a href="https://fel-dolby-vision-movies.xbmc4lyfe.com/"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://appz4fun.xbmc4lyfe.com/assets/cards/fel-dv-dark.svg">
  <img src="https://appz4fun.xbmc4lyfe.com/assets/cards/fel-dv-light.svg" width="49%" alt="Open the project site">
</picture></a>

[Browse the full catalog](https://fel-dolby-vision-movies.xbmc4lyfe.com/)

A continuously updated catalog of 4K UHD Blu-ray releases that ship with a
Dolby Vision **Profile 7 FEL** (Full Enhancement Layer) video track. Two
entries are exceptions: *Interstellar* and *The Shawshank Redemption* are hybrid
remuxes of HDR10-only discs, with Dolby Vision added from a streaming grade.

A daily automated pipeline scrapes physical-media forums and curated lists,
verifies each release against Profile 7 FEL evidence, enriches it with TMDB
and blu-ray.com metadata, and opens a data-refresh pull request when new
releases are found. After that PR is manually merged, the Cloudflare workflow publishes the
dashboard linked above. The machine-readable data lives in
[`data/releases.json`](data/releases.json).

Select a barcode below a title in List or Cards view to inspect the package.
Use the [retail index](https://fel-dolby-vision-movies.xbmc4lyfe.com/#retail)
to search all editions by title, listing ID, GTIN, UPC, EAN, JAN or catalog
number. Select a box to browse its reviewed components, or a component to see
its boxes. Link directly to a listing with `#retail/` and its product ID.

For the underlying records, see the
[retail edition guide](docs/retail.md), [product index](data/retail/products.json)
and [box sets](data/retail/sets.json). These references include alternate
editions and unconfirmed listings. Use the catalog for FEL evidence.

The scraper uses 2,100 kbps as a screening threshold. A reviewed Profile 7 FEL disc sample can override that threshold only for its matching BDInfo table. The catalog stores the normalized report digest, sample evidence and retail edition. A different playlist, bitrate or disc label requires fresh verification. See the [bitstream notes](docs/bitstreams/).
The dashboard separates three credits. **Studio** (`film_studio`) identifies
the film's original distributor, or the original network or platform for TV.
Where domestic credits are unavailable, a documented release in another
market, a later distributor or an explicit studio credit may be used.
These exceptions are labeled in parentheses. The **disc distributor** (`studio` in the JSON) comes from the
linked Blu-ray.com edition. **Production company** (`production_company`)
identifies the first company credited for making the movie or show. A network, retailer or
film credit cannot fill a missing distributor. Two catalog entries use
separate distribution records where a Blu-ray.com label was unavailable,
[Citizen Vigilante](https://www.videobuster.de/shop/1812982/citizen-vigilante-steelbook-4k-uhd-blu-ray-neu)
and [Kingsglaive](https://books.rakuten.co.jp/rb/16959294/).

Before updating the refresh PR, the daily job checks all three credits
independently on new movies and TV seasons. It uses the IMDb ID or TMDB
movie ID to locate the film through Wikidata. Local CRW reads the
**Distributed by** credit from the linked English Wikipedia infobox.
TMDB supplies TV networks, production companies and posters. The job
keeps known credits and caches successful public lookups for seven days.

For the disc distributor, the job checks the linked Blu-ray.com edition.
If the link is missing, it searches across countries and retries the plain
title when needed. It requires one matching dated 2160p Dolby Vision
edition and checks the title, year, known date and country clues.
Metadata recovery uses no AI and cannot change FEL evidence.
If a credit is missing or ambiguous, the job lists the affected titles
and fields and stops before updating the PR. The next run retries them.
To test live lookups on the daily runner, dispatch the refresh workflow
on `main` with `verify_credits` enabled. It clears all three credits on a
temporary copy of *After Hours* and checks the recovered values without
running discovery, calling AI or proposing catalog changes.

The daily refresh reads the numbered list in the
[CoreElecOS master post](https://www.reddit.com/r/CoreElecOS/comments/1j3lgw2/list_of_dolby_vision_p7fel_films/).
This is the only Reddit source. The numbered post and loaded replies are
the first leads checked for missing films. Use `Title (YYYY), Title (YYYY)`
in a reply. Only the numbered post counts toward completeness. Collapsed
or unloaded comments may be absent. The daily job checks all unresolved films, replies first,
and searches alternate titles for HDEncode UHD reports. Reviewed film mappings
in `data/reddit_aliases.json` apply only while their TMDB identity is present
in the catalog or hold list. Cut discrepancies require manual review.
The reconciliation artifact includes search outcomes, individual playlist
checks and title-level decision codes from completed review stages. Reader
comments with separate playlists are flagged for inspection.

The refresh skips repeat disc searches for matching catalog identities,
titles and years with existing links and dates. It caches parsed disc
metadata and qualifying search results separately from the fresh Reddit
fetch. Local CRW blocks are never cached as misses. Three consecutive
blocked lookups pause uncached Blu-ray.com searches for that resolver.
Matching FEL reports go first through the normal extraction and review
pipeline. A Reddit mention alone never establishes a disc pressing. The refresh first requests a fresh JavaScript render
of the current post through the runner's fixed-post CRW socket
(`FEL_CRW_SOCKET`). If unavailable or incomplete, it checks old Reddit,
current Reddit and then JSON. The manual `verify_reddit` option tests
only the rendered post on the selected revision and skips the refresh.
The daily refresh stops before AI and publication unless every
list item parses and at least 1,220 distinct title and year pairs remain.
Numbered entries are discovery leads. The daily review artifact compares
them with the catalog before and after independent evidence checks. A
title and year alone cannot add a disc or lift a hold. After verifying a
larger complete list, raise the repository variable `FEL_REDDIT_MINIMUM`
to that count. Review upstream removals before adjusting it. The built-in
floor of 1,220 always applies.

## Browsing releases

[Cinema](https://fel-dolby-vision-movies.xbmc4lyfe.com/#cinema) opens the
catalog. Switch views to browse the same releases by poster, disc or retail
edition. Search by title, barcode or catalog number. Each view has a shareable
link. The [classic dashboard](https://fel-dolby-vision-movies.xbmc4lyfe.com/dashboard)
retains the table, filters and cards.

After checking release evidence, the daily refresh looks up each new disc's
exact Blu-ray.com listing and back covers. It caches results and proposes
retail data and cleaned artwork in the same refresh PR. Missing or conflicting
barcodes stay unresolved. Packaging alone cannot verify FEL. Merging rebuilds
both interfaces and publishes the new data and images to Cloudflare. Set
`FEL_CLOUDFLARE=1` for a deployment build to redirect unchanged archived
posters to their pinned copies. New and changed posters ship with the site.

On desktop, **List** keeps the table inside the window. Scroll within the table
to browse rows or reach more columns. With the table focused, use **Home** and
**End** to jump to the first and last rows. On phones and in **Cards** view,
scroll the page as usual.

## Ratings and movie lists

Choose **IMDb** (out of 10), **Rotten Tomatoes** (percent), or **Metacritic**
(out of 100) to sort by that rating. Enter one or more minimum ratings to
filter the list and cards together. A dash means no score is available.
Missing scores sort last in either direction and fail an active minimum,
including zero. **Score** still measures the evidence for the disc.

The dashboard joins [OMDb](https://www.omdbapi.com/) ratings by IMDb ID and
media type. TV seasons share a series rating. Scores are extracted and
normalized under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/).
The daily job checks new IDs first and refreshes entries at least 30 days
old when proposing catalog additions. It uses the Actions secret
`OMDB_API_KEY`. Neither the browser nor the deployment needs a key.

To refresh independently, dispatch **Scrape and Propose Data Refresh** with
only `ratings_only` selected. This skips scraping, AI, and publication.
Review the `fel-ratings` artifact and commit its `ratings.json` under
`data/` through a PR. If the quota runs out, resume from the saved snapshot
after reset. A missing movie or an unavailable rating can leave a title
without scores. Ratings never determine FEL eligibility.

Open **Movie lists** to browse the
[public TMDB snapshot](https://www.themoviedb.org/list/8744334-dolby-vision-profile-7-fel-blu-rays)
or download the full set of confirmed movies, newest first. The site
regenerates the files on every build. Each file includes one entry per
valid ID and excludes TV, regardless of the current filters.

The TMDB list is maintained manually. To check it after an import,
compare the movie IDs against `tmdb.json` and check for TV entries.
TMDB's importer can match an IMDb ID to a show even when a movie ID is
present. Correct mismatches from the linked movie pages before sharing.

| File | How to use it |
| --- | --- |
| [Letterboxd CSV](https://fel-dolby-vision-movies.xbmc4lyfe.com/letterboxd.csv) | [Import into a new or existing list](https://letterboxd.com/about/importing-data/) using exact TMDB IDs. Review matches before saving. |
| [IMDb IDs](https://fel-dolby-vision-movies.xbmc4lyfe.com/imdb.txt) | Copy individual IDs into the [IMDb list editor](https://help.imdb.com/article/imdb/track-movies-tv/lists-faq/GNQMN47VZSE7KW38). |
| [TMDB JSON](https://fel-dolby-vision-movies.xbmc4lyfe.com/tmdb.json) | Use as the [v4 Add Items](https://developer.themoviedb.org/v4/reference/list-add-items) request body for a [user-authorized list](https://developer.themoviedb.org/v4/reference/list-create). |

## Trakt lists

The scheduled sync also runs when the catalog or quarantine changes on main.
Part 1 keeps its existing movies. Only an explicit movie quarantine in
`data/withheld.json` authorizes removal from that grandfathered list.
New and restored movies go to Part 2. The sync stops before writing if Part 2
lacks space or a Part 1 extra has no matching quarantine.

The sync verifies additions before removals, then reads both lists again
even when nothing changed. Each catalog movie must appear exactly once
across the pair. TV entries are excluded. Use the GitHub Actions workflow
for live runs because it saves the rotated Trakt refresh token.

## Check releases in your own library

These tools look for FEL in releases that NZBDav exposes over WebDAV. They
need `just`, `uv`, `ffprobe`, `ffmpeg`, and `dovi_tool`. The `libudfread`
library is needed to read ISO files, and always for the `scan-hdencode2`
commands, except with `--discover-only`.

| Command | What it does |
| --- | --- |
| `just mass-scan-nzbdav` | Checks every completed movie. List them with `--enumerate movies.csv`, then scan them with `--input movies.csv --output mass_scan_results.csv`. |
| `just probe-bdmv-webdav FOLDER` | Checks one release, such as `/completed-symlinks/movies/NAME`. |
| `just scan-hdencode2-ffprobe` | For each title in a CSV file, sends a Blu-ray folder to NZBDav. Run it again to check what arrived. |
| `just scan-hdencode2-remux-ffprobe` | Does the same, waits for each release, and tries remuxes too. `--discover-only` searches without sending anything. |
| `just nzbhydra-search` | Searches NZBHydra2 for each title in a file (`--input`) and queues every 2160p remux or Blu-ray folder of it. `--dry-run` only searches. |

Add `--help` to a command to see its options. Set these variables in the
environment or in `.env`:

| Variable | Used for |
| --- | --- |
| `NZBDAV_URL`, `WEBDAV_API_KEY` | The NZBDav server and its API key |
| `WEBDAV_URL` | The WebDAV server for `mass-scan-nzbdav` and `probe-bdmv-webdav`, if it isn't `NZBDAV_URL` |
| `WEBDAV_USERNAME`, `WEBDAV_PASSWORD` | The WebDAV sign-in |
| `HYDRA_URL`, `HYDRA_API_KEY` | NZBHydra2, for the two `scan-hdencode2` commands |
| `NZBHYDRA_HOST`, `NZBHYDRA_PORT`, `NZBHYDRA_API_KEY` | NZBHydra2, for `nzbhydra-search` |
| `NZBDAV_LOCAL_COMPLETED_ROOTS` | Local folders with completed downloads, separated by `:` |

Notes:

- `--enumerate` lists the `movies` category. Pass `--root` for another folder.
- Title files are CSV files with a `title` column. `nzbhydra-search` also takes
  text files with a title on each line. Add the year to a title that several
  movies share, or it's skipped.
- `nzbhydra-search` works only if NZBHydra2 doesn't ask for a sign-in, because
  it uses the web interface's API to queue releases.
- The `scan-hdencode2` commands skip finished titles. To check one again,
  delete its row from the output file. For the remux command, also delete its
  rows from the `--candidate-output` file.
- If a release arrived but can't be read, these commands try it again on the
  next run and don't fetch another one.
- `nzbhydra-search` sends to the downloader that NZBHydra2 calls `nzbdav`. Use
  `--downloader` for another name.
- On a Blu-ray, the tools check the clips of the longest playlist, because the
  largest file can be a bonus feature. They read only the start of the video,
  so a result says nothing about later scenes.
- An interrupted `mass-scan-nzbdav` starts over.
