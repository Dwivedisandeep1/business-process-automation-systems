# Business Process Automation Systems

Stateful workflow execution engine for automating internal business and operational processes with rule-based classification, human approval gates, and auditable step traces.

## Architecture

```mermaid
flowchart LR
    TRG["Process Trigger / API"] --> WE["WorkflowEngine"]
    WE --> T1["Transform & Validate"]
    T1 --> T2["Classify\n(threshold or keywords)"]
    T2 --> T3["Conditional Approval Gate\n(pause / resume)"]
    T3 --> T4["Notify & Audit Trace"]
    WE --> DB["SQLite State Store"]
```

## Prebuilt Workflow Templates

1. **Invoice Approval Pipeline (`invoice-approval`):** Validates invoice payloads, flags invoices over threshold as `high_value`, pauses for finance sign-off, and notifies `#finance-ops`.
2. **Support Ticket Triage (`support-triage`):** Categorizes incoming tickets (`critical`, `billing`, `general`) and routes alerts to `#support-routing`.

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open `http://localhost:8000` for the Process Monitor UI or `http://localhost:8000/docs` for OpenAPI docs.

## Testing

```bash
pytest -v
```

## License

MIT — Copyright (c) 2026 Sandeep Dwivedi.
