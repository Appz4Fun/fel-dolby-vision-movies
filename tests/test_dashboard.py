import json
from pathlib import Path

from dashboard import build_dashboard
from models import FelEvidence, FelRelease


def release(title: str, date: str, group: str = "GROUP") -> FelRelease:
    return FelRelease(
        movie_title=title,
        release_date=date,
        audio_formats=["TrueHD Atmos"],
        english_audio="Yes",
        fel_evidence=FelEvidence(
            source_url=f"https://example.test/{title}",
            quote=f"{title} is Profile 7 FEL",
            evidence_type="fixture",
        ),
        additional_characteristics={"release_group": group},
    )


def test_dashboard_writes_index_and_copied_json(tmp_path: Path):
    matrix = release("The Matrix", "1999")

    build_dashboard([matrix], output_dir=tmp_path / "dist")

    html = (tmp_path / "dist/index.html").read_text(encoding="utf-8")
    assert "The Matrix" in html
    assert "TrueHD Atmos" in html
    assert "Filter" in html
    assert "poster-placeholder" in html
    assert (tmp_path / "dist/releases.json").exists()


def test_dashboard_sorts_newest_first_and_omits_groups_from_html(tmp_path: Path):
    build_dashboard(
        [
            release("Older", "2020", group="OLDR"),
            release("Unknown Date", "Unknown", group="UNKN"),
            release("Newer", "2026-05-01", group="NEWR"),
        ],
        output_dir=tmp_path / "dist",
    )

    html = (tmp_path / "dist/index.html").read_text(encoding="utf-8")
    assert html.index("Newer") < html.index("Older") < html.index("Unknown Date")
    assert "NEWR" not in html
    assert "OLDR" not in html
    assert "UNKN" not in html

    data = json.loads((tmp_path / "dist/releases.json").read_text(encoding="utf-8"))
    assert [item["movie_title"] for item in data] == [
        "Newer",
        "Older",
        "Unknown Date",
    ]


def _enriched_release() -> FelRelease:
    return FelRelease(
        movie_title="Nosferatu",
        release_date="2024",
        fel_evidence=FelEvidence(
            source_url="https://reddit.test/fel",
            quote="Nosferatu FEL",
            evidence_type="reddit-list",
        ),
        tmdb_id="426063",
        poster_path="data/posters/426063.jpg",
        release_url="https://www.themoviedb.org/movie/426063",
    )


def test_dashboard_renders_poster_image_and_both_links(tmp_path: Path):
    poster_src = tmp_path / "data" / "posters"
    poster_src.mkdir(parents=True)
    (poster_src / "426063.jpg").write_bytes(b"jpeg")

    build_dashboard(
        [_enriched_release()],
        output_dir=tmp_path / "dist",
        poster_src=poster_src,
    )

    html = (tmp_path / "dist" / "index.html").read_text(encoding="utf-8")
    assert 'src="posters/426063.jpg"' in html
    assert '"source_url": "https://reddit.test/fel"' in html
    assert 'href="https://www.themoviedb.org/movie/426063"' in html
    assert (tmp_path / "dist" / "posters" / "426063.jpg").exists()


def test_dashboard_has_total_count_and_sortable_list(tmp_path: Path):
    build_dashboard(
        [_enriched_release(), _enriched_release()],
        output_dir=tmp_path / "dist",
        poster_src=tmp_path / "data" / "posters",
    )

    html = (tmp_path / "dist" / "index.html").read_text(encoding="utf-8")
    assert "2 confirmed Profile 7 FEL releases" in html
    assert 'id="view-cards"' in html
    assert 'id="view-list"' in html
    assert "<table" in html and "sortTable" in html


