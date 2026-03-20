# Principal Analytics Engineer — Reconciliation & Audit Engine

This repository contains a small prototype of a "Reconciliation & Audit Engine" that ingests two mock sources (client-side events and server-side transaction logs), stages them into a local SQLite store, provides example SQL modeling, and runs an LLM-backed semantic audit loop that validates anomalies against raw source records.

Stakeholder Briefing Memo (to CEO)
---------------------------------

We compared two sources to understand a revenue gap you flagged. The server transaction ledger shows $695,265.10 in settled payments. The client-side tracker shows $275,933.82. The shortfall is $419,331.28.

What to trust
- The server ledger records actual, settled payments. Use it for financial and statutory reporting.
- The client tracker records browser events for marketing. It helps with funnel and attribution work but is not reliable for final revenue numbers.

Key findings
- Many server transactions do not appear in the client data. This is the main cause of the gap.
- Client purchase events often miss session or context information, making attribution unreliable.
- We did not see widespread duplicate purchases on the client side. Missing or malformed client fields (for example, no amount or missing currency) account for many mismatches.

Recommendation
- Treat the server transaction ledger as the Source of Truth for revenue.
- Use client events for marketing insights only, and always reconcile them against the server ledger before reporting revenue.

Immediate steps
- Ensure every payment has a single `transaction_id` created by the server and included in client events.
- Run daily reconciliation and alert when totals diverge materially.
- Persist raw events and audit logs so we can trace and investigate issues.
- Improve client instrumentation to include session context and a test flag; roll out changes gradually and monitor results.

We will support these changes and monitor outcomes until the gap is closed.

What’s included
- `scripts/etl.py` — robust staging ETL (pagination simulation, dedupe, schema-tolerant staging)
- `scripts/agent_audit.py` — semantic audit loop calling the LLM via raw HTTP; cross-checks raw events before reporting
- `sql/staging.sql` and `sql/marts.sql` — example SQL for staging and marts
- `.env.example` — environment variables for the LLM and DB

Quickstart

1. Create a virtualenv and install deps (PowerShell):

```powershell
python -m venv .venv
. .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

2. Run the full pipeline end-to-end (ETL → marts → reports → LLM audit):

```powershell
python scripts/run_all.py --client client_events.json --server server_logs.json --db data/warehouse.db
```

Notes:
- `scripts/run_all.py` runs `scripts/etl.py`, materializes the SQL models in `sql/marts.sql`, writes reconciliation reports to `reports/`, and conditionally runs the LLM audit if `OPENAI_API_KEY` is present.
- To run only the ETL stage:

```powershell
python scripts/etl.py --client client_events.json --server server_logs.json --db data/warehouse.db
```

- To run the agent audit standalone (requires API key):

```powershell
python scripts/agent_audit.py --db data/warehouse.db
```

Audit provenance
- The agent now persists each LLM audit to an `audit_logs` table inside `data/warehouse.db`. Each entry stores the audit id, timestamp, issue type, client/server totals, sampled event ids, and the raw LLM response for traceability.

View recent audit logs with sqlite3 (PowerShell):

```powershell
sqlite3 data/warehouse.db "SELECT id, created_at, issue_type, client_total, server_total FROM audit_logs ORDER BY created_at DESC LIMIT 10;"
```

Reports
- Reconciliation artifacts are written to `reports/`:
	- `reconciliation_summary.json` — summary of totals and counts
	- `purchases_without_session.csv` — purchase events without prior session starts
	- `duplicates.csv` — detected duplicate groups (heuristic)
	- `unmatched_purchases.csv` — client purchases unlinked to server transactions

Tests
- Unit tests exist under `tests/` (covers `extract_common_fields`). Run:

```powershell
python -m pytest -q
```

Philosophical trade-offs (time-limited)
- Used SQLite so the prototype is runnable without infra; the SQL models are portable to any warehouse.
- Kept raw JSON in staging to tolerate schema evolution; derived columns are added for query performance and reconciliation.
- The LLM agent is conservative: it validates anomalies and recommends fixes, and always re-checks raw staged payloads before persisting audit evidence or recommending changes.

Time estimate
- Estimate: 6 hours. Actual (prototype): ~2–3 hours.
