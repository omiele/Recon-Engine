#!/usr/bin/env python3
"""Agentic audit loop: detect semantic drift and validate findings against raw sources.

Uses raw HTTP calls to the OpenAI-compatible API (no LangChain).
"""
import argparse
import json
import os
import sqlite3
import requests
import uuid
import datetime
from dotenv import load_dotenv


def load_env():
    load_dotenv()
    key = os.getenv("OPENAI_API_KEY")
    base = os.getenv("OPENAI_API_BASE", "https://api.openai.com/v1")
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    if not key:
        raise RuntimeError("OPENAI_API_KEY not set in environment")
    return key, base, model


def query_llm(api_key: str, api_base: str, model: str, prompt: str) -> str:
    url = api_base.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 800,
        "temperature": 0.0,
    }
    resp = requests.post(url, headers=headers, data=json.dumps(body), timeout=30)
    resp.raise_for_status()
    data = resp.json()
    # safe extraction
    try:
        return data["choices"][0]["message"]["content"]
    except Exception:
        return json.dumps(data)


def detect_discrepancies(conn: sqlite3.Connection):
    cur = conn.cursor()
    # client-side sum
    cur.execute("SELECT SUM(amount) FROM staging_events WHERE source='client' AND amount IS NOT NULL")
    client_sum = cur.fetchone()[0] or 0.0
    cur.execute("SELECT SUM(amount) FROM staging_events WHERE source='server' AND amount IS NOT NULL")
    server_sum = cur.fetchone()[0] or 0.0
    return float(client_sum), float(server_sum)


def ensure_audit_table(conn: sqlite3.Connection):
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_logs (
            id TEXT PRIMARY KEY,
            created_at TEXT,
            issue_type TEXT,
            client_total REAL,
            server_total REAL,
            sample_ids TEXT,
            llm_response TEXT,
            validated INTEGER
        )
        """
    )
    conn.commit()


def find_purchase_without_session(conn: sqlite3.Connection, lookback_minutes: int = 60):
    # naive heuristic: purchase event exists for a user but no prior session_start
    cur = conn.cursor()
    q = """
    SELECT p.id, p.user_id, p.ts, p.raw_payload
    FROM staging_events p
    WHERE p.event_type IN ('purchase','Purchase') AND NOT EXISTS (
       SELECT 1 FROM staging_events s
       WHERE s.user_id = p.user_id AND s.event_type IN ('session_start','SessionStart','session_started') AND s.ts < p.ts
    )
    """
    cur.execute(q)
    return cur.fetchall()


def fetch_raw_by_ids(conn: sqlite3.Connection, ids):
    cur = conn.cursor()
    placeholders = ",".join(["?" for _ in ids])
    q = f"SELECT id, source, event_type, ts, raw_payload FROM staging_events WHERE id IN ({placeholders})"
    cur.execute(q, ids)
    return cur.fetchall()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", default=os.getenv("DB_PATH", "data/warehouse.db"))
    p.add_argument("--apply", action="store_true", help="Apply trivial fixes (dedupe client duplicates)")
    args = p.parse_args()

    api_key, api_base, model = load_env()
    conn = sqlite3.connect(args.db)

    client_sum, server_sum = detect_discrepancies(conn)
    print(f"Client total: {client_sum:.2f}  | Server total: {server_sum:.2f}")

    if abs(client_sum - server_sum) >= 1.0:
        diff = client_sum - server_sum
        print(f"Significant revenue discrepancy detected: {diff:.2f}")
        # Pull sample raw records to validate
        cur = conn.cursor()
        cur.execute("SELECT id FROM staging_events WHERE source='client' AND amount IS NOT NULL ORDER BY ts DESC LIMIT 10")
        sample_ids = [r[0] for r in cur.fetchall()]
        raw_samples = fetch_raw_by_ids(conn, sample_ids)
        sample_texts = []
        for r in raw_samples:
            sample_texts.append({"id": r[0], "source": r[1], "event_type": r[2], "ts": r[3], "raw": json.loads(r[4])})

        prompt = (
            "We have the following discrepancy between client-side and server-side revenue totals. "
            f"Client total: {client_sum:.2f}, Server total: {server_sum:.2f}.\n" 
            "Here are client-side sample events (JSON). Identify likely causes (duplication, bad currency, simulated test events), and propose a concise SQL or ETL fix. "
            "Also validate suggestions by listing which sample event ids to check in the server logs.\n\n"
            + json.dumps(sample_texts, indent=2)
        )

        reply = query_llm(api_key, api_base, model, prompt)
        print("LLM recommendation:\n", reply)
        # persist audit log
        try:
            ensure_audit_table(conn)
            log_id = str(uuid.uuid4())
            conn.execute(
                "INSERT OR REPLACE INTO audit_logs (id, created_at, issue_type, client_total, server_total, sample_ids, llm_response, validated) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    log_id,
                    datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
                    "revenue_discrepancy",
                    client_sum,
                    server_sum,
                    json.dumps([s["id"] for s in sample_texts]),
                    reply,
                    0,
                ),
            )
            conn.commit()
            print(f"Audit log written: {log_id}")
        except Exception:
            pass
    else:
        print("No material revenue discrepancy found.")

    # semantic audit: purchases without prior session
    anomalies = find_purchase_without_session(conn)
    if anomalies:
        ids = [r[0] for r in anomalies]
        print(f"Found {len(ids)} purchase(s) without prior session start. Sample IDs: {ids[:5]}")
        raw = fetch_raw_by_ids(conn, ids[:5])
        prompt2 = (
            "A purchase event was recorded with no prior session_start for the same user. Here are the raw events. Explain plausible causes and a safe validation step to confirm whether these are real purchases or instrumentation artifacts.\n\n"
            + json.dumps([{"id": r[0], "src": r[1], "event_type": r[2], "ts": r[3], "raw": json.loads(r[4])} for r in raw], indent=2)
        )
        reply2 = query_llm(api_key, api_base, model, prompt2)
        print("LLM audit result:\n", reply2)
        # persist audit log for session-start anomaly
        try:
            ensure_audit_table(conn)
            log_id = str(uuid.uuid4())
            conn.execute(
                "INSERT OR REPLACE INTO audit_logs (id, created_at, issue_type, client_total, server_total, sample_ids, llm_response, validated) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    log_id,
                    datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
                    "purchase_without_session",
                    client_sum,
                    server_sum,
                    json.dumps([r[0] for r in raw]),
                    reply2,
                    0,
                ),
            )
            conn.commit()
            print(f"Audit log written: {log_id}")
        except Exception:
            pass
    else:
        print("No session-start anomalies found.")

    print("Audit complete.")


if __name__ == "__main__":
    main()
