import json
from pathlib import Path

import httpx
import pytest

import tmdb_sync as sync


class ListAPI:
    def __init__(self):
        self.movies = set(range(1, 21))
        self.writes = []
        self.pages = []
        self.corrupt = lambda data: None
        self.ack = lambda response: None
        self.ignore = None
        self.errors = []
        self.delayed = None

    def __call__(self, request):
        assert request.url.host == "api.themoviedb.org"
        assert request.headers["Authorization"] == "Bearer private-token"
        assert "private-token" not in str(request.url)
        if self.errors:
            return self.errors.pop(0)
        if request.method == "GET":
            assert request.url.path == "/4/list/8744334"
            page = int(request.url.params["page"])
            self.pages.append(page)
            start = (page - 1) * 10
            movies = sorted(self.movies)
            data = dict(
                id=8744334,
                name="Dolby Vision Profile 7 FEL Blu-rays",
                public=True,
                created_by={"username": "RainBoots"},
                page=page,
                total_pages=(len(movies) + 9) // 10,
                total_results=len(movies),
                item_count=len(movies),
                results=[
                    dict(media_type="movie", id=i) for i in movies[start : start + 10]
                ],
            )
            self.corrupt(data)
            if self.delayed and page == data["total_pages"]:
                self.movies.update(self.delayed)
                self.delayed = None
            return httpx.Response(200, json=data)
        assert request.method in ("POST", "DELETE")
        assert request.url.path == "/4/list/8744334/items"
        items = json.loads(request.content)["items"]
        assert all(item["media_type"] == "movie" for item in items)
        ids = {i["media_id"] for i in items}
        assert 0 < len(ids) == len(items) <= 20
        self.writes.append((request.method, ids, self.pages.copy()))
        if self.ignore != request.method:
            if request.method == "POST":
                self.movies.update(ids)
            else:
                self.movies.difference_update(ids)
        response = dict(
            success=True, results=[dict(item, success=True) for item in items]
        )
        self.ack(response)
        return httpx.Response(200, json=response)


@pytest.fixture
def api(monkeypatch, tmp_path):
    api = ListAPI()
    api.sleeps = []
    monkeypatch.setattr(sync.time, "sleep", api.sleeps.append)
    monkeypatch.setenv("TMDB_USER_ACCESS_TOKEN", "private-token")
    client = httpx.Client
    monkeypatch.setattr(
        sync.httpx,
        "Client",
        lambda **kw: client(transport=httpx.MockTransport(api), **kw),
    )
    api.path = tmp_path / "movies.json"
    return api


def movie(i):
    return dict(movie_title="Movie", tmdb_id=str(i), fel_confirmed=True)


def run(api, ids=range(2, 22), *args):
    # Multiple discs, a held movie, and a colliding TV identity.
    rows = [movie(i) for i in ids] + [
        movie(2),
        movie(157336),
        dict(movie(1), media_type="tv"),
    ]
    api.path.write_text(json.dumps(rows))
    return sync.main(["--releases", str(api.path), *args])


def test_reconcile_and_repeat(api, capsys):
    assert run(api) == 0
    assert api.writes == [("POST", {21}, [1, 2]), ("DELETE", {1}, [1, 2, 1, 2, 3])]
    assert api.pages[-2:] == [1, 2] and api.movies == set(range(2, 22))
    assert run(api) == 0 and len(api.writes) == 2
    assert "add=0 remove=0" in capsys.readouterr().out


def test_dry_run(api, capsys):
    assert run(api, range(2, 22), "--dry-run") == 0
    assert "add=1 remove=1" in capsys.readouterr().out
    assert not api.writes


def test_batches(api):
    assert run(api, range(1, 42)) == 0
    assert [len(ids) for _, ids, _ in api.writes] == [20, 1]


@pytest.mark.parametrize("count,remove", [(20, 2), (300, 11)])
def test_limit_before_add(api, count, remove):
    api.movies = set(range(1, count + 1))
    assert run(api, range(remove + 2, count + 2)) == 1
    assert not api.writes


