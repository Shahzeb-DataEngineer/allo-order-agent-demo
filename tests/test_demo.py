"""Tests for the ALLO demo. Run: python -m pytest -v"""
import pytest

from allo_demo.agent import answer, export_transcript, parse_intent, transcript_to_structured
from allo_demo.db import format_ts, init_db, parse_ts, utc_now_iso
from allo_demo.tools import (
    ToolError,
    check_inventory,
    get_order_status,
    request_exchange,
    request_refund,
)


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "test.db"
    init_db(path)
    return path


@pytest.fixture()
def conn(db):
    from allo_demo.db import connect
    c = connect(db)
    yield c
    c.close()


def test_order_status_found(conn):
    result = get_order_status(conn, "ORD-1001")
    assert result["status"] == "delivered"
    assert result["total_sar"] == 2199.00
    assert result["items"][0]["sku"] == "TV-55-4K"


def test_order_not_found(conn):
    with pytest.raises(ToolError, match="order not found"):
        get_order_status(conn, "ORD-9999")


def test_refund_full_amount(conn):
    result = request_refund(conn, "ORD-1001", 2199.00, "TV faulty", now_iso="2026-11-20T00:00:00Z")
    assert result["status"] == "approved"
    assert result["refund_id"].startswith("RFD-1001-")
    row = conn.execute("SELECT * FROM audit_log WHERE action = 'refund'").fetchone()
    assert row is not None
    assert row["order_id"] == "ORD-1001"
    assert "RFD-1001-1" in row["details"]


def test_refund_amount_mismatch(conn):
    # Amount above the order total must be refused, never silently clipped.
    with pytest.raises(ToolError, match="more than order total"):
        request_refund(conn, "ORD-1001", 3000.00, "too much", now_iso="2026-11-20T00:00:00Z")


def test_refund_cancelled_order_refused(conn):
    with pytest.raises(ToolError, match="cannot be refunded"):
        request_refund(conn, "ORD-1007", 189.00, "cancelled order", now_iso="2026-11-20T00:00:00Z")


def test_double_refund_prevention(conn):
    request_refund(conn, "ORD-1001", 2199.00, "first refund", now_iso="2026-11-20T00:00:00Z")
    with pytest.raises(ToolError, match="double refund refused"):
        request_refund(conn, "ORD-1001", 100.00, "second refund", now_iso="2026-11-20T00:00:00Z")


def test_partial_refund_then_remainder(conn):
    request_refund(conn, "ORD-1003", 1000.00, "partial", now_iso="2026-11-20T00:00:00Z")
    result = request_refund(conn, "ORD-1003", 599.00, "remainder", now_iso="2026-11-20T00:00:00Z")
    assert result["status"] == "approved"
    with pytest.raises(ToolError, match="double refund refused"):
        request_refund(conn, "ORD-1003", 1.00, "one more", now_iso="2026-11-20T00:00:00Z")


def test_exchange_out_of_stock(conn):
    # ABAYA-NVY-L has 0 stock in the seed data.
    # Exchange a delivered item for the out of stock SKU.
    with pytest.raises(ToolError, match="out of stock"):
        request_exchange(conn, "ORD-1010", "ABAYA-BLK-M", "ABAYA-NVY-L", "wrong size", now_iso="2026-11-20T00:00:00Z")


def test_exchange_same_sku_refused(conn):
    with pytest.raises(ToolError, match="different SKU"):
        request_exchange(conn, "ORD-1008", "ABAYA-NVY-L", "ABAYA-NVY-L", "same item", now_iso="2026-11-20T00:00:00Z")


def test_exchange_success_updates_stock(conn):
    before = check_inventory(conn, "ABAYA-BLK-M")
    result = request_exchange(conn, "ORD-1008", "ABAYA-NVY-L", "ABAYA-BLK-M", "wrong size", now_iso="2026-11-20T00:00:00Z")
    assert result["status"] == "approved"
    after = check_inventory(conn, "ABAYA-BLK-M")
    assert after["stock"] == before["stock"] - 1


