# FEL Dolby Vision Movies

Publish a newest-first catalog of Dolby Vision Profile 7 Full Enhancement Layer
(FEL) Blu-rays. **Omit ambiguous releases.** A wrong match can propagate from
one source into the site and multiple public lists.

Keep durable guidance here. `CLAUDE.md` imports this file. Apply more specific
instructions in the relevant subdirectory. Keep task history in issues and
PRs, and treat ignored `CONTEXT.md` as historical background.

## Start here

- Read the issue, inspect `git status --short --branch` and follow the delivery
  workflow below before editing. Use Superpowers brainstorming before changing
  behavior or expanding scope.
- Use Python 3.13 as in CI, Bash, `uv` and `just`. Run `just --list` from the root.
  Recipes set `PYTHONPATH=src` and load a local `.env` if present. Let
  `uv run --with-requirements` provision dependencies on demand. Follow
  `requirements.txt` for runtime and `requirements-dev.txt` for checks.
  Reconcile changes with `pyproject.toml`.
- Keep flat modules in `src/` and standalone tools in `scripts/`. Start at
  `src/main.py` for CLI routing. Discovery and fetching feed parsers, then
  enrichment and reconciliation feed catalog artifacts. Inspect
  `src/models.py`, `src/reconcile.py` and `src/artifacts.py` together for
  identity or output changes. See `README.md` for optional library probes.
- Never publish credentials, authenticated URLs, cookies, fetched HTML,
  private infrastructure, internal hostnames or machine configuration in Git,
  logs, replies, issues or PRs. Keep `.env` ignored. Use environment variables
  or Actions secrets. Report failures with sanitized diagnostics and a failing exit status.

## Local validation

| Purpose | Command |
| --- | --- |
| Fast Ruff lint and format check | `just lint` |
| Format Python after edits | `uv run --with-requirements requirements-dev.txt ruff format src tests` (limit paths to your changes) |
| Targeted regression example | `PYTHONPATH=src uv run --with-requirements requirements-dev.txt pytest tests/test_astra.py` |
| Unit, integration and end-to-end fixtures with 100% coverage required | `just test` |
| Parser benchmark alone | `PYTHONPATH=src uv run --with-requirements requirements-dev.txt python -m benchmark tests/fixtures/benchmark_cases.json` |
| Render committed data into ignored `dist/` without scraping | `PYTHONPATH=src uv run --python 3.13 python -m build_pages` |

Run **`just ci`** before finishing unless the user narrows validation. It runs
lint, format checks, the full test suite and benchmark. PR CI checks Ruff
lint, coverage and the benchmark. Also check formatting locally. Use fixtures
and mock external services including AI. Tests need no secrets. Report
skips and validation gaps. FIFO tests need `os.mkfifo`. The UDF image test
needs macOS `hdiutil` and `libudfread`. Check site changes with the render above
and the PR upload dry run (Node 24 in `deploy-pages.yml`).

Only run live scrapes, AI calls, credential checks, syncs or library scans
when the task calls for them. They can consume quota, rotate credentials,
change tracked data or queue downloads. Read the recipe and its flags first.

## Catalog and publication safeguards

### Evidence and identity

- Discovery may append to the default `--sources` file,
  `data/sources_needs_evidence.txt`. Test accepted and rejected URLs before
  widening filters. Never send discoveries to `data/sources_always_fel.txt`.
  Every title there is trusted, so additions need human review.
- Require explicit Profile 7 FEL evidence for the exact release on unvetted
  sources. Generic Dolby Vision, REMUX or `dvhe.07` alone is insufficient.
  For BDInfo quote the enhancement-layer bitrate. Treat about 2.1 Mbps
  or less as MEL unless verified by the disc bitstream as described below.
  Match the disc table, title and year. Hold conflicts for
  review. Keep the evidence URL consistent with the row's source URL.
- Require explicit maintainer approval for `evidence_type="maintainer-attestation"`
  or edits to `tests/fixtures/maintainer_attestations.json`. Quote what the
  source shows and what the maintainer verified personally. Never generate
  exceptions from the scraper.
