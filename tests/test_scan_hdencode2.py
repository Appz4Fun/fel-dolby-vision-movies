from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import urllib.error
from email.message import Message
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import mass_scan_nzbdav as scanner
import probe_bdmv_webdav as one_folder
import scan_hdencode2_bdmv_ffprobe as bdmv_scan
import scan_hdencode2_bdmv_remux_ffprobe as remux_scan

ENV = {
    "HYDRA_URL": "http://hydra.example",
    "HYDRA_API_KEY": "sekret",
    "NZBDAV_URL": "http://dav.example",
    "WEBDAV_API_KEY": "sekret",
    "WEBDAV_USERNAME": "user",
    "WEBDAV_PASSWORD": "pass",
}
DISC = "Home.2015.2160p.UHD.BluRay-A"
REMUX = "Home.2015.2160p.UHD.BluRay.REMUX-B"
STORAGE = "/mnt/remote/nzbdav/completed-symlinks/movies/"


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _feed(*titles) -> str:
    items = "".join(
        f"<item><title>{title}</title><link>http://hydra.example/{title}</link></item>"
        for title in titles
    )
    return f"<rss><channel>{items}</channel></rss>"


class Services:
    """A Hydra that finds `releases` and an NZBDav with `history` finished."""

    def __init__(self, releases, history=(), accepts=True):
        self.releases = releases
        self.history = {name: ("Completed", STORAGE + name) for name in history}
        self.accepts = accepts
        self.submitted = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        mode = request.url.params.get("mode")
        if request.url.host == "hydra.example":
            if request.url.path == "/api":
                return httpx.Response(200, text=_feed(*self.releases))
            return httpx.Response(200, text="<nzb/>")
        if mode == "addfile":
            name = request.url.params["nzbname"]
            self.submitted.append(name)
            if not self.accepts:
                return httpx.Response(500, json={"status": False, "error": "no"})
            self.history[name] = ("Completed", STORAGE + name)
            return httpx.Response(200, json={"status": True})
        slots = [
            {"name": name, "status": status, "storage": storage}
            for name, (status, storage) in self.history.items()
        ]
        return httpx.Response(
            200, json={mode: {"slots": slots if mode == "history" else []}}
        )


@pytest.fixture
def scan(monkeypatch, tmp_path):
    """Run one of the scripts over "Home 2015" and return its row and candidates."""

    def run(script, services, answers, *extra):
        client = httpx.Client
        monkeypatch.setattr(
            bdmv_scan.httpx,
            "Client",
            lambda **_k: client(transport=httpx.MockTransport(services)),
        )
        monkeypatch.setattr(script, "require_tools", lambda: None)
        monkeypatch.setattr(bdmv_scan, "propfind", lambda *_a, **_k: [])

        def scan_movie(_url, _auth, row, **_k):
            verdict, reason = answers[row["movie_path"].rsplit("/", 1)[-1]]
            return {
                "verdict": verdict,
                "reason": reason,
                "movie_path": row["movie_path"],
                "video_path": "v",
            }

        monkeypatch.setattr(bdmv_scan, "scan_movie", scan_movie)
        env = tmp_path / ".env"
        env.write_text("\n".join(f"{key}={value}" for key, value in ENV.items()))
        rows = tmp_path / "rows.csv"
        rows.write_text("title\nHome 2015\n")
        output = tmp_path / "out.csv"
        argv = ["--input", str(rows), "--output", str(output), "--env", str(env)]
        found = tmp_path / "candidates.csv"
        if script is remux_scan:
            argv += ["--candidate-output", str(found)]
        assert script.main([*argv, *extra]) == 0
        [row] = bdmv_scan.load_results(output).values()
        known = remux_scan.load_candidate_results(found).values()
        return row, {c["candidate_title"]: c["candidate_status"] for c in known}

    return run


@pytest.mark.parametrize(
    ("verdict", "status"), [("fel", "fel"), ("mel", "no_fel"), ("not_fel", "exhausted")]
)
def test_a_downloaded_disc_is_judged_by_the_library_scanner(scan, verdict, status):
    services = Services([DISC], history=[DISC])

    row, _ = scan(bdmv_scan, services, {DISC: (verdict, "not_profile_7")})

    assert row["status"] == status
    assert services.submitted == []
    if status != "exhausted":
        assert row["webdav_path"] == f"/content/movies/{DISC}"


