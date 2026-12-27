import html
import json
from pathlib import Path
from unittest.mock import MagicMock, Mock

import reddit_review
import main
import reddit_source as reddit

URL = "https://old.reddit.com/r/CoreElecOS/comments/1j3lgw2/list_of_dolby_vision_p7fel_films/"
BODY = "<ol><li>Is This Thing On? [2025]</li><li>1917 [2019]</li></ol>"
OLD = f'<div data-fullname="t3_1j3lgw2"><div class="usertext-body">{BODY}</div></div>'
MODERN = (
    f'<shreddit-post id="t3_1j3lgw2"><div slot="text-body">{BODY}</div></shreddit-post>'
)


def test_ordered_post(monkeypatch):
    monkeypatch.setattr(reddit, "MIN_FILMS", 2)
    f = Mock()
    f.fetch.return_value.text = (
        OLD + '<div class="usertext-body"><ol><li>Extra [2026]</li></ol></div>'
    )
    rows = reddit.fetch_master_list(f)
    assert [(r.movie_title, r.release_date) for r in rows] == [
        ("Is This Thing On?", "2025"),
        ("1917", "2019"),
    ]
    assert all(r.source_url == URL for r in rows)
    assert f.fetch.call_count == 1


def test_fallback(monkeypatch):
    monkeypatch.setattr(reddit, "MIN_FILMS", 2)
    f = Mock()
    f.fetch.side_effect = [RuntimeError("secret"), Mock(text=MODERN)]
    assert len(reddit.fetch_master_list(f)) == 2
    post = {"id": "1j3lgw2", "selftext_html": html.escape(BODY)}
    payload = json.dumps([{"data": {"children": [{"data": post}]}}])
    f.fetch.side_effect = [
        Mock(text="Welcome to Reddit"),
        Mock(text=MODERN.replace("1917", "MEL")),
        Mock(text=payload),
    ]
    assert len(reddit.fetch_master_list(f)) == 2


def test_reject_partial_wrong_post_and_duplicates(monkeypatch, capsys):
    f = Mock()
    f.fetch.return_value.text = OLD
    assert not reddit.fetch_master_list(f)
    monkeypatch.setattr(reddit, "MIN_FILMS", 2)
    f.fetch.side_effect = [
        Mock(text=OLD.replace("1917 [2019]", "Is This Thing On? [2025]")),
        Mock(text=MODERN.replace("1917 [2019]", "invalid")),
        Mock(text='[{"data":{"children":[{"data":{"id":"other"}}]}}]'),
    ]
    assert not reddit.fetch_master_list(f)
    f.fetch.side_effect = [RuntimeError("secret")] * 3
    assert not reddit.fetch_master_list(f)
    assert "secret" not in capsys.readouterr().out


def test_refresh_requires_master_before_publish(tmp_path, monkeypatch):
    monkeypatch.setenv("FEL_REQUIRE_REDDIT", "1")
    path = tmp_path / "sources_needs_evidence.txt"
    path.write_text("")
    trusted = tmp_path / "sources_always_fel.txt"
    trusted.write_text("https://example.com/")

    monkeypatch.setattr(main, "_search_for_sources", lambda _: 0)
    candidates = tmp_path / "leads.json"
    monkeypatch.setenv("FEL_REDDIT_CANDIDATES", str(candidates))

    def run():
        return main.main(
            [
                "run",
                "--sources",
                str(path),
                "--output-dir",
                str(tmp_path),
                "--cache-dir",
                str(tmp_path / "cache"),
            ]
        )

    assert run() == 1
    trusted.write_text(URL)
    monkeypatch.setattr(main.fetcher.Fetcher, "fetch", lambda *a: Mock(text=OLD))
    assert run() == 1
    assert not (tmp_path / "data/releases.json").exists()
    monkeypatch.setattr(reddit, "MIN_FILMS", 2)
    monkeypatch.setattr(main, "_enrich_if_possible", lambda rows: None)
    publish = Mock(return_value=[])
    monkeypatch.setattr(main.artifacts, "publish_outputs", publish)
    assert run() == 0
    assert publish.call_args.args[0] == []
    assert len(json.loads(candidates.read_text())) == 2
    monkeypatch.delenv("FEL_REDDIT_CANDIDATES")
    assert run() == 0


