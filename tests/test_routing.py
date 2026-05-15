"""Unit tests for confidence routing — node_route is a pure function (no network)."""

import pytest

from common.schemas import PRAnalysis
from exercises.exercise_2_hitl import node_route


def _state(confidence: float) -> dict:
    return {
        "analysis": PRAnalysis(
            summary="test",
            confidence=confidence,
            confidence_reasoning="test",
        )
    }


@pytest.mark.parametrize(
    "confidence, expected",
    [
        (0.95, "auto_approve"),
        (0.73, "auto_approve"),   # boundary >= AUTO_APPROVE_THRESHOLD
        (0.65, "human_approval"),
        (0.58, "human_approval"), # boundary: 0.58 not < ESCALATE_THRESHOLD
        (0.50, "escalate"),
        (0.10, "escalate"),
    ],
)
def test_node_route(confidence, expected):
    assert node_route(_state(confidence))["decision"] == expected