@pytest.mark.parametrize(
    "bad",
    [
        lambda d: d.update(public=False),
        lambda d: d.update(name="Wrong"),
        lambda d: d.update(id=99),
        lambda d: d["created_by"].update(username="other"),
        lambda d: d.update(total_pages=501),
        lambda d: d.update(total_results=21),
        lambda d: d.update(page=True),
        lambda d: d.update(page=1),
        lambda d: d.update(total_pages=d["page"] + 1),
        lambda d: d.update(results=[]),
        lambda d: d["results"].pop(),
        lambda d: d["results"][0].update(id=True),
        lambda d: d["results"][0].update(id=1),
        lambda d: d["results"][0].update(id=2),
        lambda d: d["results"][0].update(media_type="tv"),
        lambda d: d.pop("results"),
    ],
)
def test_unsafe_read(api, bad):
    api.corrupt = bad
    assert run(api) == 1
    assert not api.writes


@pytest.mark.parametrize(
    "bad",
    [
        lambda d: d.update(success=False),
        lambda d: d.update(results=[]),
        lambda d: d["results"][0].update(success=False),
        lambda d: d["results"][0].update(media_id=999),
        lambda d: d["results"][0].pop("success"),
    ],
)
def test_unverified_add_aborts_before_delete(api, bad):
    api.ack = bad
    assert run(api) == 1
    assert [verb for verb, _, _ in api.writes] == ["POST"]


@pytest.mark.parametrize("ignore", ["POST", "DELETE"])
def test_failed_readback_never_repeats_write(api, ignore):
    api.ignore = ignore
    assert run(api) == 1
    assert [verb for verb, _, _ in api.writes] == (
        ["POST"] if ignore == "POST" else ["POST", "DELETE"]
    )


def test_delayed_add(api):
    api.ignore = "POST"
    api.ack = lambda d: setattr(api, "delayed", {21})
    assert run(api) == 0
    assert api.writes[-1] == ("DELETE", {1}, [1, 2, 1, 2, 1, 2, 3])
    assert len(api.writes) == 2


def test_retry_throttled_read(api):
    api.errors = [
        httpx.Response(429, headers={"Retry-After": "60"}),
        httpx.Response(503),
    ]
    assert run(api) == 0 and 60 in api.sleeps


@pytest.mark.parametrize("status", [302, 401, 429, 503])
def test_safe_error(api, capsys, status):
    api.errors = [
        httpx.Response(status, headers={"Retry-After": "180"}, text="private-token")
    ]
    assert run(api) == 1
    assert not api.writes
    out, err = capsys.readouterr()
    assert err and "private-token" not in out + err


def test_uncertain_write(api):
    def fail(data):
        if data["page"] == 2:
            api.errors.append(httpx.Response(503))

    api.corrupt = fail
    assert run(api) == 1 and not api.writes and not api.errors


def test_missing_token_and_invalid_catalog(api, monkeypatch):
    monkeypatch.delenv("TMDB_USER_ACCESS_TOKEN")
    assert run(api) == 1
    monkeypatch.setenv("TMDB_USER_ACCESS_TOKEN", "private-token")
    assert run(api, [0]) == 1 and not api.pages


def test_workflow():
    workflow = Path(".github/workflows/tmdb-sync.yml").read_text()
    for required in (
        "branches: [main]",
        "data/releases.json",
        "data/withheld.json",
        'cron: "43 10,22 * * *"',
        "workflow_dispatch:",
        "default: true",
        "github.event_name == 'workflow_dispatch' && inputs.dry_run",
        "github.ref == 'refs/heads/main'",
        "ref: main",
        "persist-credentials: false",
        "contents: read",
        "group: tmdb-sync",
        "cancel-in-progress: false",
        "secrets.TMDB_USER_ACCESS_TOKEN",
        "python -m tmdb_sync",
        "--dry-run",
    ):
        assert required in workflow
    assert "pull_request" not in workflow and "TMDB_API_KEY" not in workflow
