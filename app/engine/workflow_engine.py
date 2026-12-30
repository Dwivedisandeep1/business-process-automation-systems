"""SQLite-backed workflow execution engine supporting conditional approval gates and step traces."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from app.engine.templates import DEFAULT_WORKFLOWS


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class WorkflowEngine:
    def __init__(self, db_path: str = "data/bpa_engine.db", seed_templates: bool = True) -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            parent = os.path.dirname(db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._conn: sqlite3.Connection | None = None
        if db_path == ":memory:":
            self._conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
        self._init_schema()
        if seed_templates:
            self._seed_defaults()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._conn is not None:
            yield self._conn
            self._conn.commit()
            return
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS workflows (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    steps_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workflow_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workflow_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    current_step_index INTEGER NOT NULL DEFAULT 0,
                    context_json TEXT NOT NULL,
                    trace_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (workflow_id) REFERENCES workflows(id) ON DELETE CASCADE
                );
                """
            )

    def _seed_defaults(self) -> None:
        with self._connect() as conn:
            for wf in DEFAULT_WORKFLOWS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO workflows (slug, name, description, steps_json, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (wf["slug"], wf["name"], wf["description"], json.dumps(wf["steps"]), utc_now()),
                )

    def register_workflow(self, slug: str, name: str, description: str, steps: list[dict[str, Any]]) -> dict[str, Any]:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO workflows (slug, name, description, steps_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (slug, name, description, json.dumps(steps), utc_now()),
            )
            row = conn.execute("SELECT * FROM workflows WHERE id = ?", (int(cur.lastrowid),)).fetchone()
        return self._serialize_workflow(row)

    def list_workflows(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM workflows ORDER BY id ASC").fetchall()
        return [self._serialize_workflow(r) for r in rows]

    def trigger_workflow(self, slug: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._connect() as conn:
            wf = conn.execute("SELECT * FROM workflows WHERE slug = ?", (slug,)).fetchone()
            if wf is None:
                raise KeyError(f"Workflow '{slug}' not found")
            now = utc_now()
            cur = conn.execute(
                """
                INSERT INTO workflow_runs (workflow_id, status, current_step_index, context_json, trace_json, created_at, updated_at)
                VALUES (?, 'running', 0, ?, '[]', ?, ?)
                """,
                (wf["id"], json.dumps(payload), now, now),
            )
            run_id = int(cur.lastrowid)
        return self._advance(run_id)

    def resolve_approval(self, run_id: int, approved: bool, reviewer: str = "manager", note: str = "") -> dict[str, Any]:
        with self._connect() as conn:
            run = conn.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
            if run is None:
                raise KeyError(f"Run {run_id} not found")
            if run["status"] != "awaiting_approval":
                raise ValueError(f"Run {run_id} is not awaiting approval (status={run['status']}).")
            context = json.loads(run["context_json"])
            trace = json.loads(run["trace_json"])
            trace.append(
                {
                    "step": "approval_decision",
                    "status": "approved" if approved else "rejected",
                    "approved": approved,
                    "reviewer": reviewer,
                    "note": note,
                    "at": utc_now(),
                }
            )
            if not approved:
                conn.execute(
                    "UPDATE workflow_runs SET status = 'rejected', trace_json = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(trace), utc_now(), run_id),
                )
                updated = conn.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
                return self._serialize_run(updated)

            context["last_approval"] = {"approved": True, "reviewer": reviewer}
            conn.execute(
                """
                UPDATE workflow_runs
                SET status = 'running', current_step_index = ?, context_json = ?, trace_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (int(run["current_step_index"]) + 1, json.dumps(context), json.dumps(trace), utc_now(), run_id),
            )
        return self._advance(run_id)

    def list_runs(self, status: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM workflow_runs"
        params: list[Any] = []
        if status:
            query += " WHERE status = ?"
            params.append(status)
        query += " ORDER BY id DESC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._serialize_run(r) for r in rows]

    def _advance(self, run_id: int) -> dict[str, Any]:
        with self._connect() as conn:
            run = conn.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
            wf = conn.execute("SELECT * FROM workflows WHERE id = ?", (run["workflow_id"],)).fetchone()
        steps: list[dict[str, Any]] = json.loads(wf["steps_json"])
        context: dict[str, Any] = json.loads(run["context_json"])
        trace: list[dict[str, Any]] = json.loads(run["trace_json"])
        idx = int(run["current_step_index"])
        status = "completed"

        while idx < len(steps):
            step = steps[idx]
            step_type = step["type"]
            cfg = step.get("config", {})

            if step_type == "transform":
                required = cfg.get("required", [])
                missing = [f for f in required if f not in context]
                if missing:
                    trace.append({"step": step["id"], "status": "failed", "missing_fields": missing, "at": utc_now()})
                    status = "failed"
                    break
                trace.append({"step": step["id"], "status": "ok", "at": utc_now()})

            elif step_type == "classify":
                val = float(context.get(cfg.get("field", "amount"), 0))
                threshold = float(cfg.get("threshold", 1000))
                label = cfg["high_label"] if val >= threshold else cfg["low_label"]
                context["classification"] = label
                trace.append({"step": step["id"], "status": "ok", "classification": label, "at": utc_now()})

            elif step_type == "keyword_classify":
                text = str(context.get(cfg.get("text_field", "message"), "")).lower()
                label = cfg.get("default_label", "general")
                for candidate, kws in cfg.get("rules", {}).items():
                    if any(kw.lower() in text for kw in kws):
                        label = candidate
                        break
                context["classification"] = label
                trace.append({"step": step["id"], "status": "ok", "classification": label, "at": utc_now()})

            elif step_type == "approval":
                needed_when = cfg.get("when_classification")
                if needed_when is None or context.get("classification") == needed_when:
                    trace.append(
                        {
                            "step": step["id"],
                            "status": "awaiting_approval",
                            "approver_role": cfg.get("approver_role", "manager"),
                            "at": utc_now(),
                        }
                    )
                    status = "awaiting_approval"
                    break
                trace.append({"step": step["id"], "status": "skipped", "reason": "threshold not met", "at": utc_now()})

            elif step_type == "notify":
                trace.append(
                    {
                        "step": step["id"],
                        "status": "notified",
                        "channel": cfg.get("channel", "#ops"),
                        "classification": context.get("classification"),
                        "at": utc_now(),
                    }
                )
            idx += 1

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE workflow_runs
                SET status = ?, current_step_index = ?, context_json = ?, trace_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, idx, json.dumps(context), json.dumps(trace), utc_now(), run_id),
            )
            updated = conn.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
        return self._serialize_run(updated)

    @staticmethod
    def _serialize_workflow(row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "slug": row["slug"],
            "name": row["name"],
            "description": row["description"],
            "steps": json.loads(row["steps_json"]),
            "created_at": row["created_at"],
        }

    @staticmethod
    def _serialize_run(row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "workflow_id": row["workflow_id"],
            "status": row["status"],
            "current_step_index": row["current_step_index"],
            "context": json.loads(row["context_json"]),
            "trace": json.loads(row["trace_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
