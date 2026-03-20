from scripts.etl import extract_common_fields


def test_extract_amount_from_properties():
    rec = {
        "event_id": "e1",
        "timestamp": "2024-03-02T12:00:00Z",
        "user_id": "u1",
        "event_name": "purchase",
        "properties": {"value": 123.45},
    }
    out = extract_common_fields(rec, "client")
    assert out["id"] == "e1"
    assert out["amount"] == 123.45
    assert out["user_id"] == "u1"


def test_timestamp_normalization():
    rec = {"event_id": "e2", "timestamp": "2024-03-02T07:30:00-05:00"}
    out = extract_common_fields(rec, "client")
    # normalized to UTC with trailing Z
    assert out["ts"].endswith("Z")
    assert out["ts"].startswith("2024-03-02T12:30:00")