- Exclude hybrids. Enforce exclusions and quarantine in `data/withheld.json`
  on every refresh. Release a hold only after checking the physical edition.
- Give every reviewer the complete BDInfo report. Require 2160p HDR10 and
  1080p Dolby Vision streams on one playlist with matching frame rates and
  an enhancement layer above 2100 kbps by default. Publish both rates
  and playlist.
- Direct verification of Profile 7 FEL on the exact retail disc overrides
  only the bitrate threshold. Require a reviewed disc stream sample with
  RPUs classified as FEL and residuals enabled. Record the stream, sample
  hashes and counts in docs/bitstreams, and bind the complete BDInfo table
  digest and source URL to that edition in data/disc_evidence.json.
  A remux alone, a title match or a claim in scraped text cannot override
  the threshold. Keep other pressings and changed reports subject to the
  default threshold until independently verified.
- Compare **nonempty `FelRelease.tmdb_identity`** values. Movie and TV IDs
  overlap. Legacy rows without a media type default to movies. Preserve IDs,
  media type, poster path, release and disc URLs, disc date, HDR formats and
  audio languages through enrichment and merging. Normalize free text such
  as `TrueHD Atmos`, `DD+ Atmos`, `TrueHD`, `DTS-HD MA`, `DD+` and `DTS:X`.
  Preserve richer Blu-ray.com labels such as `Dolby TrueHD/Atmos 7.1` unless
  explicitly approved and tested.
- Start parser changes with mocked HTML tests where practical. Exercise
  adjacent titles, false positives, malformed input, audio and output
  artifacts. Use `tests/test_data_integrity.py` for committed catalog checks.

### Dolby Vision Profile 7 classifications

Classify the scanned stream separately from the retail package. Use complete
scans with one Profile 7 RPU per base frame. For FEL activity, decode the
entire enhancement layer and count frames with any sample other than the
10-bit neutral value of 512. The 1% boundary is a project convention.

- **FEL – Active** adds a picture correction on at least 1% of frames.
- **FEL – Sparse** adds a correction on some frames, fewer than 1%.
- **FEL – Flat** signals FEL throughout but adds no picture correction.
- **MEL** signals a minimal layer throughout. Dolby Vision metadata still applies.
- **Mixed** contains both FEL and MEL frames in the same verified stream.
- **Unverified** means the scan is incomplete, inconsistent or lacks the
  evidence needed to choose a class. Never infer activity from bitrate.

For [Westworld Season 1](docs/bitstreams/westworld-s1.md) only, the maintainer
approved season-level FEL – Flat confirmation for the ten documented streams
despite the low bitrate and unknown packaging. Keep retail fields empty.
This exception covers only those scans. Apply the usual edition rules to
other discs and never transfer the result to a retail listing.

### Fetch, review and publish

- Preserve public URL validation, address pinning, redirect checks, response
  limits and per-domain throttling. Restrict `FORUM_COOKIE_HEADER` to trusted
  sources requiring cookies. Brave discovery via `BRAVE_SEARCH_API_KEY` is
  optional. Enrichment can use `TMDB_API_KEY`.
- Under `.github/workflows/`, `pages.yml` tests, runs the deterministic
  scraper, then runs `ai-scrape`. Preserve deterministic results. Route
  refresh additions through the existing `daily-fel-refresh` PR. Keep
  reconciliation reports separate from the catalog and preserve useful
  `just compare-found` CSV and text reports for manual comparison.
- In that workflow `FEL_AI_PROVIDER=anthropic` selects `claude-opus-5-6`
  with `ANTHROPIC_API_KEY`. After evidence checks and deduplication,
  `review_opus_releases` sends only title, year and evidence to
  `gpt-6.3-astra` (high), `claude-fable-5-2` (xhigh), then
  `gpt-6.3-astra` (xhigh). Each pass may only remove candidates.
  Opus and Fable use Anthropic Messages. Use `OPENAI_API_KEY` only at
  `https://api.openai.com/v1/responses` for Astra.
  Stop publication on failed validation. Skip an empty shortlist unless
  manual `verify_astra` requests the two unpublished FEL/MEL controls.
  Keep `src/ai_scrape.py` and `tests/test_astra.py` aligned.
