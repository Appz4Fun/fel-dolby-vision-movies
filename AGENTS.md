# FEL Dolby Vision Movies

This Python pipeline publishes a catalog of Dolby Vision Profile 7 Full
Enhancement Layer (FEL) Blu-rays. When evidence is ambiguous, leave the
release out.

## Working in this repository

- Check `git status --short --branch` before editing. Read the files relevant
  to the change. Treat ignored `CONTEXT.md` as historical background.
- Use Superpowers brainstorming before changing behavior or expanding scope.
  Keep Python modules flat under `src/` and standalone scripts in `scripts/`.
- Fetch the latest `main` before branching for a PR. Prefer a separate worktree
  if unrelated edits exist. Preserve those edits and stage only your changes.
- Keep `.env`, credentials, cookies and fetched HTML out of Git. Never expose
  secrets in logs or replies. Use `FORUM_COOKIE_HEADER` only for sources that
  require cookies. Brave discovery is optional via `BRAVE_SEARCH_API_KEY`.

## Local checks

Use Python 3.13, `uv` and `just`. Run `just --list` for recipes. They set
`PYTHONPATH=src`. To run a single test file, for example, use
`PYTHONPATH=src uv run --with-requirements requirements-dev.txt pytest tests/test_astra.py`.

- Run local checks, fix regressions from your change and rerun affected tests
  without asking. Mock external services, including AI. CI needs no secrets.
- Run `just ci` before finishing unless the user narrows validation. It runs
  Ruff lint and format checks, pytest with 100% coverage required, and the
  parser benchmark against `tests/fixtures/benchmark_cases.json`. Report the
  commands, results and any gaps.
- Use fixtures for validation. Live scrapes, AI calls and Trakt sync can
  change data or consume credentials. Run them only when the task calls for it.

## Source and evidence rules

- Discovery may append to `data/sources_needs_evidence.txt` (the default
  `--sources`). Test both accepted and rejected URLs before widening filters.
  The sibling `data/sources_always_fel.txt` trusts every listed title. Only
  add sources after human review. Never write discoveries there.
- For unvetted sources, tie explicit Profile 7 FEL evidence to the exact
  release. Generic Dolby Vision, REMUX and `dvhe.07` alone are insufficient.
  For BDInfo, quote the enhancement layer bitrate. Treat about 2.1 Mbps or
  less as MEL.
- Only the maintainer can authorize `evidence_type="maintainer-attestation"`.
  Quote what the source shows and what the maintainer personally verified.
- Keep hybrids out of the catalog. Both the exclusions and pending
  reviews in `data/withheld.json` apply to every refresh. Release a hold
  only after checking evidence for the specific physical edition.
- Pass the full BDInfo report to each reviewer. Require matching 2160p
  HDR10 and 1080p Dolby Vision streams on one playlist, with EL above
  2100 kbps. Preserve both rates and the playlist in the published quote.
- For parser changes, write mocked HTML tests first where practical. Include
  adjacent titles, false positives, malformed input, audio and output artifacts.

## Code Review Rules

- Flag releases that lack evidence for the exact title or treat MEL, generic
  DV or REMUX as proof of FEL. Flag any hybrid or reintroduced hold.
  Changes to `tests/fixtures/maintainer_attestations.json` need explicit
  maintainer approval. Check the quoted evidence against the source.
- Flag comparisons of bare TMDB IDs across movies and TV. Use nonempty
  `FelRelease.tmdb_identity` values so unrelated works cannot merge.
- Flag AI publication paths that skip evidence checks or required reviews,
  add candidates during review, or publish after a reviewer fails. Require
  mocked regression tests for changes to these paths.

## Catalog and publishing

- Preserve `FelRelease` enrichment in `src/models.py`, including IDs, media type,
  poster path, release and disc URLs, disc date, HDR formats and audio languages.
  Compare `FelRelease.tmdb_identity` across movies and TV because numeric IDs
  overlap. Legacy rows default to movies.
- Normalize free-text audio (e.g. `TrueHD Atmos`, `DD+ Atmos`, `TrueHD`,
  `DTS-HD MA`, `DD+`, `DTS:X`). Preserve richer Blu-ray.com labels such as
  `Dolby TrueHD/Atmos 7.1` unless explicitly approved and covered by tests.
- Publish newest releases first. Omit release groups unless explicitly requested.
  Track `data/releases.json` and `data/posters/`. Keep generated `dist/` ignored
  and maintain `README.md` by hand. `FEL.txt` and `raw_fel.txt` are migration
  inputs only.
- Under `.github/workflows/`, `pages.yml` tests, runs the deterministic scraper,
  then runs `ai-scrape`. Propose additions through the existing
  `daily-fel-refresh` PR. Never push refreshes directly to `main`.
  `deploy-pages.yml` publishes merged data without scraping or calling AI.

