import importlib.util
import io
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest


spec = importlib.util.spec_from_file_location(
    "tmdb_bootstrap", Path("scripts/tmdb_bootstrap.py")
)
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


@pytest.fixture
def bootstrap(monkeypatch):
    state = SimpleNamespace(
        login="xbmc4lyfe",
        owner="owner",
        saved=[],
        approved=False,
        opened=False,
        fail=False,
    )

    def gh(cmd, **kwargs):
        assert kwargs["env"]["GH_REPO"] == "Appz4Fun/DV-P7-FEL"
        assert kwargs["capture_output"] and kwargs["check"]
        if cmd == ["gh", "api", "user", "--jq", ".login"]:
            return SimpleNamespace(stdout=state.login + "\n")
        assert cmd == ["gh", "secret", "set", "TMDB_USER_ACCESS_TOKEN"]
        if state.fail:
            raise subprocess.CalledProcessError(1, cmd, stderr="private-user-token")
        state.saved.append(kwargs["input"])
        return SimpleNamespace(stdout="")

    def open_browser(url):
        p = urlparse(url)
        assert (p.scheme, p.netloc, p.path) == (
            "https",
            "www.themoviedb.org",
            "/auth/access",
        )
        assert parse_qs(p.query) == {"request_token": ["temporary+token"]}
        state.opened = True
        return True

    def approve(prompt):
        assert state.opened
        state.approved = True
        if getattr(state, "switch", False):
            state.login = "other"

    def handle(request):
        assert request.url.host == "api.themoviedb.org"
        if request.url.path.startswith("/4/auth/"):
            assert request.headers["authorization"] == "Bearer private-app-token"
            assert request.method == "POST"
            if request.url.path.endswith("/request_token"):
                return httpx.Response(200, json={"request_token": "temporary+token"})
            assert request.url.path == "/4/auth/access_token"
            assert state.approved and json.loads(request.content) == {
                "request_token": "temporary+token"
            }
            return httpx.Response(
                200, json={"access_token": "private-user-token", "account_id": "owner"}
            )
        assert request.method == "GET" and request.url.path == "/4/list/8744334"
        assert request.headers["authorization"] == "Bearer private-user-token"
        return httpx.Response(
            200,
            json={
                "id": 8744334,
                "name": "Dolby Vision Profile 7 FEL Blu-rays",
                "public": True,
                "created_by": {"id": state.owner, "username": "RainBoots"},
            },
        )

    client = httpx.Client
    terminal = io.StringIO()
    monkeypatch.setattr(terminal, "isatty", lambda: True)
    monkeypatch.setattr(setup.sys, "stdin", terminal)
    monkeypatch.setattr(setup, "getpass", lambda prompt: "private-app-token")
    monkeypatch.setattr(setup.webbrowser, "open", open_browser)
    monkeypatch.setattr("builtins.input", approve)
    monkeypatch.setattr(setup.subprocess, "run", gh)
    monkeypatch.setattr(
        setup.httpx,
        "Client",
        lambda **kw: client(transport=httpx.MockTransport(handle), **kw),
    )
    return state


def test_setup(bootstrap, capsys):
    setup.main()
    assert bootstrap.saved == ["private-user-token"]
    out, err = capsys.readouterr()
    assert "Set TMDB_USER_ACCESS_TOKEN" in out
    assert "private-" not in out + err and "temporary+" not in out + err


@pytest.mark.parametrize(
    "failure", ["login", "switch", "owner", "fail", "empty", "browser", "terminal"]
)
def test_setup_stops(bootstrap, monkeypatch, failure):
    if failure == "empty":
        monkeypatch.setattr(setup, "getpass", lambda prompt: " ")
    elif failure == "browser":
        monkeypatch.setattr(setup.webbrowser, "open", lambda url: False)
    elif failure == "terminal":
        monkeypatch.setattr(setup.sys.stdin, "isatty", lambda: False)
    else:
        setattr(bootstrap, failure, True)
    with pytest.raises(SystemExit) as error:
        setup.main()
    assert not bootstrap.saved and "private-" not in str(error.value)


def test_no_visible_prompt_fallback(bootstrap, monkeypatch):
    def fallback(prompt):
        setup.warnings.warn("Cannot hide input", setup.GetPassWarning)
        pytest.fail("An echoed prompt must never be used")

    monkeypatch.setattr(setup, "getpass", fallback)
    with pytest.raises(SystemExit, match="Setup failed"):
        setup.main()
    assert not bootstrap.saved and not bootstrap.opened