def test_the_disc_scan_submits_first_and_checks_on_the_next_run(scan):
    services = Services([DISC])

    row, _ = scan(bdmv_scan, services, {})
    assert (row["status"], row["reason"]) == ("pending", "submitted_or_waiting")

    row, _ = scan(bdmv_scan, services, {DISC: ("fel", "rpu_profile_7_fel")})
    assert row["status"] == "fel"
    assert services.submitted == [DISC]


def test_the_remux_scan_goes_on_until_a_release_decides(scan):
    services = Services([REMUX, DISC])
    answers = {
        DISC: ("unknown", "main_feature_unknown"),
        REMUX: ("fel", "rpu_profile_7_fel"),
    }

    row, candidates = scan(remux_scan, services, answers)

    assert services.submitted == [DISC, REMUX], "Blu-ray folders come first"
    assert (row["status"], row["candidate"]) == ("fel", REMUX)
    assert candidates == {DISC: "unprobeable", REMUX: "probed_fel"}


@pytest.mark.parametrize("script", [bdmv_scan, remux_scan])
@pytest.mark.parametrize("reason", ["ffprobe_failed", "TimeoutExpired"])
def test_a_release_that_could_not_be_read_is_tried_again(scan, script, reason):
    services = Services([DISC], history=[DISC])

    row, _ = scan(script, services, {DISC: ("unknown", reason)})
    assert (row["status"], row["reason"]) == ("pending", reason)

    row, _ = scan(script, services, {DISC: ("mel", "rpu_profile_7_mel")})
    assert row["status"] == "no_fel"


@pytest.mark.parametrize("script", [bdmv_scan, remux_scan])
def test_a_refused_submission_is_tried_again(scan, script):
    row, _ = scan(script, Services([DISC], accepts=False), {})

    assert (row["status"], row["reason"]) == ("pending", "nzbdav_rejected_submission")


def test_discover_only_submits_nothing(scan):
    services = Services([DISC, REMUX])

    row, candidates = scan(remux_scan, services, {}, "--discover-only")

    assert services.submitted == []
    assert row["status"] == "pending"
    assert candidates == {DISC: "discovered", REMUX: "discovered"}


@pytest.mark.parametrize("script", [bdmv_scan, remux_scan])
def test_a_wrong_nzbdav_key_stops_the_run(scan, script):
    services = Services([DISC])

    def refuse(request):
        if request.url.params.get("mode") == "queue":
            return httpx.Response(200, json={"status": False, "error": "bad key"})
        return services(request)

    with pytest.raises(RuntimeError, match="NZBDav queue failed: bad key"):
        scan(script, refuse, {})
    assert services.submitted == []


@pytest.mark.parametrize(("code", "stops"), [(404, False), (401, True), (503, True)])
def test_only_a_missing_folder_is_a_problem_of_one_release(monkeypatch, code, stops):
    def urlopen(request, timeout):
        raise urllib.error.HTTPError(request.full_url, code, "", Message(), None)

    monkeypatch.setattr(scanner.urllib.request, "urlopen", urlopen)
    slot = {"storage": STORAGE + DISC}

    if stops:
        with pytest.raises(RuntimeError, match=f"HTTP {code}"):
            bdmv_scan.judge_download(ENV, slot, 5)
    else:
        reason = bdmv_scan.judge_download(ENV, slot, 5)["reason"]
        assert reason == "webdav_folder_not_found"
        assert reason not in bdmv_scan.FINAL_REASONS


@pytest.mark.parametrize("storage", ["", "/"])
def test_a_download_without_a_folder_is_not_scanned(storage):
    judged = bdmv_scan.judge_download(ENV, {"storage": storage}, 5)

    assert judged["reason"] == "completed_without_storage"


