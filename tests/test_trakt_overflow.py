"""Account limits, ownership and retry safety for multi-list Trakt sync."""

import json

import httpx
import pytest

import trakt_sync as sync


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    delays = []
    monkeypatch.setattr(sync.time, "sleep", delays.append)
    return delays


class Account:
    def __init__(self):
        self.limits = {"item_count": 2, "count": 5}
        self.lists = [
            {"name": "FEL", "privacy": "private", "ids": {"slug": "fel"}},
            {"name": "FEL Part 2", "privacy": "public", "ids": {"slug": "other"}},
        ]
        self.movies = {"fel": {"tt1", "tt2", "tt3"}, "other": {"tt9"}}
        self.tmdb = {}
        self.writes = []
        self.reject = None

    def handle(self, request):
        path = request.url.path
        if path == "/oauth/token":
            return httpx.Response(
                200, json={"access_token": "a", "refresh_token": "new"}
            )
        if path == "/users/settings":
            if self.reject == path:
                return httpx.Response(503)
            return httpx.Response(200, json={"limits": {"list": self.limits}})
        if request.method == "POST":
            self.writes.append(path)
            if self.reject == path:
                return httpx.Response(420)
            body = json.loads(request.content)
            if path == "/users/u/lists":
                slug = f"part-{len(self.lists)}"
                row = {**body, "ids": {"slug": slug}}
                self.movies[slug] = set()
                self.lists.append(row)
                return httpx.Response(201, json=row)
            items = self.movies[path.split("/")[4]]
            by_tmdb = {v: k for k, v in self.tmdb.items()}
            ids = {
                movie["ids"].get("imdb") or by_tmdb[movie["ids"]["tmdb"]]
                for movie in body["movies"]
            }
            if path.endswith("/remove"):
                if self.reject != "remove":
                    items.difference_update(ids)
            elif self.reject != "silent":
                items.update(ids)
                assert len(items) <= self.limits["item_count"]
            return httpx.Response(201, json={})
        if path == "/users/u/lists":
            page = int(request.url.params["page"])
            return httpx.Response(
                200,
                json=self.lists[page - 1 : page],
                headers={"X-Pagination-Page-Count": str(len(self.lists))},
            )
        slug = path.split("/")[4]
        return httpx.Response(
            200,
            json=[
                {"movie": {"ids": {"imdb": i, "tmdb": self.tmdb.get(i)}}}
                for i in self.movies[slug]
            ],
        )

    def run(self, tmp_path, ids="123456", dry=False, second=None, rows=None):
        releases = tmp_path / "data.json"
        releases.write_text(json.dumps(rows or [{"imdb_id": f"tt{i}"} for i in ids]))
        with httpx.Client(
            transport=httpx.MockTransport(self.handle), base_url=sync.TRAKT_BASE_URL
        ) as client:
            return sync.run_sync(
                http=client,
                user="u",
                slug="fel",
                second_slug=second,
                client_id="id",
                client_secret="secret",
                refresh_token="old",
                refresh_token_out=tmp_path / "out",
                releases_path=releases,
                dry_run=dry,
                allow_empty=False,
            )


def test_overflow_preserves_grandfathered_primary_and_reuses_numbered_lists(tmp_path):
    a = Account()
    assert a.run(tmp_path, dry=True).added == 3
    assert a.writes == []
    summary = a.run(tmp_path)
    assert (summary.added, summary.removed, summary.unchanged) == (3, 0, 3)
    assert a.movies == {
        "fel": {"tt1", "tt2", "tt3"},
        "other": {"tt9"},
        "part-2": {"tt4", "tt5"},
        "part-3": {"tt6"},
    }
    assert all(row["privacy"] == "private" for row in a.lists[2:])
    assert len({row["name"] for row in a.lists}) == 4
    a.writes.clear()
    assert a.run(tmp_path).unchanged == 6
    assert not a.writes
    a.movies["part-3"].add("tt4")
    assert a.run(tmp_path, "12345").removed == 2
    assert a.movies["part-3"] == set()
    a.run(tmp_path, "123457")
    assert a.movies["part-3"] == {"tt7"}