- Merge approved AI rows with `evidence_type="ai-extracted"` and
  `source_label="codex-ai"`. Track `data/releases.json` and `data/posters/`.
  Omit release groups unless explicitly requested. Keep `dist/` ignored.
  Maintain `README.md` by hand. `FEL.txt` and `raw_fel.txt` are migration inputs only.
- `deploy-pages.yml` renders committed data without scraping or AI. PRs
  check the upload. Main publishes to Cloudflare and compares live HTTPS
  HTML with the build. Preserve deployment behavior and GitHub Pages
  settings. Leave the centrally managed Oxide block below intact.

### List sync

- Let `trakt-sync.yml` rotate `TRAKT_REFRESH_TOKEN`. While CI is healthy,
  avoid both `just trakt-sync` and `just trakt-sync-dry`. Both consume the
  token without updating the CI secret. Use `just trakt-bootstrap` once for
  setup and repeat only after confirming token failure. Wait the full
  `Retry-After` on HTTP 429.
- In `src/trakt_sync.py` stop before writing if either configured list is
  missing. Respect account limits, existing movie placements, primary list
  visibility and managed descriptions for numbered overflow lists. Verify
  additions before removing stale or duplicate entries. Recheck delayed
  writes before considering another mutation.
- `mdblist-sync.yml` syncs movies from the latest main on catalog
  pushes, on a schedule and on manual dispatch from main.
  `just mdblist-sync-dry` reads the live list with `MDBLIST_API_KEY`.
  Preserve the owned static list, unique movie IDs, removal limits and
  newest-first readback in `src/mdblist_sync.py`.

## Code Review Rules

Prioritize concrete regressions. Identify the failing input or path, impact
and missing regression test. Flag these risks in particular.

- A parser borrows FEL evidence from an adjacent title or another disc,
  accepts MEL or generic DV, or promotes an unreviewed source. Compare the
  quote to the source. Flag unapproved attestations or fixture changes,
  hybrids and any reintroduced hold.
- Reconciliation matches bare TMDB IDs across media types or treats two
  missing identities as equal. Check for lost enrichment and legacy movies.
- AI output skips evidence checks or required review, grows during review
  or publishes after reviewer failure. Require mocked tests for these paths.
- Redirects bypass address checks, cookies reach an unrelated host, or
  errors expose secrets. Watch for unbounded requests and downloads.
- List sync writes to the wrong list, deletes on partial reads or unverified
  additions, races token rotation or trusts a successful POST without
  checking resulting state. Test failures and delayed visibility.
- Refreshes bypass PR review, deployment scrapes or runs AI, or the site
  renders unescaped source text, loses poster links or breaks Oxide contrast.

## Development Workflow and Definition of Done

Apply this Appz4Fun lifecycle to every change, including features, fixes,
refactors, performance, dependencies and docs, unless the user explicitly
narrows scope. Respect local-only, review-only, no-merge and no-deploy limits.
Within authorization, own delivery through verification, closure and reporting.

### 1–3. Claim, synchronize and plan

1. **Claim before implementation.** Search GitHub issues, branches, PRs and
   work in progress to avoid duplication. Reuse a matching issue or create
   one. Give it a meaningful title, problem description, expected behavior,
   acceptance criteria and applicable bug reproduction steps. Comment that
   you are starting. Claim only the current issue in a queue. Reference it
   throughout delivery.
2. **Sync.** Inspect status, preserve all unrelated and uncommitted work,
   fetch `origin/main` and start a dedicated branch from its current tip.
   Follow branch naming conventions and use an isolated worktree for concurrent
   or unrelated work. Never overwrite another contributor's work or push
   directly to main.
3. **Plan.** Review acceptance criteria, implementation, tests, downstream
   dependencies and compatibility risks. Find the root cause of bugs. Choose
   a focused approach consistent with existing architecture. Plan complex
   implementation and validation before editing.

