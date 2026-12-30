"""FastAPI entrypoint for Business Process Automation Systems."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.engine.workflow_engine import WorkflowEngine

engine = WorkflowEngine(db_path=os.getenv("DATABASE_PATH", "data/bpa_engine.db"), seed_templates=True)
app = FastAPI(
    title="Business Process Automation Systems",
    description="Internal process workflow engine supporting rule classification, approval gates, and audit traces.",
    version="1.0.0",
)

STATIC_INDEX = Path(__file__).parent / "static" / "index.html"


class TriggerRequest(BaseModel):
    payload: dict[str, Any] = Field(default_factory=dict)


class ApprovalRequest(BaseModel):
    approved: bool
    reviewer: str = Field(default="manager", min_length=1, max_length=80)
    note: str = Field(default="", max_length=500)


class WorkflowCreate(BaseModel):
    slug: str = Field(..., min_length=2, max_length=80, pattern=r"^[a-z0-9-]+$")
    name: str = Field(..., min_length=2, max_length=120)
    description: str = Field(default="", max_length=400)
    steps: list[dict[str, Any]] = Field(..., min_length=1)


@app.get("/")
def home() -> FileResponse:
    return FileResponse(STATIC_INDEX)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/workflows")
def list_workflows() -> list[dict]:
    return engine.list_workflows()


@app.post("/api/workflows", status_code=201)
def create_workflow(body: WorkflowCreate) -> dict:
    try:
        return engine.register_workflow(body.slug, body.name, body.description, body.steps)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/workflows/{slug}/trigger", status_code=201)
def trigger(slug: str, body: TriggerRequest) -> dict:
    try:
        return engine.trigger_workflow(slug, body.payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/runs")
def list_runs(status: str | None = Query(default=None)) -> list[dict]:
    return engine.list_runs(status=status)


@app.post("/api/runs/{run_id}/approve")
def approve(run_id: int, body: ApprovalRequest) -> dict:
    try:
        return engine.resolve_approval(run_id, approved=body.approved, reviewer=body.reviewer, note=body.note)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