def test_timezone_format_is_utc_with_z():
    now = utc_now_iso()
    assert now.endswith("Z")
    assert "+" not in now
    parsed = parse_ts(now)
    assert parsed.tzinfo is not None
    assert format_ts(parsed) == now


def test_seed_timestamps_use_z(conn):
    row = conn.execute("SELECT created_at FROM orders WHERE order_id = 'ORD-1001'").fetchone()
    assert row["created_at"].endswith("Z")
    assert row["created_at"] == "2026-11-10T10:00:00Z"


def test_agent_order_status_answer(db):
    reply = answer("where is my order ORD-1001?", db)
    assert "ORD-1001" in reply
    assert "delivered" in reply
    assert "2199.00" in reply


def test_agent_unknown_order_answer(db):
    reply = answer("where is my order ORD-9999?", db)
    assert "could not find" in reply.lower()


def test_export_transcript_appends_jsonl(db, tmp_path):
    import json

    export_path = tmp_path / "transcript.jsonl"
    record = export_transcript("where is my order ORD-1001?", db, export_path)
    assert record["intent"] == "order_status"
    assert record["order_id"] == "ORD-1001"
    assert record["amount_sar"] is None
    assert record["recorded_at"].endswith("Z")
    assert "delivered" in record["outcome"]
    lines = export_path.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 1
    stored = json.loads(lines[0])
    assert stored["intent"] == "order_status"
    assert stored["order_id"] == "ORD-1001"
    assert stored["recorded_at"].endswith("Z")
    export_transcript("where is my order ORD-1003?", db, export_path)
    lines = export_path.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 2
    assert json.loads(lines[1])["order_id"] == "ORD-1003"


def test_export_transcript_unknown_order_still_exports(db, tmp_path):
    export_path = tmp_path / "transcript.jsonl"
    record = export_transcript("where is my order ORD-9999?", db, export_path)
    assert record["order_id"] == "ORD-9999"
    assert "could not find" in record["outcome"].lower()
    assert record["recorded_at"].endswith("Z")


def test_transcript_to_structured_never_invents_order():
    result = transcript_to_structured("where is my order?", ":memory:")
    assert result["order_id"] is None
    assert result["recorded_at"].endswith("Z")
    parsed = parse_intent("refund 500 for order ORD-1003")
    assert parsed[0] == "refund"
    assert parsed[1] == "ORD-1003"
    assert parsed[2] == 500.0

def test_refund_after_14_days_refused(conn):
    # ORD-1001 was placed 2026-11-10, so 2026-11-25 is 15 days later.
    with pytest.raises(ToolError, match="more than 14 days ago"):
        request_refund(conn, "ORD-1001", 2199.00, "too late", now_iso="2026-11-25T00:00:00Z")
    # A refused refund changes nothing: no refund row was written.
    assert conn.execute("SELECT COUNT(*) FROM refunds").fetchone()[0] == 0


def test_refund_on_day_14_allowed(conn):
    # 2026-11-24 is exactly 14 days after 2026-11-10, still allowed.
    result = request_refund(conn, "ORD-1001", 2199.00, "on time", now_iso="2026-11-24T00:00:00Z")
    assert result["status"] == "approved"


def test_exchange_after_14_days_refused(conn):
    # ORD-1008 was placed 2026-11-09, so 2026-11-24 is 15 days later.
    with pytest.raises(ToolError, match="more than 14 days ago"):
        request_exchange(conn, "ORD-1008", "ABAYA-NVY-L", "ABAYA-BLK-M", "too late", now_iso="2026-11-24T00:00:00Z")


def test_exchange_on_day_14_allowed(conn):
    # 2026-11-23 is exactly 14 days after 2026-11-09, still allowed.
    result = request_exchange(conn, "ORD-1008", "ABAYA-NVY-L", "ABAYA-BLK-M", "on time", now_iso="2026-11-23T00:00:00Z")
    assert result["status"] == "approved"

