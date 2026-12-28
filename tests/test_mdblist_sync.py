import json
from pathlib import Path

import httpx
import pytest

import mdblist_sync as sync


def movie(tmdb, year=2026):
    return dict(
        movie_title="Film",
        tmdb_id=str(tmdb),
        release_date=str(year),
        fel_confirmed=True,
    )


class ListAPI:
    def __init__(self):
        self.movies = list(range(1, 21))
        self.target = dict(
            id=261876, user_name="xbmc4lyfe", slug="dolby-vision-7-fel", dynamic=False
        )
        self.writes = []
        self.ignore = None
        self.corrupt = lambda page: None

    def __call__(self, request):
        url = request.url
        assert url.host == "api.mdblist.com"
        assert url.params["apikey"] == "secret"
        if url.path == "/lists/user":
            return httpx.Response(200, json=[dict(self.target, items=len(self.movies))])
        assert url.path.startswith("/lists/261876/items")
        if request.method == "GET":
            assert url.params["sort"] == "usort"
            start = int(url.params.get("cursor", 0))
            items = self.movies[start : start + 12]
            page = dict(
                movies=[dict(mediatype="movie", ids={"tmdb": i}) for i in items],
                shows=[],
                seasons=[],
                episodes=[],
                pagination=dict(
                    total=len(self.movies),
                    has_more=start + len(items) < len(self.movies),
                ),
            )
            if page["pagination"]["has_more"]:
                page["pagination"]["next_cursor"] = str(start + len(items))
            self.corrupt(page)
            return httpx.Response(200, json=page)
        assert request.method == "POST"
        body = json.loads(request.content)
        action = url.path.split("/")[-1]
        self.writes.append(action)
        if action == self.ignore:
            return httpx.Response(200, json={})
        if action == "reorder":
            assert body["position"] == "top"
            ids = [x["ids"]["tmdb"] for x in body["items"]]
            assert all(x["mediatype"] == "movie" for x in body["items"])
            assert len(ids) <= 1000
            self.movies = ids + [x for x in self.movies if x not in ids]
        else:
            ids = [x["tmdb"] for x in body["movies"]]
            if action == "add":
                self.movies.extend(ids)
            else:
                assert action == "remove"
                for i in ids:
                    self.movies.remove(i)
        return httpx.Response(200, json={})


@pytest.fixture
def api():
    return ListAPI()


@pytest.fixture
def run(api, tmp_path):
    def execute(rows, dry=False):
        path = tmp_path / "releases.json"
        path.write_text(json.dumps(rows))
        with httpx.Client(
            base_url="https://api.mdblist.com",
            params={"apikey": "secret"},
            transport=httpx.MockTransport(api),
        ) as http:
            sync.run_sync(http, path, dry_run=dry)

    return execute


def catalog():
    return [movie(i) for i in range(2, 22)]


def test_sync_verified_delta_aliases_and_order(api, run):
    rows = [
        movie(2, 2000),
        dict(movie(1), media_type="tv"),
        dict(movie(3), imdb_id="tt1234567"),
        *catalog(),
    ]
    run(rows, dry=True)
    assert api.writes == []
    run(rows)
    assert api.writes == ["add", "remove", "reorder"]
    assert api.movies == [3, 2, *range(4, 22)]
    api.writes.clear()
    run(rows)
    assert not api.writes


def test_large_reorder_across_batches(api, run):
    api.movies = []
    run([movie(i) for i in range(1, 1004)] + [movie(1004, 2027)])
    assert api.movies == [1004, *range(1, 1004)]


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [movie(0)],
        [movie("bad")],
        [dict(movie(1), media_type="episode")],
        [dict(movie(1), fel_confirmed=False)],
        [dict(movie(1), media_type="tv")],
        [movie(1)],
    ],
)
def test_invalid_or_mass_removal(api, run, rows):
    with pytest.raises(sync.SyncError):
        run(rows)
    assert not api.writes


@pytest.mark.parametrize(
    "change", [{"slug": "other"}, {"user_name": "other"}, {"id": 1}, {"dynamic": True}]
)
def test_target_must_match(api, run, change):
    api.target.update(change)
    with pytest.raises(sync.SyncError):
        run(catalog())
    assert not api.writes


@pytest.mark.parametrize(
    "corrupt",
    [
        lambda p: p.update(shows=[{}]),
        lambda p: p["movies"][0].update(mediatype="show"),
        lambda p: p["movies"][0]["ids"].update(tmdb=None),
        lambda p: p["movies"].pop(),
        lambda p: p["movies"].append(p["movies"][0]),
        lambda p: p["pagination"].update(total=18),
        lambda p: p["pagination"].pop("next_cursor", None),
        lambda p: p["pagination"].update(next_cursor="0", has_more=True),
    ],
)
def test_bad_page_never_writes(api, run, corrupt):
    api.corrupt = corrupt
    with pytest.raises(sync.SyncError):
        run(catalog())
    assert not api.writes