def test_dashboard_defaults_to_responsive_list_without_year_or_fel_columns(
    tmp_path: Path,
):
    build_dashboard(
        [_enriched_release()],
        output_dir=tmp_path / "dist",
        poster_src=tmp_path / "data" / "posters",
    )

    html = (tmp_path / "dist" / "index.html").read_text(encoding="utf-8")
    assert 'id="view-list" class="active"' in html
    assert 'id="view-cards" class="active"' not in html
    assert '["Poster"' in html
    assert "posterThumb(r)" in html
    assert '["Release Date"' in html
    assert '["Blu-ray Date"' in html
    assert (
        html.index('["Poster"')
        < html.index('["Movie"')
        < html.index('["Release Date"')
        < html.index('["Blu-ray Date"')
    )
    assert '["Year"' not in html
    assert '["FEL"' not in html
    assert '["BR Link"' in html
    assert '["Validity of sources"' in html
    assert '["TMDB"' in html
    assert "@media (max-width:" in html


def test_focusable_release_table_is_separate_from_expandable_controls(tmp_path):
    from bs4 import BeautifulSoup

    build_dashboard([_enriched_release()], output_dir=tmp_path)
    page = BeautifulSoup((tmp_path / "index.html").read_text(), "html.parser")
    assert page.select_one(
        'main > #list[role="region"][tabindex="0"][aria-label="Releases"]'
    )
    for control in ("#view-list.active", ".guide", ".ratings-bar", "#unverified"):
        assert page.select_one(f"main > .catalog-tools {control}")


def test_dashboard_escapes_release_text_and_split_link_labels(tmp_path: Path):
    item = FelRelease(
        movie_title='Alien <script>alert("x")</script>',
        release_date="1979",
        fel_evidence=FelEvidence(
            source_url="https://source.test/?q=<unsafe>",
            quote="Alien FEL",
            evidence_type="fixture",
        ),
        bluray_url="https://blu-ray.test/Alien",
        release_url="https://tmdb.test/movie/1",
    )

    build_dashboard([item], output_dir=tmp_path / "dist")

    html = (tmp_path / "dist/index.html").read_text(encoding="utf-8")
    assert "<script>alert" not in html
    assert "Alien &lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in html
    assert "\\u003cunsafe>" in html
    assert 'href="https://source.test/?q=<unsafe>"' not in html
    assert "escapeHtml(url)" in html
    assert '["Score"' in html
    assert 'dialog id="report"' in html
    assert '["BR Link"' in html
    assert '["Validity of sources"' in html
    assert '["TMDB"' in html
    assert '<a href="https://blu-ray.test/Alien" rel="noreferrer">BR</a>' in html
    assert '<a href="https://tmdb.test/movie/1" rel="noreferrer">TMDB</a>' in html


def test_dashboard_publishes_media_type_in_public_payload(tmp_path: Path):
    """dist/releases.json is the machine-readable public output; consumers
    need the persisted media namespace to interpret tmdb_id (TMDB movie and
    TV ids are independent sequences)."""
    got = release("Game of Thrones: The Complete First Season", "2011")
    got.tmdb_id = "1399"
    got.media_type = "tv"
    movie = release("Heat", "1995")
    movie.tmdb_id = "949"

    build_dashboard([got, movie], output_dir=tmp_path / "dist")

    data = json.loads((tmp_path / "dist/releases.json").read_text(encoding="utf-8"))
    by_title = {item["movie_title"]: item for item in data}
    assert by_title["Game of Thrones: The Complete First Season"]["media_type"] == "tv"
    assert by_title["Heat"]["media_type"] == "movie"


