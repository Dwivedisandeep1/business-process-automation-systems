"""Tests for workflow auto-approval, approval gating, rejection, and keyword triage."""

from __future__ import annotations

from app.engine.workflow_engine import WorkflowEngine


def test_invoice_approval_branching() -> None:
    engine = WorkflowEngine(db_path=":memory:", seed_templates=True)

    # Low-value invoice skips approval gate and completes automatically.
    low = engine.trigger_workflow("invoice-approval", {"vendor": "Stationery Co", "amount": 450})
    assert low["status"] == "completed"
    assert low["context"]["classification"] == "standard"

    # High-value invoice pauses for approval, then resumes once approved.
    high = engine.trigger_workflow("invoice-approval", {"vendor": "DataCenter LLC", "amount": 12500})
    assert high["status"] == "awaiting_approval"
    assert high["context"]["classification"] == "high_value"

    done = engine.resolve_approval(high["id"], approved=True, reviewer="cfo", note="Budget approved")
    assert done["status"] == "completed"
    assert any(entry["status"] == "notified" for entry in done["trace"])


def test_support_ticket_keyword_triage() -> None:
    engine = WorkflowEngine(db_path=":memory:", seed_templates=True)
    run = engine.trigger_workflow(
        "support-triage",
        {"subject": "Production alert", "message": "API endpoint outage affecting EU region"},
    )
    assert run["status"] == "completed"
    assert run["context"]["classification"] == "critical"