### 4–6. Implement, test and self-review

4. **Implement.** Fix causes with straightforward, maintainable changes.
   Follow project conventions. Avoid unrelated refactors and unnecessary
   dependencies. Preserve compatibility unless breaking changes are explicitly
   authorized. Protect security, privacy and integrity. Handle edge cases
   and failures with useful diagnostics. Update docs and examples. Remove
   temporary debugging code.
5. **Validate locally.** Use the local validation section. Run all applicable
   formatting, lint, static and type checks, builds, unit, integration, regression,
   end-to-end, coverage, benchmark and platform tests.
   - For bugs, reproduce and show a failing regression test when practical.
     Add regression coverage and confirm it passes after the fix.
   - Test features for expected behavior, invalid input, boundaries,
     failure paths and integration with existing functionality.
   - For performance work measure before and after with comparable inputs
     and equivalent hardware. Check correctness and resource consumption.
   - Investigate unexpected failures, distinguish pre-existing problems,
     fix regressions and rerun affected checks. Report failures, unavailable
     checks and skips accurately.
6. **Self-review before committing.** Read the entire diff against acceptance
   criteria. Check unintended behavior, unrelated files, sensitive content,
   tests, docs and generated artifacts. Run `git diff --check`. Fix issues.

### 7–11. Publish and obtain independent review

7. **Commit and push.** Stage only task changes. Follow repository commit
   conventions with meaningful messages. Sign when required or configured.
   Push the feature branch to GitHub and verify the expected commits there.
8. **Open a PR to main.** Use a descriptive title. Link the issue and explain
   the problem, implementation, design choices, validation, compatibility,
   limitations and risks. Include relevant measurements and visual demos
   or screenshots for UI changes.
9. **Request Codex review alongside CI.** Verify the published head.
   Unless automatic review or an existing request covers that commit,
   comment `@codex review` on the PR. Wait for an explicit clean result
   on this revision. If Codex acknowledges the request, allow it to finish.
   Silence, self-review and timeouts never count as approval.
   - If Codex reports exhausted quota, is unavailable or gives no response
     for about a minute, start a fresh clean-room reviewer subagent in the
     current harness. Use a new reviewer for each fallback pass.
   - Give the reviewer the original requirements, base and head commits
     without the author's conclusions. Require independent inspection of
     repository instructions, the full diff, surrounding code and tests.
     Record the fallback reason, reviewed SHA and findings or explicit
     clean result on the PR. Address late Codex feedback too.
10. **Answer every human and automated comment individually.** Investigate
    each finding. For valid issues fix, add applicable regression coverage,
    rerun affected checks, commit and push, then reply directly explaining
    the resolution. For false positives verify behavior and reply with
    evidence. Resolve each resolvable thread only after addressing it.
    Acknowledge general comments, including those without a resolve button.
11. **Repeat after every push.** Summarize fixes and validation on the PR.
    Request `@codex review` again for the new head under step 9. While
    quota is exhausted, go directly to a fresh clean-room reviewer.
    Repeat until the latest head has a clean independent review and no
    outstanding findings. Required GitHub approvals still apply.

### 12–16. Integrate, verify and close

12. **Monitor CI/CD** until every applicable check succeeds. Inspect actual
    logs, diagnose flakes before retrying, fix failures, revalidate and
    push corrections through review. Continue after polling timeouts. Never
    weaken tests, skip required gates or bypass branch protections.
13. **Immediately before merge** fetch remote main. Verify it is an ancestor
    of the PR head and check for conflicts. If behind, integrate the latest
    main, resolve conflicts carefully, retest, push and repeat review and CI.
    Recheck synchronization if another PR lands first. Confirm the head is
    exactly the reviewed and validated commit, all feedback addressed and
    answered, applicable threads resolved, CI/CD green, protections met and
    required approvals present.
