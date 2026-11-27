"""MCP-style tools for the ALLO demo.

Each tool is a plain Python function registered in TOOL_REGISTRY with a
name and a description. That is the same shape an MCP server exposes:
name, description, input fields, output. To plug this into a real MCP
server later, wrap each registry entry as an MCP tool and keep the
validation logic unchanged. No network calls and no LLM calls here.

Validation rule for every write tool: check everything first, fail
loudly with a clear error, and write nothing if any check fails. A
refund or exchange that passes validation always writes an audit log
row, so no state change is ever silent.
"""
from .db import connect, get_order, log_audit, parse_ts, utc_now_iso
from .faq import search_faq as _search_faq_docs


class ToolError(ValueError):
    """A tool call that was refused. The message is safe to show to a caller."""


TOOL_REGISTRY = {}


def tool(name, description):
    def wrap(fn):
        fn.tool_name = name
        fn.tool_description = description
        TOOL_REGISTRY[name] = fn
        return fn
    return wrap


# Refunds are only allowed for delivered or shipped orders. A cancelled
# order has nothing to refund, and a processing order has not been paid
# out in this demo, so it is refused rather than guessed at.
REFUNDABLE_STATUSES = {"delivered", "shipped"}
EXCHANGEABLE_STATUSES = {"delivered", "shipped"}

# Refunds and exchanges are only allowed within 14 days of the order
# date, the usual retail return window. The check uses calendar days,
# so an order placed on 10 Nov can still be refunded on 24 Nov, but
# not on 25 Nov. Tests pass a fixed reference date so they do not
# depend on the day they run.
WINDOW_DAYS = 14


def _check_within_window(order, action, now_iso):
    placed = parse_ts(order["created_at"])
    now = parse_ts(now_iso) if now_iso else parse_ts(utc_now_iso())
    days = (now.date() - placed.date()).days
    if days > WINDOW_DAYS:
        raise ToolError(
            "order %s was placed on %s, more than 14 days ago, "
            "so it is outside the 14-day %s window"
            % (order["order_id"], order["created_at"][:10], action)
        )


@tool("get_order_status", "Look up one order by ID and return its status, total and items.")
def get_order_status(conn, order_id):
    found = get_order(conn, order_id)
    if found is None:
        raise ToolError("order not found: %s" % order_id)
    order = found["order"]
    return {
        "order_id": order["order_id"],
        "customer_id": order["customer_id"],
        "status": order["status"],
        "total_sar": order["total_sar"],
        "created_at": order["created_at"],
        "items": found["items"],
    }


@tool("get_customer_orders", "List all orders for one customer ID, newest first.")
def get_customer_orders(conn, customer_id):
    row = conn.execute(
        "SELECT * FROM customers WHERE customer_id = ?", (customer_id,)
    ).fetchone()
    if row is None:
        raise ToolError("customer not found: %s" % customer_id)
    rows = conn.execute(
        "SELECT * FROM orders WHERE customer_id = ? ORDER BY created_at DESC",
        (customer_id,),
    ).fetchall()
    return {"customer": dict(row), "orders": [dict(r) for r in rows]}


@tool("check_inventory", "Check stock for one product SKU.")
def check_inventory(conn, sku):
    row = conn.execute(
        "SELECT p.sku, p.name, p.price_sar, i.stock, i.updated_at "
        "FROM products p JOIN inventory i ON i.sku = p.sku WHERE p.sku = ?",
        (sku,),
    ).fetchone()
    if row is None:
        raise ToolError("product not found: %s" % sku)
    return dict(row)