def test_a_folder_listed_without_a_trailing_slash_is_searched(monkeypatch):
    """NZBDav marks folders with <collection> only."""
    root = f"/content/movies/{REMUX}"

    def entry(path, size=None):
        kind = (
            f"<d:getcontentlength>{size}</d:getcontentlength>"
            if size
            else "<d:resourcetype><d:collection/></d:resourcetype>"
        )
        return f"<d:response><d:href>{path}</d:href>{kind}</d:response>"

    listings = {
        root: entry(root) + entry(f"{root}/movie"),
        f"{root}/movie": entry(f"{root}/movie") + entry(f"{root}/movie/a.mkv", 9),
    }

    def urlopen(request, timeout):
        listing = listings[request.selector.rstrip("/")]
        xml = f'<d:multistatus xmlns:d="DAV:">{listing}</d:multistatus>'
        return io.BytesIO(xml.encode())

    probed = []

    def run(command, **_kwargs):
        probed.append(command[-1])
        side_data = [{"dv_profile": 7, "el_present_flag": 1}]
        output = json.dumps({"streams": [{"side_data_list": side_data}]})
        return scanner.subprocess.CompletedProcess(command, 0, output, "")

    monkeypatch.setattr(scanner.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(scanner, "LOCAL_COMPLETED_ROOTS", ())
    monkeypatch.setattr(scanner.subprocess, "run", run)
    monkeypatch.setattr(
        scanner,
        "classify_rpu",
        lambda *_a, **_k: {"verdict": "fel", "reason": "rpu", "summary": ""},
    )

    judged = bdmv_scan.judge_download(ENV, {"storage": STORAGE + REMUX}, 5)

    assert (judged["verdict"], judged["reason"]) == ("fel", "rpu")
    assert probed == [f"http://dav.example{root}/movie/a.mkv"]


def test_unfinished_titles_go_after_new_ones():
    rows = [{"title": name} for name in ("Done", "Waiting", "New", "New")]
    results = {"Done": {"status": "exhausted"}, "Waiting": {"status": "pending"}}

    assert bdmv_scan.titles_to_scan(rows, results) == [(3, "New"), (2, "Waiting")]


def test_an_ambiguous_title_says_what_to_add(scan):
    services = Services(["Home.2015.2160p.UHD.BluRay-A"])
    client = _client(lambda _r: httpx.Response(200, text=_feed(DISC, "Home.2009.WEB")))

    row = bdmv_scan.process_row(1, "Home", ENV, client, argparse.Namespace())

    assert row["status"] == "skipped"
    assert row["reason"] == "Home: add a year, one of 2009, 2015"
    assert services.submitted == []


def test_candidates_without_a_link_are_skipped():
    feed = _feed(DISC).replace(f"http://hydra.example/{DISC}", "")
    client = _client(lambda _request: httpx.Response(200, text=feed))

    assert bdmv_scan.hydra_candidates(client, ENV, "Home 2015", {"bdmv"}) == []


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (httpx.Response(429), "^Hydra search failed: HTTP 429$"),
        (
            httpx.Response(200, text='<error code="100" description="Wrong api key"/>'),
            "error 100: Wrong api key",
        ),
    ],
)
def test_a_failed_search_does_not_reveal_the_api_key(answer, message):
    client = _client(lambda _request: answer)

    with pytest.raises(RuntimeError, match=message) as error:
        bdmv_scan.hydra_candidates(client, ENV, "Home 2015", {"bdmv"})
    assert "sekret" not in str(error.value)


@pytest.mark.parametrize(
    ("release", "kind"),
    [
        (DISC, "bdmv"),
        (REMUX, "remux"),
        ("Home.2015.2160p.UHD.Blu-ray-A", "bdmv"),
        ("Home.2015.1080p.BluRay-A", ""),
        ("Home.2015.2160p.WEB-DL-A", ""),
        ("Home.2015.2160p.UHD.BluRay.x265-A", ""),
    ],
)
def test_release_kind(release, kind):
    assert bdmv_scan.release_kind(release) == kind


def test_missing_programs_stop_the_run(monkeypatch):
    monkeypatch.setattr(
        scanner.shutil, "which", lambda name: None if name == "dovi_tool" else "/bin/x"
    )

    with pytest.raises(SystemExit, match="Install these programs first: dovi_tool$"):
        scanner.require_tools()


def test_one_folder_is_checked_by_the_library_scanner(monkeypatch, tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text("\n".join(f"{key}={value}" for key, value in ENV.items()))
    asked = []

    def scan_movie(base_url, _auth, row, **_kwargs):
        asked.append((base_url, row["movie_path"]))
        return {"verdict": "fel", "reason": "rpu", "video_path": "a.mkv", "error": ""}

    monkeypatch.delenv("WEBDAV_URL", raising=False)
    monkeypatch.setattr(one_folder, "require_tools", lambda: None)
    monkeypatch.setattr(one_folder, "scan_movie", scan_movie)

    assert one_folder.main(["/content/movies/a (1)", "--env", str(env)]) == 0
    assert asked == [("http://dav.example", "/content/movies/a (1)")]
    assert capsys.readouterr().out == "fel: rpu\nvideo: a.mkv\n"


def test_results_survive_a_round_trip(tmp_path):
    path = tmp_path / "out.csv"
    row = bdmv_scan.base_result(1, "Home", status="fel")

    bdmv_scan.write_results(path, {"Home": row})

    assert bdmv_scan.load_results(path) == {"Home": row}
    assert list(csv.DictReader(path.open()))[0]["status"] == "fel"
