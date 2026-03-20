#!/usr/bin/env python3
"""Run the full pipeline end-to-end:
- ETL (staging)
- Materialize example marts
- Generate reconciliation reports
- Run LLM-backed audit (if OPENAI_API_KEY present)

Usage:
  python scripts/run_all.py --client client_events.json --server server_logs.json --db data/warehouse.db
"""
import argparse
import json
import os
import sqlite3
import runpy
import csv
from dotenv import load_dotenv


def materialize_marts(db_path: str):
    path = os.path.join(os.getcwd(), "sql", "marts.sql")
    if not os.path.exists(path):
        print("sql/marts.sql not found; skipping materialize step")
        return
    sql = open(path, "r", encoding="utf-8").read()
    conn = sqlite3.connect(db_path)
    conn.executescript(sql)
    conn.close()
    print("Materialized marts from sql/marts.sql")


def generate_reports(db_path: str):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT SUM(amount) FROM staging_events WHERE source='client' AND amount IS NOT NULL")
    client_sum = float(cur.fetchone()[0] or 0.0)
    cur.execute("SELECT SUM(amount) FROM staging_events WHERE source='server' AND amount IS NOT NULL")
    server_sum = float(cur.fetchone()[0] or 0.0)

    cur.execute("SELECT raw_payload FROM staging_events WHERE source='server'")
    server_rows = cur.fetchall()
    ext_ids = set()
    for (raw,) in server_rows:
        try:
            o = json.loads(raw)
            meta = o.get("meta") or {}
            ext = meta.get("ext_id")
            if ext:
                ext_ids.add(ext)
        except Exception:
            pass

    cur.execute("SELECT id, user_id, ts, amount, raw_payload FROM staging_events WHERE source='client' AND (event_type LIKE '%purchase%' OR raw_payload LIKE '%purchase%')")
    client_purchases = cur.fetchall()

    # duplicates heuristic
    groups = {}
    for id_, uid, ts, amt, raw in client_purchases:
        key = (uid, None if amt is None else round(float(amt), 2), ts)
        groups.setdefault(key, []).append((id_, uid, ts, amt))
    duplicates = [vals for key, vals in groups.items() if len(vals) > 1]

    dup_rows = []
    for grp in duplicates:
        count = len(grp)
        for id_, uid, ts, amt in grp:
            dup_rows.append({"id": id_, "user_id": uid, "ts": ts, "amount": amt, "group_count": count})

    # purchases without prior session_start
    no_session = []
    for id_, uid, ts, amt, raw in client_purchases:
        cur2 = conn.cursor()
        cur2.execute("SELECT 1 FROM staging_events WHERE source='client' AND user_id=? AND (event_type LIKE '%session%' OR raw_payload LIKE '%session%') AND ts < ? LIMIT 1", (uid, ts))
        if not cur2.fetchone():
            no_session.append({"id": id_, "user_id": uid, "ts": ts, "amount": amt})

    unmatched = []
    matched = []
    for id_, uid, ts, amt, raw in client_purchases:
        if id_ in ext_ids:
            matched.append({"id": id_, "user_id": uid, "ts": ts, "amount": amt})
        else:
            unmatched.append({"id": id_, "user_id": uid, "ts": ts, "amount": amt})

    os.makedirs("reports", exist_ok=True)
    with open("reports/duplicates.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "user_id", "ts", "amount", "group_count"])
        writer.writeheader()
        for r in dup_rows:
            writer.writerow(r)

    with open("reports/purchases_without_session.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "user_id", "ts", "amount"])
        writer.writeheader()
        for r in no_session:
            writer.writerow(r)

    with open("reports/unmatched_purchases.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "user_id", "ts", "amount"])
        writer.writeheader()
        for r in unmatched:
            writer.writerow(r)

    summary = {
        "client_total": client_sum,
        "server_total": server_sum,
        "client_purchase_count": len(client_purchases),
        "server_tx_count": len(server_rows),
        "duplicate_groups": len(duplicates),
        "duplicate_rows": len(dup_rows),
        "purchases_without_session": len(no_session),
        "matched_purchases": len(matched),
        "unmatched_purchases": len(unmatched),
    }
    with open("reports/reconciliation_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    conn.close()
    print("Reports written to reports/")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--client", required=True)
    p.add_argument("--server", required=True)
    p.add_argument("--db", default="data/warehouse.db")
    p.add_argument("--no-llm", action="store_true", help="Skip LLM audit")
    args = p.parse_args()

    os.makedirs(os.path.dirname(args.db), exist_ok=True)

    # Run ETL
    print("Running ETL...")
    runpy.run_path("scripts/etl.py", run_name="__main__")

    # Materialize marts
    print("Materializing marts...")
    materialize_marts(args.db)

    # Generate reports
    print("Generating reconciliation reports...")
    generate_reports(args.db)

    # Load env and run audit if key present
    load_dotenv()
    if not args.no_llm and os.getenv("OPENAI_API_KEY"):
        print("OPENAI_API_KEY found — running LLM audit...")
        runpy.run_path("scripts/agent_audit.py", run_name="__main__")
    else:
        print("Skipping LLM audit (no API key or --no-llm set)")

    print("Pipeline complete.")


if __name__ == "__main__":
    main()
