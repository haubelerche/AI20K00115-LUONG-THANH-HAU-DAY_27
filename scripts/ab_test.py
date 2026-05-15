"""A/B test: full-auto mode vs HITL mode across 20 PR review scenarios.

Design
------
- 20 test cases = 10 runs × PR#1 (medium-risk) + 10 runs × PR#2 (high-risk).
- Each case: LLM analyzes the PR once, then we branch the SAME analysis into
  two modes so the comparison is fair.
    Full-auto : commit immediately at initial confidence (no human loop).
    HITL      : simulate an expert human reviewer —
                  approval_request → auto-approve (confidence unchanged),
                  escalation       → pre-written expert answers → synthesize
                                     (confidence should rise).
- No real comments are posted during the test.

Metrics
-------
  task_success_rate  % of reviews with final confidence ≥ SUCCESS_THRESHOLD
  avg_confidence     Mean final confidence
  std_confidence     Standard deviation of final confidence
  intervention_rate  % of cases where a human was (or would be) involved
  trust_score        % of cases where output was validated by a human OR the
                     LLM was already high-confidence enough to auto-approve

Usage
-----
    uv run python scripts/ab_test.py [--runs 10] [--out ab_results.json]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from dataclasses import asdict, dataclass

from dotenv import load_dotenv

from common.github import fetch_pr
from common.llm import get_llm
from common.schemas import (
    ANALYZE_SYSTEM_PROMPT,
    AUTO_APPROVE_THRESHOLD,
    ESCALATE_THRESHOLD,
    PRAnalysis,
)

load_dotenv()

# ─── Config ──────────────────────────────────────────────────────────────────
PR1_URL = "https://github.com/VinUni-AI20k/PR-Demo/pull/1"
PR2_URL = "https://github.com/VinUni-AI20k/PR-Demo/pull/2"
SUCCESS_THRESHOLD = 0.65  # min confidence for a "successful" review

# Expert answers simulating a knowledgeable reviewer responding to PR#2's
# security escalation questions.
PR2_EXPERT_ANSWERS = [
    "MD5 is cryptographically broken — replace with bcrypt or argon2 before shipping.",
    "The f-string SQL in Storage.add is a SQL injection risk; use parameterized queries.",
    "Token stored as plaintext is insecure; use OS keyring or an encrypted vault.",
    "user_id hard-coded to 1 needs real session management and an auth middleware.",
]


# ─── Data ────────────────────────────────────────────────────────────────────
@dataclass
class CaseResult:
    run_id: int
    pr: str                 # "PR#1" or "PR#2"
    mode: str               # "full_auto" | "hitl"
    route: str              # "auto_approve" | "human_approval" | "escalate"
    initial_confidence: float
    final_confidence: float
    human_intervened: bool
    success: bool           # final_confidence >= SUCCESS_THRESHOLD


# ─── LLM helpers ─────────────────────────────────────────────────────────────
async def analyze(title: str, diff: str) -> PRAnalysis:
    llm = get_llm().with_structured_output(PRAnalysis)
    return await llm.ainvoke([
        {"role": "system", "content": ANALYZE_SYSTEM_PROMPT},
        {"role": "user", "content": f"Title: {title}\nDiff:\n{diff}"},
    ])


async def synthesize(title: str, diff: str, analysis: PRAnalysis,
                     answers: list[str]) -> PRAnalysis:
    """Re-run LLM with human Q&A answers to produce a refined review."""
    questions = analysis.escalation_questions or [
        "Any security concerns?", "SQL injection risks?",
        "Token storage security?", "Missing tests?",
    ]
    qa = "\n".join(
        f"Q: {q}\nA: {a}" for q, a in zip(questions, answers)
    )
    llm = get_llm().with_structured_output(PRAnalysis)
    return await llm.ainvoke([
        {"role": "system", "content": (
            "You are a senior code reviewer refining an earlier low-confidence review "
            "using expert answers from a human reviewer. Raise confidence proportionally "
            "to how well the answers address the original concerns."
        )},
        {"role": "user", "content": (
            f"Title: {title}\nDiff:\n{diff}\n\n"
            f"Initial summary: {analysis.summary}\n"
            f"Initial confidence: {analysis.confidence:.0%} — {analysis.confidence_reasoning}\n\n"
            f"Reviewer Q&A:\n{qa}"
        )},
    ])


# ─── Routing (pure) ──────────────────────────────────────────────────────────
def route_decision(confidence: float) -> str:
    if confidence >= AUTO_APPROVE_THRESHOLD:
        return "auto_approve"
    if confidence < ESCALATE_THRESHOLD:
        return "escalate"
    return "human_approval"


# ─── A/B simulation from one shared analysis ─────────────────────────────────
async def run_pair(
    run_id: int,
    pr_label: str,
    title: str,
    diff: str,
    expert_answers: list[str] | None,
) -> tuple[CaseResult, CaseResult]:
    """Analyze once, then branch into full_auto + hitl results."""
    a = await analyze(title, diff)
    r = route_decision(a.confidence)

    # ── Full-auto: commit at initial confidence, no human ────────────────
    auto = CaseResult(
        run_id=run_id, pr=pr_label, mode="full_auto", route=r,
        initial_confidence=a.confidence,
        final_confidence=a.confidence,
        human_intervened=False,
        success=a.confidence >= SUCCESS_THRESHOLD,
    )

    # ── HITL: simulate human, potentially synthesize ─────────────────────
    if r == "auto_approve":
        hitl_conf = a.confidence
        intervened = False
    elif r == "human_approval":
        hitl_conf = a.confidence      # human approves; confidence unchanged
        intervened = True
    else:                             # escalate
        refined = await synthesize(title, diff, a, expert_answers or [])
        hitl_conf = refined.confidence
        intervened = True

    hitl = CaseResult(
        run_id=run_id, pr=pr_label, mode="hitl", route=r,
        initial_confidence=a.confidence,
        final_confidence=hitl_conf,
        human_intervened=intervened,
        success=hitl_conf >= SUCCESS_THRESHOLD,
    )

    return auto, hitl


# ─── Metrics ─────────────────────────────────────────────────────────────────
def compute_metrics(results: list[CaseResult]) -> dict:
    confs = [r.final_confidence for r in results]
    return {
        "n": len(results),
        "task_success_rate": sum(r.success for r in results) / len(results),
        "avg_confidence": statistics.mean(confs),
        "std_confidence": statistics.stdev(confs) if len(confs) > 1 else 0.0,
        "intervention_rate": sum(r.human_intervened for r in results) / len(results),
        # trust = human checked OR auto_approve (already high confidence)
        "trust_score": sum(
            r.human_intervened or r.route == "auto_approve" for r in results
        ) / len(results),
    }


# ─── Main ────────────────────────────────────────────────────────────────────
async def main(n_runs: int, out_path: str) -> dict:
    print("Fetching PR diffs from GitHub...")
    pr1 = fetch_pr(PR1_URL)
    pr2 = fetch_pr(PR2_URL)
    print(f"  PR#1 — {pr1.title}")
    print(f"  PR#2 — {pr2.title}")

    n_total = n_runs * 2   # 2 PRs
    n_llm   = n_total + n_runs   # analyze × 2PRs + synthesize for PR#2 HITL
    print(f"\nRunning {n_runs} iterations × 2 PRs = {n_total} test cases per mode")
    print(f"Estimated LLM calls: ~{n_llm} (analyze + synthesize for PR#2 HITL)\n")

    all_results: list[CaseResult] = []

    for i in range(n_runs):
        for pr_label, title, diff, answers in [
            ("PR#1", pr1.title, pr1.diff, None),
            ("PR#2", pr2.title, pr2.diff, PR2_EXPERT_ANSWERS),
        ]:
            print(f"  [{i+1:02d}/{n_runs}] {pr_label} ... ", end="", flush=True)
            t0 = time.monotonic()
            auto, hitl = await run_pair(i + 1, pr_label, title, diff, answers)
            elapsed = time.monotonic() - t0
            status = "✓" if hitl.success else "✗"
            print(
                f"init={auto.initial_confidence:.0%} "
                f"auto_final={auto.final_confidence:.0%} "
                f"hitl_final={hitl.final_confidence:.0%} "
                f"route={auto.route} {status}  ({elapsed:.1f}s)"
            )
            all_results.extend([auto, hitl])

    # ─── Aggregate metrics ───────────────────────────────────────────────
    auto_all  = [r for r in all_results if r.mode == "full_auto"]
    hitl_all  = [r for r in all_results if r.mode == "hitl"]
    m_auto    = compute_metrics(auto_all)
    m_hitl    = compute_metrics(hitl_all)

    W = 36
    print("\n" + "=" * 62)
    print(f"{'Metric':<{W}} {'Full-Auto':>11} {'HITL':>11}")
    print("=" * 62)
    rows = [
        ("Task success rate (conf ≥ 65%)", "task_success_rate"),
        ("Avg final confidence",           "avg_confidence"),
        ("Std dev confidence",             "std_confidence"),
        ("Human intervention rate",        "intervention_rate"),
        ("User trust score",               "trust_score"),
    ]
    for label, key in rows:
        print(f"{label:<{W}} {m_auto[key]:>10.1%} {m_hitl[key]:>10.1%}")
    print("=" * 62)

    print("\nPer-PR breakdown:")
    for pr_label in ("PR#1", "PR#2"):
        m_a = compute_metrics([r for r in all_results if r.mode == "full_auto" and r.pr == pr_label])
        m_h = compute_metrics([r for r in all_results if r.mode == "hitl"      and r.pr == pr_label])
        print(f"  {pr_label}  full-auto: avg_conf={m_a['avg_confidence']:.1%} "
              f"success={m_a['task_success_rate']:.0%}   "
              f"hitl: avg_conf={m_h['avg_confidence']:.1%} "
              f"success={m_h['task_success_rate']:.0%}")

    output = {
        "config": {
            "n_runs_per_pr": n_runs,
            "success_threshold": SUCCESS_THRESHOLD,
            "pr1_url": PR1_URL,
            "pr2_url": PR2_URL,
        },
        "summary": {"full_auto": m_auto, "hitl": m_hitl},
        "per_pr": {
            pr: {
                "full_auto": compute_metrics([r for r in all_results if r.mode == "full_auto" and r.pr == pr]),
                "hitl":      compute_metrics([r for r in all_results if r.mode == "hitl"      and r.pr == pr]),
            }
            for pr in ("PR#1", "PR#2")
        },
        "raw": [asdict(r) for r in all_results],
    }
    with open(out_path, "w") as f:
        json.dump(output, f, indent=2)
    print(f"\nFull results saved → {out_path}")
    return output


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="A/B test: full-auto vs HITL")
    p.add_argument("--runs", type=int, default=10,
                   help="Iterations per PR (default 10 → 20 total test cases)")
    p.add_argument("--out", default="ab_results.json",
                   help="Output JSON file for raw results")
    args = p.parse_args()
    asyncio.run(main(args.runs, args.out))
