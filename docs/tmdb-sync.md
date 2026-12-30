# Keep the TMDB list up to date

The [public FEL list](https://www.themoviedb.org/list/8744334-dolby-vision-profile-7-fel-blu-rays)
follows the latest merged catalog. The workflow runs when `data/releases.json`
or `data/withheld.json` changes on main and daily at 10:43 and 22:43 UTC.
Runs are serialized. TMDB keeps its existing list URL, visibility, and sort setting.

## Authorize once

TMDB requires [user approval](https://developer.themoviedb.org/v4/docs/authentication-user)
to edit lists. Leave the existing `TMDB_API_KEY` in place for metadata lookups.

1. Open [TMDB API settings](https://www.themoviedb.org/settings/api) and copy the **API Read Access Token**.
2. From a trusted checkout of main, run `just tmdb-bootstrap` in an interactive terminal.
3. Paste the token at the hidden prompt. Approve the request in the browser as the list owner, then press Enter in the terminal.

The helper checks the GitHub login and compares the authorized TMDB account ID
with the list creator. It saves only the resulting user token in the repository
Actions secret `TMDB_USER_ACCESS_TOKEN`. Run the same command to replace it if
access is revoked. Keep tokens out of command arguments and logs.

If you already have the list owner's **v4 user access token**, you can set it directly.

```bash
GH_REPO=Appz4Fun/DV-P7-FEL sh -c '[ "$(gh api user --jq .login)" = xbmc4lyfe ] && gh secret set TMDB_USER_ACCESS_TOKEN'
```

## Preview or run a sync

Open [Sync TMDB FEL List](https://github.com/Appz4Fun/DV-P7-FEL/actions/workflows/tmdb-sync.yml)
and select **Run workflow** on **main**. The default preview reports membership
counts without changing the list. Clear the preview checkbox to apply changes.
For local use, `just tmdb-sync-dry` and `just tmdb-sync` read
`TMDB_USER_ACCESS_TOKEN` from the environment.

Only confirmed movies qualify. The sync applies release holds, combines duplicate
discs, and excludes TV. It checks the public list ID, title, and creator on every
page. It stops on incomplete reads, duplicate IDs, or unexpected media types.
It also stops before writing if more than 10 movies or more than 5% of the
current list would be removed.

The sync checks each item response and reads back all additions before removing
stale movies. It verifies final membership and retries delayed reads without
repeating writes. If verification fails, run a fresh preview and investigate
the discrepancy before applying any further changes.
