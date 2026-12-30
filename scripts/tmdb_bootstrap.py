"""Approve TMDB access locally and send only the owner's token to GitHub."""

from getpass import getpass, GetPassWarning
import os
import subprocess
import sys
from urllib.parse import urlencode
import warnings
import webbrowser

import httpx

from tmdb_sync import LIST_ID, LIST_NAME, OWNER

REPO = "Appz4Fun/DV-P7-FEL"
SECRET = "TMDB_USER_ACCESS_TOKEN"


def github(*args, token=None):
    return subprocess.run(
        ["gh", *args],
        env={**os.environ, "GH_REPO": REPO},
        input=token,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def check_login():
    if github("api", "user", "--jq", ".login") != "xbmc4lyfe":
        raise SystemExit("Expected GitHub login xbmc4lyfe. No secret was saved.")


def credential(value):
    if (
        not isinstance(value, str)
        or not value
        or not value.isascii()
        or not value.isprintable()
        or " " in value
    ):
        raise ValueError
    return value


def authorize(http):
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        app = credential(getpass("TMDB API Read Access Token (hidden): ").strip())
    http.headers["Authorization"] = f"Bearer {app}"
    request = http.post("/4/auth/request_token", json={}).raise_for_status().json()
    pending = credential(request["request_token"])
    url = "https://www.themoviedb.org/auth/access?" + urlencode(
        {"request_token": pending}
    )
    if not webbrowser.open(url):
        raise SystemExit("Could not open your browser. Retry on a desktop.")
    input("Approve access on TMDB as the FEL list owner, then press Enter here. ")
    user = (
        http.post("/4/auth/access_token", json={"request_token": pending})
        .raise_for_status()
        .json()
    )
    token = credential(user["access_token"])
    http.headers["Authorization"] = f"Bearer {token}"
    target = http.get(f"/4/list/{LIST_ID}").raise_for_status().json()
    if (
        target.get("id") != LIST_ID
        or target.get("public") is not True
        or target["name"] != LIST_NAME
        or target["created_by"]["username"] != OWNER
        or not user.get("account_id")
        or target["created_by"]["id"] != user["account_id"]
    ):
        raise SystemExit(
            "TMDB did not confirm ownership of the public FEL list. No secret was saved."
        )
    return token


def main():
    if not sys.stdin.isatty():
        raise SystemExit("Run setup in an interactive terminal.")
    try:
        check_login()
        with httpx.Client(
            base_url="https://api.themoviedb.org", trust_env=False, timeout=30
        ) as http:
            token = authorize(http)
        check_login()
        github("secret", "set", SECRET, token=token)
    except subprocess.CalledProcessError:
        raise SystemExit(
            "GitHub CLI failed. Check the login and repository permissions."
        ) from None
    except (
        GetPassWarning,
        httpx.HTTPError,
        OSError,
        EOFError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ):
        raise SystemExit(
            "Setup failed. Check the app token and TMDB approval, then retry."
        ) from None
    print(f"Set {SECRET} for {REPO}.")


if __name__ == "__main__":
    main()