@pytest.mark.parametrize(
    "bad",
    [
        "capacity",
        "limits",
        "primary",
        "duplicate",
        "same_part",
        "privacy",
        "settings",
        "pagination",
    ],
)
def test_unsafe_overflow_plan_stops_before_writes(tmp_path, bad, monkeypatch):
    a = Account()
    if bad == "settings":
        a.reject = "/users/settings"
    elif bad == "pagination":
        monkeypatch.setattr(sync, "MAX_LIST_FETCH_PAGES", 1)
    elif bad == "limits":
        a.limits["item_count"] = 0
    elif bad == "capacity":
        a.limits["count"] = 3
    elif bad == "primary":
        a.lists.pop(0)
    elif bad == "privacy":
        a.lists[0].pop("privacy")
    else:
        a.run(tmp_path)
        copy = a.lists[-1].copy()
        if bad == "same_part":
            copy["ids"] = {"slug": "another"}
        a.lists.append(copy)
        a.writes.clear()
    with pytest.raises(sync.TraktError):
        a.run(tmp_path)
    assert a.writes == []
    assert (tmp_path / "out").read_text() == "new"


@pytest.mark.parametrize(
    "failure", ["/users/u/lists", "/users/u/lists/part-2/items", "silent"]
)
def test_incomplete_overflow_never_prunes_and_recovers(tmp_path, failure):
    a = Account()
    a.reject = failure
    with pytest.raises(sync.TraktError):
        a.run(tmp_path, "1245")
    assert a.movies["fel"] == {"tt1", "tt2", "tt3"}
    a.reject = None
    a.run(tmp_path, "1245")
    assert a.movies == {
        "fel": {"tt1", "tt2"},
        "other": {"tt9"},
        "part-2": {"tt4", "tt5"},
    }


def test_silent_removal_failure_is_detected(tmp_path, waits):
    a = Account()
    a.reject = "remove"
    with pytest.raises(sync.TraktError, match="after removals"):
        a.run(tmp_path, "12")
    assert waits == [3, 12, 45, 90, 150]
    assert len(a.writes) == 1
    assert a.movies["fel"] == {"tt1", "tt2", "tt3"}


def test_pinned_second_list_is_reused_without_changing_metadata(tmp_path):
    a = Account()
    a.movies["other"].clear()
    a.lists[1]["privacy"] = "private"
    a.run(tmp_path, "12345", second="other")
    assert a.writes == ["/users/u/lists/other/items"]
    assert a.movies["other"] == {"tt4", "tt5"}
    a.run(tmp_path, second="other")
    assert a.lists[-1]["description"].endswith("part 3")
    assert a.movies["part-2"] == {"tt6"}
    a.writes.clear()
    assert a.run(tmp_path, second="other").unchanged == 6
    assert not a.writes


@pytest.mark.parametrize("second", ["fel", "missing", "other"])
def test_invalid_or_conflicting_second_list_never_creates_a_replacement(
    tmp_path, second
):
    a = Account()
    if second == "other":
        a.run(tmp_path)
        a.lists[1]["privacy"] = "private"
        a.writes.clear()
    with pytest.raises(sync.TraktError):
        a.run(tmp_path, second=second)
    assert not a.writes


def test_pinned_second_can_also_have_the_managed_marker(tmp_path):
    a = Account()
    a.run(tmp_path)
    a.writes.clear()
    assert a.run(tmp_path, second="part-2").unchanged == 6
    assert not a.writes


def test_movie_alias_survives_sync_addition_and_duplicate_cleanup(tmp_path):
    a = Account()
    a.lists[1]["privacy"] = "private"
    a.tmdb = {"tt8272064": 631842}
    rows = [
        {"imdb_id": "tt1"},
        {"imdb_id": "tt2"},
        {"imdb_id": "tt3"},
        {"imdb_id": "tt15679400", "tmdb_id": "631842"},
        {"imdb_id": "tt8", "tmdb_id": "631842", "media_type": "tv"},
    ]
    result = a.run(tmp_path, second="other", rows=rows)
    assert (result.added, result.removed) == (1, 1)
    assert a.movies["other"] == {"tt8272064"}
    a.writes.clear()
    assert a.run(tmp_path, second="other", rows=rows).unchanged == 4
    assert a.writes == []
    a.movies["fel"].add("tt8272064")
    a.run(tmp_path, second="other", rows=rows)
    assert a.movies["other"] == set()
    assert "tt8272064" in a.movies["fel"]


