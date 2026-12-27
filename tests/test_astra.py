import json
from pathlib import Path

import httpx
import pytest

import ai_scrape
from compare import AIProviderConfigError, AIResponseFormatError, AISettings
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


def fable_response(text, stop="end_turn"):
    return httpx.Response(
        200,
        json={
            "type": "message",
            "role": "assistant",
            "stop_reason": stop,
            "content": [
                {"type": "thinking", "thinking": "ignore this"},
                {"type": "text", "text": text},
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


def test_only_surviving_rows_reach_each_reviewer(api, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("FEL_VERIFY_ASTRA", "true")
    page = (
        "Nobody (2021) Profile 7 FEL\nOther Film (2021) Profile 7 FEL\n"
        "Reject (2021) Profile 7 FEL corrected to MEL\n"
        "Low (2021) Profile 7 FEL EL 1900 kbps\n"
        "Third Film (2021) Profile 7 FEL\nFourth Film (2021) Profile 7 FEL"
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
        {**item("Low"), "evidence": page.splitlines()[3]},
        item("Third Film"),
        item("Fourth Film"),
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
    mock_api(
        monkeypatch,
        api,
        opus,
        response('{"1":false,"0":true,"2":true,"3":true}'),
        fable_response('{"0":true,"1":false,"2":true}'),
        response('{"0":true,"1":false}'),
    )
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
    first, second, third, final = api
    assert json.loads(first.content)["model"] == "claude-opus-5-6"
    assert "effort" not in json.loads(first.content)["output_config"]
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
    assert json.loads(payload["input"]) == {
        "0": items[0],
        "1": items[2],
        "2": items[5],
        "3": items[6],
    }
    fmt = payload["text"]["format"]
    assert fmt["strict"] is True and fmt["type"] == "json_schema"
    assert fmt["schema"]["required"] == ["0", "1", "2", "3"]
    assert fmt["schema"]["additionalProperties"] is False
    assert str(third.url) == "https://api.anthropic.com/v1/messages"
    assert third.headers["x-api-key"] == "opus-key"
    assert "authorization" not in third.headers
    fable = json.loads(third.content)
    assert fable["model"] == "claude-fable-5-2"
    assert fable["output_config"]["effort"] == "xhigh"
    schema = fable["output_config"]["format"]
    assert schema["type"] == "json_schema"
    assert schema["schema"]["required"] == ["0", "1", "2"]
    assert schema["schema"]["additionalProperties"] is False
    (message,) = fable["messages"]
    assert json.loads(message["content"]) == {
        "0": items[0],
        "1": items[5],
        "2": items[6],
    }
    assert final.url == second.url
    assert final.headers["authorization"] == "Bearer astra-key"
    assert "x-api-key" not in final.headers
    last = json.loads(final.content)
    assert last["model"] == "gpt-6.3-astra"
    assert last["reasoning"] == {"effort": "xhigh"}
    assert last["store"] is False
    assert json.loads(last["input"]) == {"0": items[0], "1": items[6]}
    assert last["text"]["format"]["schema"]["required"] == ["0", "1"]
    prompts = {payload["instructions"], fable["system"], last["instructions"]}
    assert len(prompts) == 3
    assert all("2.1 Mbps" in prompt and "Profile 7" in prompt for prompt in prompts)
    assert [row.movie_title for row in published] == ["Nobody"]
    assert published[0].fel_evidence == release("Nobody").fel_evidence
    log = capsys.readouterr().out
    assert "Astra validation: candidates=4 approved=3 rejected=1" in log
    assert "Fable validation: candidates=3 approved=2 rejected=1" in log
    assert "Final Astra validation: candidates=2 approved=1 rejected=1" in log


def test_no_candidates_no_key_or_request(api, monkeypatch):
    mock_api(monkeypatch, api)
    monkeypatch.setenv("OPENAI_API_KEY", " ")
    opus = AISettings.from_env()
    assert ai_scrape.review_opus_releases([], opus) == []
    with pytest.raises(AIProviderConfigError, match="OPENAI_API_KEY"):
        ai_scrape.review_opus_releases([release("Nobody")], opus)
    assert not api


def test_retry_only_failed_batch(api, monkeypatch):
    monkeypatch.setattr(ai_scrape, "REVIEW_BATCH_SIZE", 2)
    mock_api(
        monkeypatch,
        api,
        response('{"0":true,"1":false}'),
        httpx.Response(429),
        response('{"0":true}'),
        httpx.Response(529),
        fable_response('{"0":true,"1":true}'),
        response('{"0":true,"1":true}'),
    )
    rows = [release(title) for title in ("Nobody", "Other Film", "Last Film")]
    result = ai_scrape.review_opus_releases(rows, AISettings.from_env())
    assert result[0] is rows[0] and result[1] is rows[2]
    assert len(api) == 6 and api[1].content == api[2].content
    assert api[3].content == api[4].content


@pytest.mark.parametrize("reject_at", [1, 2, 3])
def test_no_calls_after_last_candidate_is_rejected(api, monkeypatch, reject_at):
    replies = [
        build(json.dumps({"0": stage != reject_at}))
        for stage, build in enumerate((response, fable_response, response), start=1)
    ]
    mock_api(monkeypatch, api, *replies)
    assert (
        ai_scrape.review_opus_releases([release("Nobody")], AISettings.from_env()) == []
    )
    assert len(api) == reject_at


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
        ai_scrape.review_opus_releases([release("Nobody")], AISettings.from_env())
    assert len(api) == 1


@pytest.mark.parametrize(
    "key,replies,diagnostic",
    [
        ("", [], "OPENAI_API_KEY"),
        ("astra-key", [httpx.Response(401, text="private response")], "status=401"),
        (
            "astra-key",
            [response('{"0":true}'), httpx.Response(403, text="private response")],
            "status=403",
        ),
        (
            "astra-key",
            [response('{"0":true}'), fable_response('{"0":true}', "max_tokens")],
            "AIResponseFormatError",
        ),
        (
            "astra-key",
            [response('{"0":true}'), fable_response('{"0":true,"0":true}')],
            "AIResponseFormatError",
        ),
        (
            "astra-key",
            [
                response('{"0":true}'),
                fable_response('{"0":true}'),
                response('{"0":true}', "incomplete"),
            ],
            "AIResponseFormatError",
        ),
    ],
)
def test_validation_failure_stops_before_publish(
    api, monkeypatch, tmp_path, capsys, key, replies, diagnostic
):
    monkeypatch.setenv("OPENAI_API_KEY", key)
    mock_api(monkeypatch, api, *replies)
    monkeypatch.setattr(ai_scrape, "ai_discover_sources", lambda *_: [])
    monkeypatch.setattr(ai_scrape, "ai_scrape_releases", lambda *_: [release("Nobody")])
    monkeypatch.setattr(
        ai_scrape, "_publish_ai_releases", lambda *_: pytest.fail("published")
    )
    source = tmp_path / "sources.txt"
    source.write_text("")
    assert ai_scrape.run_ai_scrape(source, tmp_path, tmp_path / "cache") == 1
    output = capsys.readouterr().out
    assert diagnostic in output and len(api) == len(replies)
    assert (
        "private response" not in output
        and "astra-key" not in output
        and "opus-key" not in output
    )


@pytest.mark.parametrize(
    "verify,fail_at,expected_calls",
    [
        ("true", None, 3),
        ("true", 1, 1),
        ("true", 2, 2),
        ("true", 3, 3),
        ("false", None, 0),
    ],
)
def test_empty_shortlist_live_check_never_publishes_examples(
    api, monkeypatch, tmp_path, capsys, verify, fail_at, expected_calls
):
    monkeypatch.setenv("FEL_VERIFY_ASTRA", verify)
    replies = [
        build(json.dumps({"0": True, "1": stage == fail_at}))
        for stage, build in enumerate((response, fable_response, response), start=1)
    ]
    mock_api(monkeypatch, api, *replies)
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
    assert ai_scrape.run_ai_scrape(source, tmp_path, tmp_path / "cache") == int(
        fail_at is not None
    )
    assert published == ([] if fail_at else [[]])
    assert len(api) == expected_calls
    assert capsys.readouterr().out.count("live check passed") == expected_calls - int(
        fail_at is not None
    )
    for request in api:
        assert b"Example One" in request.content and b"Example Two" in request.content


def test_manual_check_after_real_veto_cannot_revive_a_candidate(api, monkeypatch):
    mock_api(
        monkeypatch,
        api,
        response('{"0":true}'),
        fable_response('{"0":false}'),
        response('{"0":true,"1":false}'),
    )
    assert (
        ai_scrape.review_opus_releases(
            [release("Nobody")], AISettings.from_env(), verify=True
        )
        == []
    )
    assert len(api) == 3
    assert b"Nobody" not in api[-1].content
    assert b"Example One" in api[-1].content and b"Example Two" in api[-1].content


def test_openai_key_scoped_to_ai_step():
    workflow = Path(".github/workflows/pages.yml").read_text()
    step = workflow.split("- name: Run AI discovery and scraping")[1].split("- name:")[
        0
    ]
    assert "FEL_AI_PROVIDER: anthropic" in step
    assert "inputs.verify_astra" in step
    assert "OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}" in step
    assert workflow.count("secrets.OPENAI_API_KEY") == 1
