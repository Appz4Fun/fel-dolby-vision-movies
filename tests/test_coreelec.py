import html
import json
from pathlib import Path
from unittest.mock import Mock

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

    def run():
        return main._scrape_for_titles(path, tmp_path, tmp_path / "cache", 1)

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
    assert len(publish.call_args.args[0]) == 2


def test_daily_gate():
    workflow = Path(".github/workflows/pages.yml").read_text()
    step = workflow.split("- name: Run scraper\n")[1].split("- name: Run AI")[0]
    assert 'FEL_REQUIRE_REDDIT: "1"' in step
    assert "--cache-dir" in step
    assert "continue-on-error" not in step
