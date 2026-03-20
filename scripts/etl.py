#!/usr/bin/env python3
"""ETL prototype: ingest client and server JSON files into a local SQLite warehouse.

Features implemented:
- pagination simulation
- deduplication by event id (or generated id)
- basic schema-evolution tolerant staging (stores raw payload + common extracted fields)
"""
import argparse
import json
import os
import sqlite3
import uuid
import datetime
from dateutil import parser as dateutil_parser
from typing import Any, Dict, Iterable, List


def simulate_paged_api(items: List[Dict[str, Any]], page_size: int = 3) -> Iterable[List[Dict[str, Any]]]:
    for i in range(0, len(items), page_size):
        yield items[i : i + page_size]


def extract_common_fields(record: Dict[str, Any], source: str) -> Dict[str, Any]:
    # Best-effort pulls for fields we care about; tolerate missing keys
    out = {
        "id": record.get("id") or record.get("event_id") or str(uuid.uuid4()),
        "event_type": record.get("event") or record.get("type") or record.get("event_name"),
        "ts": record.get("timestamp") or record.get("ts") or record.get("time"),
        "user_id": record.get("user_id") or record.get("uid") or record.get("customer_id"),
        "amount": None,
        "transaction_id": record.get("transaction_id") or record.get("tx_id") or record.get("order_id"),
    }
    # amount can be top-level or nested in properties
    def _coerce_amount(val):
        try:
            return float(val)
        except Exception:
            return None

    if "amount" in record:
        out["amount"] = _coerce_amount(record.get("amount"))
    else:
        # try common top-level keys
        for k in ("price", "value", "revenue"):
            if k in record:
                v = _coerce_amount(record.get(k))
                if v is not None:
                    out["amount"] = v
                    break
    # if still not found, check nested properties
    if out["amount"] is None and isinstance(record.get("properties"), dict):
        props = record.get("properties")
        for k in ("value", "price", "revenue", "amount"):
            if k in props:
                v = _coerce_amount(props.get(k))
                if v is not None:
                    out["amount"] = v
                    break

    # normalize timestamp to ISO-8601 Zulu when possible
    if out.get("ts"):
        try:
            dt = dateutil_parser.parse(out["ts"])
            # convert to UTC and format with Z
            dt_utc = dt.astimezone(datetime.timezone.utc)
            out["ts"] = dt_utc.isoformat().replace("+00:00", "Z")
        except Exception:
            # leave as-is if parsing fails
            pass
    return out


def ensure_tables(conn: sqlite3.Connection):
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS staging_events (
            id TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            event_type TEXT,
            ts TEXT,
            user_id TEXT,
            amount REAL,
            transaction_id TEXT,
            raw_payload TEXT
        )
        """
    )
    conn.commit()


def ingest_file(conn: sqlite3.Connection, path: str, source: str, page_size: int = 3):
    with open(path, "r", encoding="utf-8") as f:
        items = json.load(f)

    seen = set()
    for page in simulate_paged_api(items, page_size=page_size):
        for rec in page:
            extracted = extract_common_fields(rec, source)
            eid = extracted["id"]
            if eid in seen:
                # skip duplicate
                continue
            seen.add(eid)
            raw = json.dumps(rec, ensure_ascii=False)
            conn.execute(
                "INSERT OR IGNORE INTO staging_events (id, source, event_type, ts, user_id, amount, transaction_id, raw_payload) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    eid,
                    source,
                    extracted.get("event_type"),
                    extracted.get("ts"),
                    extracted.get("user_id"),
                    extracted.get("amount"),
                    extracted.get("transaction_id"),
                    raw,
                ),
            )
        conn.commit()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--client", required=True)
    p.add_argument("--server", required=True)
    p.add_argument("--db", default="data/warehouse.db")
    args = p.parse_args()

    os.makedirs(os.path.dirname(args.db), exist_ok=True)
    conn = sqlite3.connect(args.db)
    ensure_tables(conn)
    print("Ingesting client events...")
    ingest_file(conn, args.client, "client")
    print("Ingesting server logs...")
    ingest_file(conn, args.server, "server")
    print("Done. Staged data in", args.db)


if __name__ == "__main__":
    main()
