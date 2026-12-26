import json
from pathlib import Path

import httpx
import pytest

import ai_scrape
from compare import AIProviderConfigError, AIResponseFormatError
from models import FelEvidence, FelRelease


def release(title):
    return FelRelease(
        title,
        FelEvidence(
            "https://forum.test/private",
            f"{title} (2021) Profile 7 FEL",
            "ai-extracted",
        ),
        release_date="2021",
        source_label="codex-ai",
    )


def response(text, status="completed"):
    return httpx.Response(
        200,
        json={
            "status": status,
            "output": [
                {"type": "reasoning"},
                {
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [{"type": "output_text", "text": text}],
                },
            ],
        },
    )


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("FEL_AI_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "opus-key")
    monkeypatch.setenv("OPENAI_API_KEY", " astra-key ")
    monkeypatch.setenv("CODEX_API_KEY", "legacy")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://legacy.example.test")
    monkeypatch.setenv("OPENAI_MODEL", "legacy")
    monkeypatch.setenv("OPENAI_REASONING_EFFORT", "low")
    monkeypatch.setattr(ai_scrape.time, "sleep", lambda _: None)
    return []


def mock_api(monkeypatch, requests, *responses):
    replies = iter(responses)

    def respond(request):
        requests.append(request)
        return next(replies)

    client = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: client(transport=httpx.MockTransport(respond), **kw),
    )


def test_only_grounded_deduplicated_opus_rows_reach_astra(api, monkeypatch, tmp_path):
    monkeypatch.setenv("FEL_VERIFY_ASTRA", "true")
    page = (
        "Nobody (2021) Profile 7 FEL\nOther Film (2021) Profile 7 FEL\n"
        "Reject (2021) Profile 7 FEL corrected to MEL\n"
        "Low (2021) Profile 7 FEL EL 1900 kbps"
    )

    def item(title):
        return {
            "title": title,
            "year": "2021",
            "evidence": f"{title} (2021) Profile 7 FEL",
        }

    items = [
        item("Nobody"),
        item("Nobody"),
        item("Other Film"),
        item("Reject"),
        {**item("Low"), "evidence": page.splitlines()[-1]},
    ]
    opus = httpx.Response(
        200,
        json={
            "type": "message",
            "role": "assistant",
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": json.dumps({"items": items})}],
        },
    )
    mock_api(monkeypatch, api, opus, response('{"1":false,"0":true}'))
    monkeypatch.setattr(ai_scrape, "ai_discover_sources", lambda *_: [])
    monkeypatch.setattr(
        ai_scrape,
        "ai_scrape_releases",
        lambda urls, cache, client: ai_scrape.ai_extract_releases(
            client, [(urls[0], page)]
        ),
    )
    published = []
    monkeypatch.setattr(
        ai_scrape,
        "_publish_ai_releases",
        lambda rows, *_: published.extend(rows) or rows,
    )
    source = tmp_path / "sources.txt"
    source.write_text("https://forum.test/private\n")
    (tmp_path / "data").mkdir()
    (tmp_path / "data/releases.json").write_text(
        json.dumps([release("Catalog").to_dict()])
    )
    assert ai_scrape.run_ai_scrape(source, tmp_path, tmp_path / "cache") == 0
    first, second = api
    assert (
        first.headers["x-api-key"] == "opus-key"
        and "authorization" not in first.headers
    )
    assert (
        second.method == "POST"
        and str(second.url) == "https://api.openai.com/v1/responses"
    )
    assert (
        second.headers["authorization"] == "Bearer astra-key"
        and "x-api-key" not in second.headers
    )
    payload = json.loads(second.content)
    assert payload["model"] == "gpt-6.3-astra"
    assert payload["reasoning"] == {"effort": "high"}
    assert payload["store"] is False
    assert json.loads(payload["input"]) == {"0": items[0], "1": items[2]}
    fmt = payload["text"]["format"]
    assert fmt["strict"] is True and fmt["type"] == "json_schema"
    assert fmt["schema"]["required"] == ["0", "1"]
    assert fmt["schema"]["additionalProperties"] is False
    assert [row.movie_title for row in published] == ["Nobody"]
    assert published[0].fel_evidence == release("Nobody").fel_evidence


