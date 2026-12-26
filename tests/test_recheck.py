import runpy
from pathlib import Path

import pytest

import ai_scrape as ai

audit = runpy.run_path("scripts/recheck.py")


def test_isolation_and_resume(monkeypatch, tmp_path):
    gates, rows = audit["prepare"]()
    assert (len(gates), len(rows)) == (344, 150)
    path = tmp_path / "votes.json"
    monkeypatch.setenv("OPENAI_API_KEY", "production")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "production")
    for name in ("AUDIT_OPENAI_API_KEY", "AUDIT_ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    replay = audit["replay"]
    with pytest.raises(SystemExit):
        replay(rows, path)
    monkeypatch.setenv("AUDIT_OPENAI_API_KEY", "audit-o")
    monkeypatch.setenv("AUDIT_ANTHROPIC_API_KEY", "audit-a")
    calls = []

    def vote(client, instructions, batch):
        assert client.settings.api_key == (
            "audit-a" if client.settings.anthropic else "audit-o"
        )
        calls.append(client.settings.model)
        if len(calls) == 2:
            raise ai.AIGlobalHTTPError(400)
        return {i: True for i in batch}

    monkeypatch.setattr(ai, "review_ids", vote)
    with pytest.raises(ai.AIGlobalHTTPError):
        replay(rows, path)
    assert len(calls) == 2
    assert replay(rows, path) == list(rows.values())
    assert len(calls) == 61
    assert replay(rows, path) == list(rows.values())
    assert len(calls) == 61
    workflow = Path(".github/workflows/ci.yml").read_text()
    assert "secrets.ANTHROPIC_API_KEY" not in workflow
    assert "secrets.OPENAI_API_KEY" not in workflow
