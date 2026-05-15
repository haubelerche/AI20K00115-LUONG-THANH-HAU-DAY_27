"""Unit tests for the SQLite audit trail — write + replay round-trip, no network."""

import pytest

from common.schemas import AuditEntry


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    """Point the audit DB at a throwaway file for the duration of the test."""
    db_file = tmp_path / "test_audit.db"
    monkeypatch.setenv("HITL_DB_PATH", str(db_file))
    return str(db_file)


async def test_write_and_replay_round_trip(temp_db):
    from common.db import replay_events, write_audit_event

    thread_id = "thread-xyz"
    pr_url = "https://github.com/VinUni-AI20k/PR-Demo/pull/1"

    entries = [
        AuditEntry(agent_id="a", action="fetch_pr", confidence=0.0,
                   risk_level="med", decision="pending", execution_time_ms=5),
        AuditEntry(agent_id="a", action="analyze", confidence=0.65,
                   risk_level="med", decision="pending",
                   reason="one open question", execution_time_ms=900),
        AuditEntry(agent_id="a", action="route", confidence=0.65,
                   risk_level="med", decision="human_approval", execution_time_ms=2),
    ]
    for e in entries:
        await write_audit_event(thread_id=thread_id, pr_url=pr_url, entry=e)

    rows = await replay_events(thread_id)
    assert [r["action"] for r in rows] == ["fetch_pr", "analyze", "route"]
    assert rows[1]["confidence"] == pytest.approx(0.65)
    assert rows[2]["decision"] == "human_approval"
    assert rows[1]["reason"] == "one open question"


async def test_replay_unknown_thread_is_empty(temp_db):
    from common.db import replay_events

    assert await replay_events("does-not-exist") == []
