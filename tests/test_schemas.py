"""Unit tests for common/schemas.py — risk mapping + model validation."""

import pytest
from pydantic import ValidationError

from common.schemas import (
    AUTO_APPROVE_THRESHOLD,
    ESCALATE_THRESHOLD,
    AuditEntry,
    PRAnalysis,
    risk_level_for,
)


@pytest.mark.parametrize(
    "confidence, expected",
    [
        (0.95, "low"),
        (AUTO_APPROVE_THRESHOLD, "low"),       # boundary: >= 0.73 → low
        (0.70, "med"),
        (ESCALATE_THRESHOLD, "med"),           # boundary: 0.58 is NOT < 0.58 → med
        (0.40, "high"),
        (0.0, "high"),
    ],
)
def test_risk_level_for(confidence, expected):
    assert risk_level_for(confidence) == expected


def test_pranalysis_valid():
    a = PRAnalysis(
        summary="Adds a field.",
        confidence=0.65,
        confidence_reasoning="Small change, one open question.",
    )
    assert a.confidence == 0.65
    assert a.comments == []
    assert a.escalation_questions == []


@pytest.mark.parametrize("bad", [-0.1, 1.5])
def test_pranalysis_confidence_out_of_range(bad):
    with pytest.raises(ValidationError):
        PRAnalysis(summary="x", confidence=bad, confidence_reasoning="y")


def test_audit_entry_defaults():
    e = AuditEntry(
        agent_id="pr-review-agent@v0.1",
        action="route",
        confidence=0.8,
        risk_level="low",
        decision="auto",
        execution_time_ms=12,
    )
    assert e.reviewer_id is None
    assert e.timestamp.tzinfo is not None  # UTC-aware