def test_no_candidates_no_key_or_request(api, monkeypatch):
    mock_api(monkeypatch, api)
    monkeypatch.setenv("OPENAI_API_KEY", " ")
    assert ai_scrape.validate_with_astra([]) == []
    with pytest.raises(AIProviderConfigError, match="OPENAI_API_KEY"):
        ai_scrape.validate_with_astra([release("Nobody")])
    assert not api


def test_retry_only_failed_batch(api, monkeypatch):
    monkeypatch.setattr(ai_scrape, "ASTRA_BATCH_SIZE", 2)
    mock_api(
        monkeypatch,
        api,
        response('{"0":true,"1":false}'),
        httpx.Response(429),
        response('{"0":true}'),
    )
    rows = [release(title) for title in ("Nobody", "Other Film", "Last Film")]
    result = ai_scrape.validate_with_astra(rows)
    assert result[0] is rows[0] and result[1] is rows[2]
    assert len(api) == 3 and api[1].content == api[2].content


@pytest.mark.parametrize(
    "reply",
    [
        response('{"0":true}', "incomplete"),
        response('{"0":true,"0":false}'),
        response("{}"),
        response('{"0":1}'),
        response('{"0":true,"1":true}'),
        response("invalid"),
        response("[]"),
        httpx.Response(200, text="invalid"),
        httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "status": "completed",
                        "content": [{"type": "refusal"}],
                    }
                ],
            },
        ),
    ],
)
def test_invalid_decisions_never_approve(api, monkeypatch, reply):
    mock_api(monkeypatch, api, reply)
    with pytest.raises(AIResponseFormatError):
        ai_scrape.validate_with_astra([release("Nobody")])
    assert len(api) == 1


@pytest.mark.parametrize("key", ["", "astra-key"])
def test_validation_failure_stops_before_publish(
    api, monkeypatch, tmp_path, capsys, key
):
    monkeypatch.setenv("OPENAI_API_KEY", key)
    mock_api(monkeypatch, api, httpx.Response(401, text="private response"))
    monkeypatch.setattr(ai_scrape, "ai_discover_sources", lambda *_: [])
    monkeypatch.setattr(ai_scrape, "ai_scrape_releases", lambda *_: [release("Nobody")])
    monkeypatch.setattr(
        ai_scrape, "_publish_ai_releases", lambda *_: pytest.fail("published")
    )
    source = tmp_path / "sources.txt"
    source.write_text("")
    assert ai_scrape.run_ai_scrape(source, tmp_path, tmp_path / "cache") == 1
    output = capsys.readouterr().out
    assert ("status=401" if key else "OPENAI_API_KEY") in output
    assert "private response" not in output and "astra-key" not in output


@pytest.mark.parametrize(
    "verify,approved,expected",
    [("true", True, 0), ("true", False, 1), ("false", True, 0)],
)
def test_empty_shortlist_live_check_never_publishes_examples(
    api, monkeypatch, tmp_path, capsys, verify, approved, expected
):
    monkeypatch.setenv("FEL_VERIFY_ASTRA", verify)
    mock_api(monkeypatch, api, response(json.dumps({"0": approved, "1": False})))
    monkeypatch.setattr(ai_scrape, "ai_discover_sources", lambda *_: [])
    monkeypatch.setattr(ai_scrape, "ai_scrape_releases", lambda *_: [])
    published = []
    monkeypatch.setattr(
        ai_scrape,
        "_publish_ai_releases",
        lambda rows, *_: published.append(rows) or rows,
    )
    source = tmp_path / "sources.txt"
    source.write_text("")
    assert ai_scrape.run_ai_scrape(source, tmp_path, tmp_path / "cache") == expected
    assert published == ([] if expected else [[]])
    assert len(api) == int(verify == "true")
    assert ("Astra live check passed" in capsys.readouterr().out) == (
        verify == "true" and approved
    )


def test_openai_key_scoped_to_ai_step():
    workflow = Path(".github/workflows/pages.yml").read_text()
    step = workflow.split("- name: Run AI discovery and scraping")[1].split("- name:")[
        0
    ]
    assert "FEL_AI_PROVIDER: anthropic" in step
    assert "inputs.verify_astra" in step
    assert "OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}" in step
    assert workflow.count("secrets.OPENAI_API_KEY") == 1