@pytest.mark.parametrize("conflict", ["catalog", "trakt", "reverse"])
def test_ambiguous_movie_identity_aborts_before_writes(tmp_path, conflict):
    a = Account()
    a.tmdb = {"tt1": 123}
    rows = [{"imdb_id": "tt2", "tmdb_id": "123"}]
    if conflict == "catalog":
        rows.append({"imdb_id": "tt1", "tmdb_id": 123})
    elif conflict == "reverse":
        rows.append({"imdb_id": "tt2", "tmdb_id": 456})
    else:
        rows.append({"imdb_id": "tt1"})
    with pytest.raises(sync.TraktError, match="ambiguous movie"):
        a.run(tmp_path, rows=rows)
    assert a.writes == []


def test_stale_reads_after_add_and_remove_only_retry_gets(tmp_path, waits, monkeypatch):
    a = Account()
    handle = a.handle
    stale = {}
    refreshes = []

    def lagged(request):
        path = request.url.path
        if path == "/oauth/token":
            refreshes.append(path)
        elif path.endswith(("/items", "/items/remove")):
            slug = path.split("/")[4]
            stale[f"/users/u/lists/{slug}/items/movies"] = list(a.movies[slug])
        elif path in stale:
            return httpx.Response(
                200, json=[{"movie": {"ids": {"imdb": im}}} for im in stale.pop(path)]
            )
        return handle(request)

    monkeypatch.setattr(a, "handle", lagged)
    result = a.run(tmp_path, "124")
    assert (result.added, result.removed) == (1, 1)
    assert waits == [3, 3]
    assert len(refreshes) == 1
    assert a.writes == [
        "/users/u/lists",
        "/users/u/lists/part-2/items",
        "/users/u/lists/fel/items/remove",
    ]


@pytest.mark.parametrize("capacity", [2, 5])
def test_primary_is_read_only_even_with_stale_movies_or_free_space(tmp_path, capacity):
    a = Account()
    a.limits["item_count"] = capacity
    a.lists[1]["privacy"] = "private"
    result = a.run(tmp_path, "124", second="other")
    assert a.movies["fel"] == {"tt1", "tt2", "tt3"}
    assert a.movies["other"] == {"tt4"}
    assert (result.added, result.removed) == (1, 1)
    assert all("/fel/" not in path for path in a.writes)
    a.writes.clear()
    a.run(tmp_path, "124", second="other")
    assert not a.writes


def test_grandfathered_id_is_protected_even_after_rename_without_second(tmp_path):
    a = Account()
    a.lists[0]["ids"]["trakt"] = 34854686
    a.run(tmp_path, "124")
    assert a.movies["fel"] == {"tt1", "tt2", "tt3"}
    assert a.movies["part-2"] == {"tt4"}
    assert a.lists[-1]["description"].endswith("part 2")


def test_frozen_id_cannot_be_selected_as_overflow(tmp_path):
    a = Account()
    a.lists[1].update(privacy="private", ids={"slug": "other", "trakt": 34854686})
    with pytest.raises(sync.TraktError, match="configured as overflow"):
        a.run(tmp_path, second="other")
    assert not a.writes


def test_incomplete_primary_aborts_before_writes(tmp_path):
    a = Account()
    a.lists[1]["privacy"] = "private"
    a.lists[0]["item_count"] = 1165
    with pytest.raises(sync.TraktError, match="incomplete read-only"):
        a.run(tmp_path, second="other")
    assert not a.writes


def test_default_primary_targets_existing_part_two(tmp_path, monkeypatch):
    a = Account()
    monkeypatch.setattr(sync, "FROZEN_SLUGS", {"fel"})
    a.lists[1].update(privacy="private", ids={"slug": "dolby-vision-fel-2"})
    a.movies["dolby-vision-fel-2"] = a.movies.pop("other")
    a.run(tmp_path, "124")
    assert a.movies["dolby-vision-fel-2"] == {"tt4"}
    assert a.movies["fel"] == {"tt1", "tt2", "tt3"}


def test_delayed_second_list_visibility_does_not_repeat_write(tmp_path, waits):
    account = Account()
    account.movies["other"].clear()
    account.lists[1]["privacy"] = "private"
    original = account.handle

    def delayed(request):
        if request.method == "GET" and request.url.path.endswith("/other/items/movies"):
            assert request.headers["Cache-Control"] == "no-cache"
            if account.writes and sum(waits) <= 60:
                return httpx.Response(200, json=[])
        return original(request)

    account.handle = delayed
    account.run(tmp_path, "12345", second="other")
    assert waits == [3, 12, 45, 90]
    assert account.writes == ["/users/u/lists/other/items"]
    assert account.movies["fel"] == {"tt1", "tt2", "tt3"}