def test_disc_reports_have_matched_video_and_sources():
    import re

    folder = Path(__file__).resolve().parents[1] / "data"
    records = json.loads((folder / "disc_evidence.json").read_text())
    assert all(re.fullmatch(r"movie/[1-9]\d*", key) for key in records)
    alternates = {
        "movie/346648": "https://forum.blu-ray.com/showthread.php?p=14814504#post14814504",
        "movie/701121": "https://github.com/Appz4Fun/fel-dolby-vision-movies/blob/main/docs/bitstreams/701121.md",
        "movie/76600": "https://www.xrel.to/movie-nfo/3049272/",
        "movie/14069": "https://hdduck.com/thread-110115-1-1.html",
    }
    for key, entry in records.items():
        if "report" not in entry:
            continue
        assert entry["url"].startswith(alternates.get(key, "https://hdencode.org/bd"))
        report = entry["report"]
        assert "://" not in report and "Disc Label:" not in report
        assert report.count("PLAYLIST REPORT:") == 1
        video = report.split("VIDEO:")[1].split("AUDIO:")[0]
        if key == "movie/346648":
            # BDInfo 0.5.8.7 labels the UK listing's HDR10 stream as HDR.
            assert "BDInfo:         0.5.8.7" in report
            assert "43711 kbps" in video and "/ HDR / BT.2020 /" in video
            video = video.replace("/ HDR / BT.2020 /", "/ HDR10 / BT.2020 /")
        base = re.search(
            r"HEVC Video\s+(\d+) kbps\s+2160p / ([\d.]+) fps.*HDR10", video
        )
        layers = re.findall(
            r"HEVC Video\s+(\d+) kbps\s+1080p / ([\d.]+) fps.*Dolby Vision", video
        )
        assert base and layers == [(str(entry["kbps"]), base[2])]
        if entry["kbps"] <= 2100:
            import bdinfo

            assert (
                bdinfo.verified_reports()[entry["bitstream"]["report_sha256"]]
                == entry["url"]
            )
        if "disc" in entry:
            assert entry["disc"].startswith("https://www.blu-ray.com/movies/")
            if key == "movie/701121":
                assert entry["url"] == alternates[key]
                assert entry["disc"].endswith("/351197/")
                assert entry["date"] == "2024-03-28"
                assert base[1] == "54398" and entry["kbps"] == 13632
                assert "00003.MPLS" in report and "00008.M2TS" in report
                for lang in ("German", "English"):
                    assert re.search(rf"DTS-HD Master Audio\s+{lang} .*7\.1 /", report)
                continue
            if key == "movie/76600":
                # Eagle Pictures lists the audio configuration but no video rate.
                assert "Italian" in report and "German" in report and "French" in report
                continue
            if key in {"movie/8689", "movie/1393326"}:
                # Retail pages omit the base bitrate. Require the disc sample instead.
                assert entry["bitstream"]["classification"] == "P7 FEL"
                assert (
                    "English" in report
                    if key == "movie/8689"
                    else "Indonesian" in report
                )
                continue
            rate = float(entry["base_mbps"]) * 1000
            # Retail listings may include the enhancement stream in the video total.
            assert (
                min(abs(rate - int(base[1]) - extra) for extra in (0, entry["kbps"]))
                <= 6
            )