## AI extraction and review

- Follow `review_opus_releases` in `src/ai_scrape.py` and its contract tests in
  `tests/test_astra.py`. After `claude-opus-5-6` extraction, evidence checks and
  deduplication, review survivors in order with `gpt-6.3-astra` (high),
  `claude-fable-5-2` (xhigh), then `gpt-6.3-astra` (xhigh).
- CI sets `FEL_AI_PROVIDER=anthropic`. Opus and Fable use Anthropic Messages
  with `ANTHROPIC_API_KEY`. Astra uses OpenAI Responses with `OPENAI_API_KEY`.
- Send reviewers only title, year and evidence quote. Each pass may only
  remove candidates. Stop publication on review failure. Skip empty stages
  unless manual `verify_astra` requests the two unpublished FEL/MEL controls.
- Merge approved rows into `data/releases.json` with `evidence_type="ai-extracted"`
  and `source_label="codex-ai"`. Preserve deterministic results and keep
  `just compare-found` CSV and text reports useful for manual comparison.

## Trakt sync

- Let `.github/workflows/trakt-sync.yml` rotate `TRAKT_REFRESH_TOKEN`. While
  CI is healthy, avoid local `just trakt-sync` and even `just trakt-sync-dry`.
  Both consume the token without updating the CI secret. Run `just trakt-bootstrap`
  once for setup. Repeat only after confirming the token is broken. On a 429,
  wait the full `Retry-After` interval.
- In `src/trakt_sync.py`, stop before writing if either configured list is
  missing. Respect account limits, keep existing catalog movies in place and
  verify additions before removing stale or duplicate entries. Preserve the
  primary list's visibility and managed descriptions for numbered overflow lists.

<!-- oxide:start -->
## Design system (Oxide)

This project is part of [Appz4Fun](https://github.com/Appz4Fun) and follows its shared design system,
**[Oxide](https://appz4fun.github.io/design-system.html)**. Every docs site, README, web UI, picture and diagram here uses it.
This section is generated by `tools/agents_section.py` in
[Appz4Fun/appz4fun.github.io](https://github.com/Appz4Fun/appz4fun.github.io), so change it there, not here.

- **Identity:** product id `fel-dv`, metal **Patina**. The accent is `#1d6f60` in the light theme
  and `#6cc9b4` in the dark theme. Use it only for links, the primary action and this product's mark.
- **Base palette:** paper `#f7f4ef` / `#12100e`, surface `#ffffff` / `#1b1714`, ink `#1c1916` / `#f1eae2`,
  muted `#5c534b` / `#b3a79b`, lines `#e4dcd2` / `#352e28` (light / dark).
- **State colors mean the same in every product:** patina `#1d6f60` / `#6cc9b4` healthy or done, steel
  `#3d5a73` / `#9ab8d1` note or reference, amber `#8a5a00` / `#e3b45a` needs attention, ember `#b02a1f` /
  `#f2867a` failure or danger. Don't use the product accent for state, and don't add other accent colors.
- **Contrast:** every text color must pass WCAG AA (4.5:1) on its background in both light and dark themes.
- **Web pages and docs sites:** link `https://appz4fun.github.io/oxide/oxide.css` and set `data-product="fel-dv"` on `<html>`.
  Use `var(--accent)`, `var(--accent-soft)` and the semantic tokens instead of hard-coded hex values. On MkDocs
  Material or VitePress, set the theme's primary/brand color to the accent pair above instead of a stock palette.
- **Type and shape:** the system font stack for text and `ui-monospace` for labels, eyebrows, tags and code.
  Radius 10 px for panels and 6 px for controls, 1 px borders, and shadows only on hover or floating panels.
- **Mark:** the hexagon glyph at `https://appz4fun.github.io/assets/glyphs/fel-dv.svg` (`fel-dv-dark.svg` on dark backgrounds).
  Use it as the favicon and masthead logo. Don't redraw it or invent a new logo.
- **README:** the product card is `https://appz4fun.github.io/assets/cards/fel-dv-light.svg` and `-dark.svg` (small). Embed it with
  `<picture>` and `width="49%"` as shown in the design-system docs. Color shields with the light accent,
  for example `https://img.shields.io/badge/docs-site-1d6f60`.
- **Diagrams:** Mermaid `classDef`s and charts use the accent for the main path, the state colors for outcomes
  and muted ink for everything else.
- **Writing:** plain and functional, using GitHub alert syntax (`> [!NOTE]`, `> [!WARNING]`) for callouts.
- **Changing the name, tagline, metal or card:** edit `oxide/products.json` in Appz4Fun/appz4fun.github.io and
  run `python3 tools/build.py`. It regenerates the cards, CSS and org READMEs, and fails on AA contrast.
<!-- oxide:end -->
