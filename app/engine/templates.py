"""Reusable internal business process workflow templates."""

from __future__ import annotations

from typing import Any

DEFAULT_WORKFLOWS: list[dict[str, Any]] = [
    {
        "slug": "invoice-approval",
        "name": "Invoice Approval Pipeline",
        "description": "Validates incoming invoices, pauses for manager sign-off over threshold, and notifies finance.",
        "steps": [
            {"id": "normalize", "type": "transform", "config": {"required": ["vendor", "amount"]}},
            {
                "id": "risk_check",
                "type": "classify",
                "config": {"field": "amount", "threshold": 5000, "high_label": "high_value", "low_label": "standard"},
            },
            {
                "id": "manager_gate",
                "type": "approval",
                "config": {"when_classification": "high_value", "approver_role": "finance_manager"},
            },
            {"id": "notify_finance", "type": "notify", "config": {"channel": "#finance-ops"}},
        ],
    },
    {
        "slug": "support-triage",
        "name": "Support Ticket Triage",
        "description": "Classifies ticket urgency from keywords and routes to the right operations queue.",
        "steps": [
            {"id": "normalize", "type": "transform", "config": {"required": ["subject", "message"]}},
            {
                "id": "urgency",
                "type": "keyword_classify",
                "config": {
                    "text_field": "message",
                    "rules": {
                        "critical": ["outage", "down", "security", "breach", "urgent"],
                        "billing": ["invoice", "refund", "charge", "payment"],
                    },
                    "default_label": "general",
                },
            },
            {"id": "route_alert", "type": "notify", "config": {"channel": "#support-routing"}},
        ],
    },
]