@tool("request_refund", "Refund one order in full or in part. Amount must match the order total for a full refund, or be less than it for a partial refund. Only within 14 days of the order date.")
def request_refund(conn, order_id, amount_sar, reason, now_iso=None):
    if amount_sar is None or amount_sar <= 0:
        raise ToolError("refund amount must be greater than 0 SAR")
    found = get_order(conn, order_id)
    if found is None:
        raise ToolError("order not found: %s" % order_id)
    order = found["order"]
    # Check the refund history before the status, so a fully refunded
    # order gets the clear double refund error, not a generic status error.
    already = conn.execute(
        "SELECT COALESCE(SUM(amount_sar), 0) FROM refunds WHERE order_id = ? AND status = 'approved'",
        (order_id,),
    ).fetchone()[0]
    if already >= order["total_sar"]:
        raise ToolError(
            "double refund refused: %.2f SAR already refunded for %s, "
            "the order total %.2f SAR is already fully refunded"
            % (already, order_id, order["total_sar"])
        )
    if order["status"] not in REFUNDABLE_STATUSES:
        raise ToolError(
            "order %s has status %s and cannot be refunded" % (order_id, order["status"])
        )
    _check_within_window(order, "refund", now_iso)
    if amount_sar > order["total_sar"]:
        raise ToolError(
            "refund amount %.2f SAR is more than order total %.2f SAR for %s"
            % (amount_sar, order["total_sar"], order_id)
        )
    if already + amount_sar > order["total_sar"]:
        raise ToolError(
            "double refund refused: %.2f SAR already refunded for %s, "
            "another %.2f SAR would exceed the order total %.2f SAR"
            % (already, order_id, amount_sar, order["total_sar"])
        )
    refund_id = "RFD-%s-%d" % (order_id.replace("ORD-", ""), _next_refund_seq(conn, order_id))
    now = utc_now_iso()
    conn.execute(
        "INSERT INTO refunds VALUES (?, ?, ?, ?, ?, ?)",
        (refund_id, order_id, amount_sar, reason, "approved", now),
    )
    if already + amount_sar >= order["total_sar"]:
        conn.execute(
            "UPDATE orders SET status = 'refunded', updated_at = ? WHERE order_id = ?",
            (now, order_id),
        )
    log_audit(conn, "refund", order_id, {
        "refund_id": refund_id, "amount_sar": amount_sar, "reason": reason,
    })
    conn.commit()
    return {
        "refund_id": refund_id,
        "order_id": order_id,
        "amount_sar": amount_sar,
        "status": "approved",
        "created_at": now,
    }


def _next_refund_seq(conn, order_id):
    count = conn.execute(
        "SELECT COUNT(*) FROM refunds WHERE order_id = ?", (order_id,)
    ).fetchone()[0]
    return count + 1


def _next_exchange_seq(conn, order_id):
    count = conn.execute(
        "SELECT COUNT(*) FROM exchanges WHERE order_id = ?", (order_id,)
    ).fetchone()[0]
    return count + 1


@tool("request_exchange", "Exchange one item in an order for a different SKU. The new SKU must be in stock. Only within 14 days of the order date.")
def request_exchange(conn, order_id, old_sku, new_sku, reason, now_iso=None):
    found = get_order(conn, order_id)
    if found is None:
        raise ToolError("order not found: %s" % order_id)
    order = found["order"]
    if order["status"] not in EXCHANGEABLE_STATUSES:
        raise ToolError(
            "order %s has status %s and cannot be exchanged" % (order_id, order["status"])
        )
    _check_within_window(order, "exchange", now_iso)
    skus = {item["sku"] for item in found["items"]}
    if old_sku not in skus:
        raise ToolError("order %s does not contain item %s" % (order_id, old_sku))
    if old_sku == new_sku:
        raise ToolError("exchange needs a different SKU, got the same one: %s" % old_sku)
    stock = check_inventory(conn, new_sku)
    if stock["stock"] <= 0:
        raise ToolError(
            "%s (%s) is out of stock" % (new_sku, stock["name"])
        )
    exchange_id = "EXC-%s-%d" % (order_id.replace("ORD-", ""), _next_exchange_seq(conn, order_id))
    now = utc_now_iso()
    conn.execute(
        "INSERT INTO exchanges VALUES (?, ?, ?, ?, ?, ?)",
        (exchange_id, order_id, old_sku, new_sku, "approved", now),
    )
    conn.execute(
        "UPDATE inventory SET stock = stock - 1, updated_at = ? WHERE sku = ?",
        (now, new_sku),
    )
    conn.execute(
        "UPDATE inventory SET stock = stock + 1, updated_at = ? WHERE sku = ?",
        (now, old_sku),
    )
    conn.execute(
        "UPDATE order_items SET sku = ? WHERE order_id = ? AND sku = ?",
        (new_sku, order_id, old_sku),
    )
    log_audit(conn, "exchange", order_id, {
        "exchange_id": exchange_id, "old_sku": old_sku, "new_sku": new_sku,
        "reason": reason,
    })
    conn.commit()
    return {
        "exchange_id": exchange_id,
        "order_id": order_id,
        "old_sku": old_sku,
        "new_sku": new_sku,
        "status": "approved",
        "created_at": now,
    }


@tool("search_faq", "Search the local product help articles for returns, refunds, delivery, warranty and Salla or Zid orders. Returns the top matches with scores, or an empty list when nothing matches.")
def search_faq(conn, query):
    # The FAQ lookup needs no database connection. The conn argument
    # is accepted so every tool has the same shape in the registry.
    return _search_faq_docs(query)


def list_tools():
    """Return the tool registry as name and description pairs."""
    return [
        {"name": name, "description": fn.tool_description}
        for name, fn in TOOL_REGISTRY.items()
    ]