def test_disc_leads_are_searchable_but_separate_from_confirmed_releases(tmp_path):
    from urllib.parse import parse_qs, urlsplit

    from bs4 import BeautifulSoup

    build_dashboard([release("Verified film", "2025")], output_dir=tmp_path)
    page = BeautifulSoup((tmp_path / "index.html").read_text(), "html.parser")
    exported = json.loads((tmp_path / "releases.json").read_text())
    assert json.loads(page.select_one("#release-data").string) == exported
    assert [r["movie_title"] for r in exported] == ["Verified film"]
    assert len(page.select("[data-card]")) == 1
    assert "1 confirmed" in page.select_one(".count").text
    expected = {
        "Caligula (1979) · The Ultimate Cut": ("355738", "9344256030413"),
        "Cold Storage (2026)": ("407005", "4020628653910"),
        "Divergent (2014)": ("291777", "8031179986552"),
        "Lone Survivor (2013)": ("318169", "3475001063403"),
        "Now You See Me (2013)": ("318177", "3475001063410"),
        "Princess Mononoke (1997)": ("410504", "WDUG-1196"),
    }
    leads = page.select("#unverified .disc-lead")
    assert [lead.h2.text for lead in leads] == list(expected)
    for lead in leads:
        title = lead.h2.text
        disc_id, identifier = expected[title]
        assert lead.strong.text == "Unverified"
        assert title.lower() in lead["data-search"]
        assert identifier.lower() in lead["data-search"]
        listing = lead.a["href"]
        assert listing.startswith("https://www.blu-ray.com/movies/")
        assert listing.endswith(f"/{disc_id}/")
        assert lead.select_one(".lead-report a")["href"].startswith("https://")
        link = urlsplit(lead.select_one(".submit-disc")["href"])
        assert (link.scheme, link.netloc, link.path) == (
            "https",
            "github.com",
            "/Appz4Fun/fel-dolby-vision-movies/issues/new",
        )
        form = parse_qs(link.query)
        assert title in form["title"][0]
        if identifier == "WDUG-1196":
            report = lead.select_one(".lead-report")
            assert report.a["href"].endswith("/docs/bitstreams/128.md")
            assert "Full remux" in report.text
            assert "191,878" in report.text and "11,938 kbps" in report.text
            assert "FEL" in report.text and "Reported playlist" not in report.text
            assert "Exact pressing unconfirmed" in lead.p.text
            assert "もののけ姫" in lead["data-search"]
            assert "EAN" not in lead.text and "EAN" not in form["body"][0]
            assert report.a["href"] in form["body"][0]
            assert "remux" in form["body"][0]
        for field in [
            identifier,
            listing,
            lead.p.text,
            "untouched",
            "BDInfo",
            "1080p",
            "playlist",
        ]:
            assert field in form["body"][0]


def test_no_unverified_panel_without_curated_leads():
    from dashboard import _render_disc_leads

    assert _render_disc_leads({"quarantined": {}}) == ""


def test_dashboard_shows_and_indexes_distinct_credits(tmp_path: Path):
    film = release("After Hours", "1985")
    film.film_studio = "Warner Bros."
    film.studio = "The Criterion Collection"
    film.production_company = "Double Play & Co."
    build_dashboard([film], output_dir=tmp_path)
    html = (tmp_path / "index.html").read_text()
    assert '["Studio", r => escapeHtml(r.film_studio' in html
    assert "<span>Studio</span>Warner Bros." in html
    assert "warner bros." in html
    assert '["Disc distributor", r => escapeHtml(r.studio' in html
    assert '["Production company", r => escapeHtml(r.production_company' in html
    assert "The Criterion Collection" in html
    assert "Double Play &amp; Co." in html
    assert "double play &amp; co." in html
    assert 'id="distributor"' in html
    assert 'data-product="fel-dv"' in html


def test_separate_cut_evidence_has_its_own_report_and_package():
    import re

    folder = Path(__file__).resolve().parents[1] / "data"
    records = json.loads((folder / "disc_evidence.json").read_text())
    sets = json.loads((folder / "retail/sets.json").read_text())
    rows = {
        f"{row['media_type']}/{row['tmdb_id']}": row
        for row in json.loads((folder / "releases.json").read_text())
    }
    for key, entry in records.items():
        for cut in entry.get("editions", []):
            package = sets[cut["disc"].rstrip("/").split("/")[-1]]
            assert cut["disc"] == package["url"] != rows[key]["bluray_url"]
            assert cut["date"] == package["listing_date"]
            assert cut["upc"] == package["identifiers"]["upc"]
            assert cut["url"].startswith("https://hdencode.org/bd")
            assert cut["comparison"].startswith("https://caps-a-holic.com/")
            report = cut["report"]
            assert report != entry.get("report") and "Disc Label:" not in report
            assert report.count("PLAYLIST REPORT:") == 1
            assert re.findall(
                r"HEVC Video +(\d+) kbps +1080p .*Dolby Vision", report
            ) == [str(cut["kbps"])]
            assert cut["kbps"] > 2100
