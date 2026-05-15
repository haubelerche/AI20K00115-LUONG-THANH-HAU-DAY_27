"""Unit tests for the PR comment body renderer — pure string building, no network."""

from common.schemas import PRAnalysis, ReviewComment
from exercises.exercise_3_escalation import _render_comment_body


def _analysis() -> PRAnalysis:
    return PRAnalysis(
        summary="Adds a task priority field.",
        confidence=0.65,
        confidence_reasoning="Small change.",
        comments=[
            ReviewComment(file="models.py", line=12, severity="suggestion",
                          body="Consider a default value."),
        ],
    )


def test_render_basic():
    body = _render_comment_body({"analysis": _analysis()})
    assert "Automated review (confidence 65%)" in body
    assert "Adds a task priority field." in body
    assert "[suggestion]" in body
    assert "`models.py:12`" in body


def test_render_includes_human_feedback():
    body = _render_comment_body({
        "analysis": _analysis(),
        "human_feedback": "Looks good, ship it.",
    })
    assert "Reviewer note: Looks good, ship it." in body


def test_render_includes_escalation_answers():
    body = _render_comment_body({
        "analysis": _analysis(),
        "escalation_answers": {"Why MD5?": "Legacy, will migrate."},
    })
    assert "Reviewer answered escalation questions" in body
    assert "Why MD5?" in body
    assert "Legacy, will migrate." in body