def test_daily_gate():
    workflow = Path(".github/workflows/pages.yml").read_text()
    step = workflow.split("- name: Run scraper\n")[1].split("- name: Run AI")[0]
    assert 'FEL_REQUIRE_REDDIT: "1"' in step
    assert "--cache-dir" in step
    assert "continue-on-error" not in step


def test_floor_and_malformed_json(monkeypatch, capsys):
    monkeypatch.setattr(reddit, "MIN_FILMS", 2)
    monkeypatch.setenv("FEL_REDDIT_MINIMUM", "3")
    f = Mock()
    f.fetch.side_effect = [Mock(text=OLD), Mock(text=""), Mock(text="{")]
    assert not reddit.fetch_master_list(f)
    assert "minimum=3" in capsys.readouterr().out
    monkeypatch.setenv("FEL_REDDIT_MINIMUM", "1")
    f.fetch.return_value.text = OLD.replace("<li>1917 [2019]</li>", "")
    f.fetch.side_effect = None
    assert not reddit.fetch_master_list(f)


def test_discovery_only_and_holds(tmp_path, monkeypatch):
    def row(title, year="2001", identity="", media="movie"):
        return dict(
            movie_title=title, release_date=year, tmdb_id=identity, media_type=media
        )

    leads = [
        row("Interstellar", "2014"),
        row("Krull", "1983"),
        row("First AKA Other"),
        row("First", "1990"),
        row("Second"),
        row("Third"),
        row("Unknown"),
    ]
    base = [
        row("Other", identity="1"),
        row("Second", identity="2", media="tv"),
        row("Third", identity="3"),
        row("Third", identity="4"),
        row("Unknown"),
    ]
    final = base + [row("Second", identity="2")]
    files = [tmp_path / name for name in ("leads", "base", "final", "report")]
    for file, rows in zip(files, [leads, base, final]):
        file.write_text(json.dumps(rows))
    reddit_review.compare(*files)
    assert [r["result"] for r in json.loads(files[-1].read_text())] == [
        "withheld",
        "withheld",
        "existing",
        "needs_evidence",
        "eligible",
        "ambiguous",
        "ambiguous",
    ]
    src = tmp_path / "sources_needs_evidence.txt"
    src.write_text("")
    (tmp_path / "sources_always_fel.txt").write_text(URL)
    monkeypatch.setattr(reddit, "MIN_FILMS", 2)
    monkeypatch.setenv("FEL_REQUIRE_REDDIT", "1")
    monkeypatch.setattr(
        main.fetcher.Fetcher,
        "fetch",
        lambda *a: Mock(text=OLD.replace("1917 [2019]", "Interstellar [2014]")),
    )
    monkeypatch.setattr(main, "_enrich_if_possible", lambda rows: None)
    assert main._scrape_for_titles(src, tmp_path, tmp_path / "cache", 1) == 0
    assert json.loads((tmp_path / "data/releases.json").read_text()) == []


def test_rendered_master(monkeypatch, capsys):
    monkeypatch.setattr(reddit, "MIN_FILMS", 2)
    monkeypatch.setenv("FEL_CRW_SOCKET", "private")
    sock = MagicMock()
    monkeypatch.setattr(reddit.socket, "socket", sock)
    stream = sock.return_value.__enter__.return_value.makefile.return_value.__enter__.return_value
    data = dict(
        rawHtml=MODERN,
        metadata=dict(
            sourceURL=URL.replace("old.", "www."),
            statusCode=200,
            renderedWith="lightpanda",
        ),
    )

    def render(**changes):
        stream.read.return_value = json.dumps(
            dict(success=True, data=data | changes)
        ).encode()

    render()
    client = Mock()
    assert len(reddit.fetch_master_list(client)) == 2
    client.fetch.assert_not_called()
    client.fetch.return_value.text = ""
    for changes in (
        dict(rawHtml=MODERN.replace("1j3lgw2", "other")),
        dict(rawHtml=""),
        dict(metadata={}),
        dict(metadata=data["metadata"] | dict(renderedWith="http")),
        dict(metadata=data["metadata"] | dict(sourceURL="other")),
        dict(rawHtml=MODERN.replace("1917", "MEL")),
    ):
        render(**changes)
        assert not reddit.fetch_master_list(client, crw_only=True)
    for payload in (b"{", b"null", b"x" * (8 * 1024 * 1024 + 1)):
        stream.read.return_value = payload
        assert not reddit.fetch_master_list(client, crw_only=True)
    sock.side_effect = OSError("private")
    client.fetch.return_value.text = OLD
    assert len(reddit.fetch_master_list(client)) == 2
    monkeypatch.delenv("FEL_CRW_SOCKET")
    assert not reddit.fetch_master_list(client, crw_only=True)
    assert "private" not in capsys.readouterr().out


