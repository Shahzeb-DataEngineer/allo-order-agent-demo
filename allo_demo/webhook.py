"""Salla and Zid style webhook handler for the ALLO demo.

A store platform sends an event when an order or its stock changes.
This module accepts that event, checks it first, and only then
updates the local SQLite store. A bad event changes nothing and
says why in plain words, so a broken webhook can never silently
corrupt an order.

Supported events:
  {"event": "order.updated", "order_id": "ORD-1001",
   "status": "shipped", "source": "salla"}
  {"event": "inventory.updated", "sku": "TV-55-4K",
   "qty": 20, "source": "zid"}

Only the sources salla and zid are accepted, because those are the
two platforms ALLO integrates with. The status must be one of
processing, shipped, delivered, cancelled or refunded. Every
accepted event writes one audit log row, with the source and the
old and new values, so the change is never silent.
"""
from .db import log_audit, parse_ts, utc_now_iso
from .tools import ToolError

ALLOWED_SOURCES = {"salla", "zid"}
ALLOWED_STATUSES = {"processing", "shipped", "delivered", "cancelled", "refunded"}


def handle_webhook(conn, event, now_iso=None):
    """Apply one webhook event. Returns a result dict.

    Raises ToolError for any bad event, after checking everything
    and before writing anything, so a refused event changes nothing.
    """
    if not isinstance(event, dict):
        raise ToolError("webhook event must be a JSON object")
    name = event.get("event")
    if not name:
        raise ToolError("webhook event is missing the event field")
    source = event.get("source")
    if not isinstance(source, str) or source.lower() not in ALLOWED_SOURCES:
        raise ToolError(
            "webhook source must be salla or zid, got %r" % (source,)
        )
    source = source.lower()
    now = now_iso if now_iso else utc_now_iso()
    try:
        parse_ts(now)
    except ValueError:
        raise ToolError("webhook timestamp must be ISO8601 UTC with Z")

    if name == "order.updated":
        return _handle_order_updated(conn, event, source, now)
    if name == "inventory.updated":
        return _handle_inventory_updated(conn, event, source, now)
    raise ToolError("unknown webhook event: %s" % name)


def _handle_order_updated(conn, event, source, now):
    order_id = event.get("order_id")
    if not order_id:
        raise ToolError("order.updated event is missing the order_id field")
    new_status = event.get("status")
    if not new_status:
        raise ToolError("order.updated event is missing the status field")
    if new_status not in ALLOWED_STATUSES:
        raise ToolError(
            "order status must be one of processing, shipped, delivered, "
            "cancelled or refunded, got %r" % (new_status,)
        )
    row = conn.execute(
        "SELECT * FROM orders WHERE order_id = ?", (order_id,)
    ).fetchone()
    if row is None:
        raise ToolError("order not found: %s" % order_id)
    old_status = row["status"]
    if old_status == new_status:
        return {
            "ok": True,
            "order_id": order_id,
            "old_status": old_status,
            "new_status": new_status,
            "source": source,
            "changed": False,
        }
    conn.execute(
        "UPDATE orders SET status = ?, updated_at = ? WHERE order_id = ?",
        (new_status, now, order_id),
    )
    log_audit(conn, "webhook_order_updated", order_id, {
        "source": source,
        "event": "order.updated",
        "old_status": old_status,
        "new_status": new_status,
    })
    conn.commit()
    return {
        "ok": True,
        "order_id": order_id,
        "old_status": old_status,
        "new_status": new_status,
        "source": source,
        "changed": True,
    }


def _handle_inventory_updated(conn, event, source, now):
    sku = event.get("sku")
    if not sku:
        raise ToolError("inventory.updated event is missing the sku field")
    qty = event.get("qty")
    if isinstance(qty, bool) or not isinstance(qty, int):
        raise ToolError(
            "inventory.updated qty must be a whole number, got %r" % (qty,)
        )
    if qty < 0:
        raise ToolError("inventory qty cannot be negative, got %d" % qty)
    row = conn.execute(
        "SELECT * FROM products WHERE sku = ?", (sku,)
    ).fetchone()
    if row is None:
        raise ToolError("product not found: %s" % sku)
    old = conn.execute(
        "SELECT stock FROM inventory WHERE sku = ?", (sku,)
    ).fetchone()
    old_stock = old["stock"] if old else 0
    conn.execute(
        "UPDATE inventory SET stock = ?, updated_at = ? WHERE sku = ?",
        (qty, now, sku),
    )
    log_audit(conn, "webhook_inventory_updated", None, {
        "source": source,
        "event": "inventory.updated",
        "sku": sku,
        "old_stock": old_stock,
        "new_stock": qty,
    })
    conn.commit()
    return {
        "ok": True,
        "sku": sku,
        "old_stock": old_stock,
        "new_stock": qty,
        "source": source,
        "changed": True,
    }
