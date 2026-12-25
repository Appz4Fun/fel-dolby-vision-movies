# FEL Dolby Vision Movies

### 👉 [Browse the full catalog on GitHub Pages](https://appz4fun.github.io/fel-dolby-vision-movies/)

A continuously updated catalog of 4K UHD Blu-ray releases that ship with a
Dolby Vision **Profile 7 FEL** (Full Enhancement Layer) video track.

A daily automated pipeline scrapes physical-media forums and curated lists,
verifies each release against Profile 7 FEL evidence, enriches it with TMDB
and blu-ray.com metadata, and opens a data-refresh pull request when new
releases are found. After that PR is manually merged, GitHub Pages renders the
dashboard linked above. The machine-readable data lives in
[`data/releases.json`](data/releases.json).

For manual entry submit your FEL releases to this reddit thread which will be
picked up the next day when this scraper runs
[Master DVP7 FEL - Reddit Thread](https://www.reddit.com/r/CoreElecOS/comments/1j3lgw2/list_of_dolby_vision_p7fel_films/)

## Check releases in your own library

These tools look for FEL in releases that NZBDav exposes over WebDAV. They
need `just`, `uv` and `ffprobe`, plus `dovi_tool` and `ffmpeg` to tell FEL from
MEL.

| Command | What it does |
| --- | --- |
| `just mass-scan-nzbdav` | Checks every completed movie. List them with `--enumerate movies.csv`, then scan them with `--input movies.csv --output mass_scan_results.csv`. |
| `just probe-bdmv-webdav` | Checks one Blu-ray folder. |
| `just scan-hdencode2-ffprobe` | For each title in a CSV file, downloads a Blu-ray folder and checks it. |
| `just scan-hdencode2-remux-ffprobe` | Does the same, and tries remuxes too. `--discover-only` searches without downloading. |
| `just nzbhydra-search` | Searches NZBHydra2 for 2160p movies and queues them. `--dry-run` only searches. |

Add `--help` to a command to see its options. Set these variables in the
environment or in `.env`:

| Variable | Used for |
| --- | --- |
| `WEBDAV_URL` | The WebDAV server for `mass-scan-nzbdav`, if it isn't `NZBDAV_URL` |
| `NZBDAV_URL`, `WEBDAV_API_KEY` | The NZBDav server and its API key |
| `WEBDAV_USERNAME`, `WEBDAV_PASSWORD` | The WebDAV sign-in |
| `HYDRA_URL`, `HYDRA_API_KEY` | NZBHydra2, for the two `scan-hdencode2` commands |
| `NZBHYDRA_HOST`, `NZBHYDRA_PORT`, `NZBHYDRA_API_KEY` | NZBHydra2, for `nzbhydra-search` |
| `NZBDAV_LOCAL_COMPLETED_ROOTS` | Local folders with completed downloads, separated by `:` |

On a Blu-ray, the tools check the clips of the longest playlist, because the
largest file can be a bonus feature. They read only the start of the video, so
a result says nothing about later scenes. An interrupted `mass-scan-nzbdav`
starts over.