def test_render_diagnostic_isolated():
    workflow = Path(".github/workflows/pages.yml").read_text()
    assert (
        "FEL_CRW_SOCKET:"
        in workflow.split("- name: Run scraper\n")[1].split("- name: Run AI")[0]
    )
    assert "if: github.ref == 'refs/heads/main' && !inputs.verify_reddit" in workflow
    diagnostic = workflow.split("  verify-reddit:\n")[1]
    for required in (
        "contents: read",
        "persist-credentials: false",
        "crw_only=True",
        "reddit-scraper",
        "if: inputs.verify_reddit",
    ):
        assert required in diagnostic
    assert "ai-scrape" not in diagnostic and "API_KEY" not in diagnostic


def test_reply_leads(monkeypatch):
    monkeypatch.setattr(reddit, "MIN_FILMS", 2)
    pair = "Fjord (2026), Miami Vice (2006)"
    block = f"<p>{pair}<br>1917 (2019)</p><p>Where do you see Ferrari [2023]</p><blockquote><p>Quoted (2020)</p></blockquote>"
    for page in [
        OLD + f'<div class="comment"><div class="usertext-body">{block}</div></div>',
        MODERN
        + f'<shreddit-comment><div slot="comment">{block}</div></shreddit-comment>',
    ]:
        f = Mock()
        f.fetch.return_value.text = page
        result = main._scrape_source(main._SourceJob(URL, "always-fel"), f)
        assert len(result.releases) == 2
        assert [(r.movie_title, r.release_date) for r in result.replies] == [
            ("Fjord", "2026"),
            ("Miami Vice", "2006"),
        ]
    child = {"kind": "t1", "data": {"link_id": "t3_1j3lgw2", "body": pair}}
    assert reddit._comments(
        json.dumps([{}, {"data": {"children": [child, {"kind": "more", "data": {}}]}}]),
        "json",
    ) == [pair]
    monkeypatch.setattr(reddit, "MIN_FILMS", 3)
    replies = []
    assert not reddit.fetch_master_list(f, replies=replies)
    assert not replies


def test_priority(tmp_path, monkeypatch):
    import reddit_search as search
    from test_bdinfo import SOURCE

    link = "https://hdencode.org/bdexample-1998-uhd/"

    def page(text):
        return Mock(text=text, error=None)

    hit = page(f'<a href="{link}">disc</a>')
    client = MagicMock()
    client.__enter__.return_value = client
    monkeypatch.setattr(search, "Fetcher", lambda **kw: client)
    client.fetch.side_effect = [hit, page(SOURCE), page("empty")]
    leads, catalog, out, priority = [
        tmp_path / n for n in ("leads", "catalog", "out", "priority")
    ]
    leads.write_text(
        json.dumps(
            [
                dict(movie_title=t, release_date=y, origin=o)
                for t, y, o in [
                    ("Interstellar", "2014", "reply"),
                    ("Other", "2000", "post"),
                    ("Example", "1998", "reply"),
                ]
            ]
        )
    )
    catalog.write_text("[]")
    search.prioritize(leads, catalog, out, priority, tmp_path)
    assert json.loads(priority.read_text()) == [link]
    assert [r.get("lookup") for r in json.loads(out.read_text())] == [
        None,
        "no_disc",
        "review",
    ]
    client.fetch.side_effect = [
        Mock(error="failed"),
        hit,
        Mock(error="failed"),
        hit,
        page("not a report"),
    ]
    for why in ("search_failed", "fetch_failed", "unverified"):
        assert search.lookup(client, "Example", "1998") == (why, [])


def test_inverted_disc_title_requires_full_second_label():
    import bdinfo

    assert bdinfo._bound(
        "The Invite",
        "2026",
        ["Invite, The", "The.Invite.2026.COMPLETE.UHD.BLURAY-B0MBARDiERS"],
    )
    for other in ("Invite, The", "Invite", "The Invite 2", "The Invite 1998"):
        assert not bdinfo._bound("The Invite", "2026", ["Invite, The", other])
