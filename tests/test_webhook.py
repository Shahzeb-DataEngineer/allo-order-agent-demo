"""Tests for the Salla/Zid webhook. Run: python -m pytest -v"""
import pytest

from allo_demo.db import init_db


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


def test_webhook_order_updated_shipped(conn):
    from allo_demo.db import connect
    from allo_demo.webhook import handle_webhook

    result = handle_webhook(conn, {
        "event": "order.updated",
        "order_id": "ORD-1005",
        "status": "shipped",
        "source": "salla",
    }, now_iso="2026-11-22T10:00:00Z")
    assert result["ok"] is True
    assert result["old_status"] == "processing"
    assert result["new_status"] == "shipped"
    assert result["source"] == "salla"
    row = conn.execute("SELECT status FROM orders WHERE order_id = 'ORD-1005'").fetchone()
    assert row["status"] == "shipped"
    audit = conn.execute(
        "SELECT * FROM audit_log WHERE action = 'webhook_order_updated'"
    ).fetchone()
    assert audit is not None
    assert audit["order_id"] == "ORD-1005"
    assert "salla" in audit["details"]


def test_webhook_invalid_source_refused(conn):
    from allo_demo.tools import ToolError
    from allo_demo.webhook import handle_webhook

    with pytest.raises(ToolError, match="source must be salla or zid"):
        handle_webhook(conn, {
            "event": "order.updated",
            "order_id": "ORD-1005",
            "status": "shipped",
            "source": "shopify",
        })
    # A refused webhook changes nothing.
    row = conn.execute("SELECT status FROM orders WHERE order_id = 'ORD-1005'").fetchone()
    assert row["status"] == "processing"
    assert conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action LIKE 'webhook%'"
    ).fetchone()[0] == 0


def test_webhook_unknown_order_refused(conn):
    from allo_demo.tools import ToolError
    from allo_demo.webhook import handle_webhook

    with pytest.raises(ToolError, match="order not found"):
        handle_webhook(conn, {
            "event": "order.updated",
            "order_id": "ORD-9999",
            "status": "shipped",
            "source": "zid",
        })
    assert conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action LIKE 'webhook%'"
    ).fetchone()[0] == 0


def test_webhook_inventory_update_works(conn):
    from allo_demo.tools import check_inventory
    from allo_demo.webhook import handle_webhook

    result = handle_webhook(conn, {
        "event": "inventory.updated",
        "sku": "TV-55-4K",
        "qty": 20,
        "source": "zid",
    }, now_iso="2026-11-22T10:00:00Z")
    assert result["ok"] is True
    assert result["sku"] == "TV-55-4K"
    assert result["old_stock"] == 12
    assert result["new_stock"] == 20
    assert check_inventory(conn, "TV-55-4K")["stock"] == 20
    audit = conn.execute(
        "SELECT * FROM audit_log WHERE action = 'webhook_inventory_updated'"
    ).fetchone()
    assert audit is not None
    assert "TV-55-4K" in audit["details"]


def test_webhook_bad_payload_refused_without_changing_anything(conn):
    from allo_demo.tools import ToolError
    from allo_demo.webhook import handle_webhook

    bad_events = [
        {},
        {"source": "salla"},
        {"event": "order.updated", "source": "salla"},
        {"event": "order.updated", "order_id": "ORD-1005", "source": "salla"},
        {"event": "order.updated", "order_id": "ORD-1005", "status": "flying", "source": "salla"},
        {"event": "order.cancelled", "order_id": "ORD-1005", "source": "salla"},
        {"event": "inventory.updated", "sku": "TV-55-4K", "qty": -1, "source": "salla"},
        {"event": "inventory.updated", "sku": "TV-55-4K", "qty": "twenty", "source": "salla"},
        {"event": "inventory.updated", "sku": "NOPE-01", "qty": 5, "source": "salla"},
        "not a dict",
    ]
    for bad in bad_events:
        with pytest.raises(ToolError):
            handle_webhook(conn, bad)
    # Nothing changed: order still processing, stock still 12, no webhook audit rows.
    row = conn.execute("SELECT status FROM orders WHERE order_id = 'ORD-1005'").fetchone()
    assert row["status"] == "processing"
    stock = conn.execute("SELECT stock FROM inventory WHERE sku = 'TV-55-4K'").fetchone()
    assert stock["stock"] == 12
    assert conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action LIKE 'webhook%'"
    ).fetchone()[0] == 0