@pytest.mark.parametrize("action", ["add", "remove", "reorder"])
def test_verify_every_write_stage(api, run, action):
    api.ignore = action
    with pytest.raises(sync.SyncError):
        run([movie(21, 2027), *catalog()])
    assert api.writes[-1] == action


def test_cli_missing_key(monkeypatch, capsys):
    monkeypatch.delenv("MDBLIST_API_KEY", raising=False)
    assert sync.main([]) != 0
    assert "MDBLIST_API_KEY" in capsys.readouterr().err


@pytest.mark.parametrize("failure", [None, 429, "network", "malformed"])
def test_cli_hides_key(tmp_path, monkeypatch, capsys, respx_mock, failure):
    monkeypatch.setenv("MDBLIST_API_KEY", "secret")
    api = ListAPI()
    path = tmp_path / "releases.json"
    path.write_text(json.dumps(catalog()))

    def handle(request):
        if failure == "network":
            raise httpx.ConnectError(str(request.url))
        if failure == "malformed":
            return httpx.Response(200, json={"error": "secret"})
        if failure:
            return httpx.Response(failure, text="secret")
        return api(request)

    respx_mock.route().mock(side_effect=handle)
    assert sync.main(["--dry-run", "--releases", str(path)]) == int(bool(failure))
    output = capsys.readouterr()
    assert "secret" not in output.err + output.out
    assert not api.writes
    if not failure:
        assert "add=1 remove=1" in output.out


def test_workflow_runs_on_main_with_only_mdblist_secret():
    workflows = Path(".github/workflows")
    mdb = (workflows / "mdblist-sync.yml").read_text()
    trakt = (workflows / "trakt-sync.yml").read_text()

    def triggers(text):
        return text.split("\non:\n")[1].split("\npermissions:")[0]

    assert triggers(mdb) == triggers(trakt).replace("      - data/withheld.json\n", "")
    assert "permissions:\n  contents: read" in mdb
    assert "group: mdblist-sync" in mdb
    assert "cancel-in-progress: false" in mdb
    assert "if: github.ref == 'refs/heads/main'" in mdb
    setup, step = mdb.split("- name: Sync MDBList")
    assert "secrets." not in setup
    assert step.count("secrets.") == 1
    assert "MDBLIST_API_KEY: ${{ secrets.MDBLIST_API_KEY }}" in step
    assert "python -m mdblist_sync --releases data/releases.json" in step


@pytest.mark.parametrize(
    "row",
    [dict(movie(22), media_type=v) for v in (None, False, "")]
    + [{"movie_title": "Film", "tmdb_id": "22"}],
)
def test_ambiguous_movie_cannot_default_to_confirmed(api, run, row):
    with pytest.raises(sync.SyncError):
        run([*catalog(), row])
    assert not api.writes


@pytest.mark.parametrize("count,removed", [(300, 11), (20, 2)])
def test_each_removal_limit_prevents_even_additions(api, run, count, removed):
    api.movies = list(range(1, count + 1))
    with pytest.raises(sync.SyncError):
        run([movie(i) for i in range(removed + 1, count + 2)])
    assert not api.writes


def test_reviewed_withdrawals_keep_both_alternate_pressings(api, run):
    wanted = [76600, 14069, *range(1, 1309)]
    api.movies = [*wanted, *sync.REVIEWED_REMOVALS]
    rows = [movie(i) for i in wanted]
    run(rows, dry=True)
    assert not api.writes
    run(rows)
    assert api.movies == wanted
    assert api.writes == ["remove"]
    run(rows)
    assert api.writes == ["remove"]


@pytest.mark.parametrize("change", ["swap", "addition", "missing", "restored", "small"])
def test_reviewed_batch_rejects_drift_before_writes(api, run, change):
    wanted = [76600, 14069, *range(1, 1309)]
    removed = sorted(sync.REVIEWED_REMOVALS)
    if change == "swap":
        removed[0] = 999999
    elif change == "missing":
        removed.pop()
    elif change == "restored":
        wanted[0] = 999999
    elif change == "small":
        wanted = wanted[:30]
    api.movies = wanted + removed
    if change == "addition":
        wanted.append(999999)
    with pytest.raises(sync.SyncError, match="Refusing"):
        run([movie(i) for i in wanted])
    assert not api.writes