14. **Squash and merge** into main on GitHub using `gh` with a
    meaningful title and description. Pin the reviewed SHA with
    `--match-head-commit`. Never squash locally, push a local
    merge to main or use administrative overrides. Verify GitHub reports
    the PR merged.
15. **Verify delivery.** Record the squash SHA, fetch remote main and verify
    both commit inclusion and expected changes. Monitor applicable post-merge
    CI/CD to success. Investigate and fix failures through this workflow.
    Verify actual deployment before claiming it. Never trigger additional
    deployments outside scope.
16. **Comment on each linked issue** after verification. Post what changed, root cause
    if applicable, how it works, test results, behavior or performance
    improvements, merged PR link, squash SHA and follow-ups. Close each
    completed issue and verify closed status. Keep partially addressed
    issues open and list remaining acceptance criteria. Always comment and verify even after auto-close.

### 17. Definition of Done

Check every applicable gate before declaring completion.

- [ ] Issue identified and claimed by comment. Dedicated branch based on current main.
- [ ] Implementation meets acceptance criteria. Tests and docs updated, local checks passed and full diff self-reviewed.
- [ ] Changes committed, pushed and linked to the issue in a PR.
- [ ] Latest head independently reviewed, findings addressed, comments answered and threads resolved.
- [ ] Synchronized with latest main, CI/CD green and approvals satisfied.
- [ ] GitHub squash merge verified on remote main and post-merge checks passed.
- [ ] Issue updated and closed. Final report delivered.

### 18–19. Ownership and reporting

18. **Continue autonomously.** Make routine decisions and complete all
    authorized steps without handing them back. Implementation, passing
    tests, commits, pushes, open PRs, pending reviews, change requests,
    running CI, timeouts and merge readiness are intermediate states.
    If genuinely blocked, report progress, blocker, attempts, remaining
    work and required intervention. Never claim incomplete work is done.
19. **Report concisely.** Link issue and PR. Summarize changes, commands and results,
    independent review, findings and resolutions, CI/CD, squash SHA, merge
    verification, issue closure and remaining limitations or follow-ups.

<!-- oxide:start -->
## Design system (Oxide)

This project is part of [Appz4Fun](https://github.com/Appz4Fun) and follows its shared design system,
**[Oxide](https://appz4fun.xbmc4lyfe.com/design-system.html)**. Every docs site, README, web UI, picture and diagram here uses it.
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
- **Web pages and docs sites:** link `https://appz4fun.xbmc4lyfe.com/oxide/oxide.css` and set `data-product="fel-dv"` on `<html>`.
  Use `var(--accent)`, `var(--accent-soft)` and the semantic tokens instead of hard-coded hex values. On MkDocs
  Material or VitePress, set the theme's primary/brand color to the accent pair above instead of a stock palette.
- **Type and shape:** the system font stack for text and `ui-monospace` for labels, eyebrows, tags and code.
  Radius 10 px for panels and 6 px for controls, 1 px borders, and shadows only on hover or floating panels.
- **Mark:** the hexagon glyph at `https://appz4fun.xbmc4lyfe.com/assets/glyphs/fel-dv.svg` (`fel-dv-dark.svg` on dark backgrounds).
  Use it as the favicon and masthead logo. Don't redraw it or invent a new logo.
- **README:** the product card is `https://appz4fun.xbmc4lyfe.com/assets/cards/fel-dv-light.svg` and `-dark.svg` (small). Embed it with
  `<picture>` and `width="49%"` as shown in the design-system docs. Color shields with the light accent,
  for example `https://img.shields.io/badge/docs-site-1d6f60`.
- **Diagrams:** Mermaid `classDef`s and charts use the accent for the main path, the state colors for outcomes
  and muted ink for everything else.
- **Writing:** plain and functional, using GitHub alert syntax (`> [!NOTE]`, `> [!WARNING]`) for callouts.
- **Changing the name, tagline, metal or card:** edit `oxide/products.json` in Appz4Fun/appz4fun.github.io and
  run `python3 tools/build.py`. It regenerates the cards, CSS and org READMEs, and fails on AA contrast.
<!-- oxide:end -->
